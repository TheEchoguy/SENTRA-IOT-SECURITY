"""Multi-sensor presence fusion combining PIR, RCWL-0516 radar, door reed, and ultrasonic."""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

TriggerSource = Literal["pir+radar", "door", "ultrasonic"]


@dataclass(frozen=True)
class TriggerEvent:
    """Emitted when fusion logic detects a valid entryway trigger."""

    source: TriggerSource
    timestamp: float
    detail: dict[str, Any] = field(default_factory=dict)


class SensorFusion:
    """Pure, testable multi-sensor fusion state machine.

    Rules:
    - Trigger A (``pir+radar``): PIR and radar both rise within ``coincidence_s``.
    - Trigger B (``door``): MC-38 reed switch opens (instant, bypasses PIR+radar fusion).
    - Trigger C (``ultrasonic``): distance drops by >= ``drop_cm`` below the median
      baseline of ``baseline_samples`` startup readings and persists >= ``persist_s``.
    - Debounce suppresses rapid chatter per sensor.
    - Cooldown suppresses emitted triggers for ``cooldown_s`` after a trigger fires.
    - Every raw PIR/radar rising edge is appended to ``edge_log_path`` (JSONL) when set.
    """

    def __init__(
        self,
        *,
        coincidence_s: float = 3.0,
        drop_cm: float = 15.0,
        persist_s: float = 1.5,
        baseline_samples: int = 10,
        cooldown_s: float = 10.0,
        debounce_s: float = 0.05,
        clock: Callable[[], float] = time.monotonic,
        edge_log_path: str | Path | None = None,
    ) -> None:
        self.coincidence_s = coincidence_s
        self.drop_cm = drop_cm
        self.persist_s = persist_s
        self.baseline_samples = baseline_samples
        self.cooldown_s = cooldown_s
        self.debounce_s = debounce_s
        self._clock = clock
        self.edge_log_path = Path(edge_log_path) if edge_log_path is not None else None

        self._prev_pir = False
        self._prev_radar = False
        self._prev_door_open = False

        self._last_pir_edge_ts: float | None = None
        self._last_radar_edge_ts: float | None = None
        self._last_door_edge_ts: float | None = None

        self._pending_pir_ts: float | None = None
        self._pending_radar_ts: float | None = None

        self._baseline_readings: list[float] = []
        self.baseline_cm: float | None = None
        self._drop_since: float | None = None

        self._last_trigger_ts: float | None = None

    def calibrate(self, readings_cm: Sequence[float]) -> float:
        """Compute and set the ultrasonic baseline as the median of readings."""
        if not readings_cm:
            raise ValueError("readings_cm must not be empty")
        self._baseline_readings = [float(r) for r in readings_cm]
        self.baseline_cm = float(statistics.median(self._baseline_readings))
        self._drop_since = None
        return self.baseline_cm

    def _append_edge_log(self, sensor: str, ts: float) -> None:
        if self.edge_log_path is None:
            return
        self.edge_log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": ts, "sensor": sensor, "edge": "rising"}
        with self.edge_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

    def _debounced(self, last_ts: float | None, now: float) -> bool:
        return last_ts is None or (now - last_ts) >= self.debounce_s

    def _in_cooldown(self, now: float) -> bool:
        return (
            self._last_trigger_ts is not None
            and (now - self._last_trigger_ts) < self.cooldown_s
        )

    def _emit(self, source: TriggerSource, now: float, detail: dict[str, Any]) -> TriggerEvent:
        self._last_trigger_ts = now
        self._pending_pir_ts = None
        self._pending_radar_ts = None
        self._drop_since = None
        return TriggerEvent(source=source, timestamp=now, detail=detail)

    def _update_ultrasonic_baseline(self, distance_cm: float) -> bool:
        """Record startup reading into baseline; return True once baseline is ready."""
        if self.baseline_cm is not None:
            return True
        self._baseline_readings.append(float(distance_cm))
        if len(self._baseline_readings) >= self.baseline_samples:
            self.baseline_cm = float(statistics.median(self._baseline_readings))
            return True
        return False

    def update(
        self,
        *,
        pir: bool,
        radar: bool,
        door_open: bool,
        distance_cm: float | None = None,
    ) -> TriggerEvent | None:
        """Process one sensor snapshot and return a ``TriggerEvent`` if triggered."""
        now = float(self._clock())

        pir_rise = pir and not self._prev_pir
        radar_rise = radar and not self._prev_radar
        door_rise = door_open and not self._prev_door_open

        self._prev_pir = pir
        self._prev_radar = radar
        self._prev_door_open = door_open

        # Record & debounce rising edges (always log raw PIR/radar edges for KPI analysis).
        if pir_rise and self._debounced(self._last_pir_edge_ts, now):
            self._last_pir_edge_ts = now
            self._pending_pir_ts = now
            self._append_edge_log("pir", now)

        if radar_rise and self._debounced(self._last_radar_edge_ts, now):
            self._last_radar_edge_ts = now
            self._pending_radar_ts = now
            self._append_edge_log("radar", now)

        door_triggered = False
        if door_rise and self._debounced(self._last_door_edge_ts, now):
            self._last_door_edge_ts = now
            door_triggered = True

        # Always collect startup ultrasonic baseline readings even during cooldown.
        baseline_ready = False
        if distance_cm is not None:
            baseline_ready = self._update_ultrasonic_baseline(distance_cm)

        if self._in_cooldown(now):
            # Drop stale pending edges accumulated during cooldown.
            self._pending_pir_ts = None
            self._pending_radar_ts = None
            self._drop_since = None
            return None

        # Trigger B: door reed switch opens (instant, bypasses fusion).
        if door_triggered:
            return self._emit("door", now, {"door_open": True})

        # Trigger A: PIR + radar rising within coincidence window.
        if self._pending_pir_ts is not None and self._pending_radar_ts is not None:
            delta_s = abs(self._pending_pir_ts - self._pending_radar_ts)
            if delta_s <= self.coincidence_s:
                return self._emit("pir+radar", now, {"coincidence_delta_s": delta_s})
            # Expire whichever edge fell outside the window.
            if self._pending_pir_ts < self._pending_radar_ts:
                self._pending_pir_ts = None
            else:
                self._pending_radar_ts = None

        # Trigger C: ultrasonic distance drops >= drop_cm and persists >= persist_s.
        if distance_cm is not None and baseline_ready and self.baseline_cm is not None:
            drop = self.baseline_cm - float(distance_cm)
            if drop >= self.drop_cm:
                if self._drop_since is None:
                    self._drop_since = now
                elif (now - self._drop_since) >= self.persist_s:
                    return self._emit(
                        "ultrasonic",
                        now,
                        {
                            "baseline_cm": self.baseline_cm,
                            "distance_cm": float(distance_cm),
                            "drop_cm": drop,
                            "persisted_s": now - self._drop_since,
                        },
                    )
            else:
                self._drop_since = None

        return None
