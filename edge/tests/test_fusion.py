"""Unit tests for SensorFusion using an injectable monotonic clock."""

from __future__ import annotations

import json
from pathlib import Path

from sentra.fusion import SensorFusion


class FakeClock:
    """Deterministic monotonic clock for fusion tests."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


def test_pir_only_no_trigger() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk)
    assert fusion.update(pir=True, radar=False, door_open=False) is None
    clk.advance(1.0)
    assert fusion.update(pir=False, radar=False, door_open=False) is None


def test_radar_only_no_trigger() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk)
    assert fusion.update(pir=False, radar=True, door_open=False) is None
    clk.advance(1.0)
    assert fusion.update(pir=False, radar=False, door_open=False) is None


def test_pir_and_radar_within_3s_triggers() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk, coincidence_s=3.0)
    assert fusion.update(pir=True, radar=False, door_open=False) is None
    clk.advance(2.5)
    evt = fusion.update(pir=True, radar=True, door_open=False)
    assert evt is not None
    assert evt.source == "pir+radar"
    assert evt.timestamp == clk.now


def test_pir_and_radar_4s_apart_no_trigger() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk, coincidence_s=3.0)
    assert fusion.update(pir=True, radar=False, door_open=False) is None
    clk.advance(4.0)
    assert fusion.update(pir=False, radar=True, door_open=False) is None


def test_door_open_instant_trigger() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk)
    evt = fusion.update(pir=False, radar=False, door_open=True)
    assert evt is not None
    assert evt.source == "door"
    assert evt.timestamp == clk.now


def test_ultrasonic_drop_persisting_triggers_after_baseline() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk, drop_cm=15.0, persist_s=1.5, baseline_samples=10)

    # Feed 10 startup readings (median should be 100.0 even with one outlier).
    readings = [100.0, 99.0, 101.0, 100.0, 100.0, 102.0, 98.0, 100.0, 100.0, 200.0]
    for r in readings:
        assert fusion.update(pir=False, radar=False, door_open=False, distance_cm=r) is None
        clk.advance(0.1)

    assert fusion.baseline_cm == 100.0

    # Drop >= 15 cm for 1.0s (< 1.5s) -> must NOT trigger.
    assert fusion.update(pir=False, radar=False, door_open=False, distance_cm=80.0) is None
    clk.advance(1.0)
    assert fusion.update(pir=False, radar=False, door_open=False, distance_cm=80.0) is None

    # Return to baseline resets persistence timer.
    clk.advance(0.2)
    assert fusion.update(pir=False, radar=False, door_open=False, distance_cm=99.0) is None

    # Drop >= 15 cm for >= 1.5s -> triggers ultrasonic.
    clk.advance(0.5)
    assert fusion.update(pir=False, radar=False, door_open=False, distance_cm=84.0) is None
    clk.advance(1.4)
    assert fusion.update(pir=False, radar=False, door_open=False, distance_cm=84.0) is None
    clk.advance(0.2)
    evt = fusion.update(pir=False, radar=False, door_open=False, distance_cm=84.0)
    assert evt is not None
    assert evt.source == "ultrasonic"
    assert evt.detail["baseline_cm"] == 100.0
    assert evt.detail["drop_cm"] >= 15.0


def test_cooldown_suppresses_triggers_until_expiry() -> None:
    clk = FakeClock()
    fusion = SensorFusion(clock=clk, cooldown_s=10.0)

    first = fusion.update(pir=False, radar=False, door_open=True)
    assert first is not None and first.source == "door"

    # Reset door and reopen inside cooldown window -> suppressed.
    clk.advance(2.0)
    assert fusion.update(pir=False, radar=False, door_open=False) is None
    clk.advance(3.0)
    assert fusion.update(pir=False, radar=False, door_open=True) is None

    # Reset door and reopen after cooldown expires -> triggers again.
    clk.advance(4.0)
    assert fusion.update(pir=False, radar=False, door_open=False) is None
    clk.advance(1.5)  # Total elapsed since first trigger: 10.5s >= 10.0s
    second = fusion.update(pir=False, radar=False, door_open=True)
    assert second is not None and second.source == "door"


def test_raw_jsonl_edge_log_written(tmp_path: Path) -> None:
    log_path = tmp_path / "edges.jsonl"
    clk = FakeClock(start=50.0)
    fusion = SensorFusion(clock=clk, edge_log_path=log_path, cooldown_s=10.0)

    fusion.update(pir=True, radar=False, door_open=False)
    clk.advance(1.0)
    fusion.update(pir=True, radar=True, door_open=False)  # Triggers pir+radar
    clk.advance(1.0)
    fusion.update(pir=False, radar=False, door_open=False)
    clk.advance(1.0)
    # Rising edge during cooldown should still be logged for KPI analysis.
    fusion.update(pir=True, radar=False, door_open=False)

    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 3
    assert [(entry["sensor"], entry["edge"], entry["ts"]) for entry in lines] == [
        ("pir", "rising", 50.0),
        ("radar", "rising", 51.0),
        ("pir", "rising", 53.0),
    ]
