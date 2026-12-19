"""Thread-safe simulated sensors and actuators for laptop development without GPIO."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from sentra.hw.gpio import ActuatorInterface, SensorInterface


@dataclass
class _SimState:
    pir: bool = False
    radar: bool = False
    door_open: bool = False
    distance_cm: float = 120.0
    buzzer: bool = False
    led: bool = False


class SimHardware(SensorInterface, ActuatorInterface):
    """In-memory, thread-safe hardware double matching the GPIO interface."""

    def __init__(
        self,
        *,
        pir: bool = False,
        radar: bool = False,
        door_open: bool = False,
        distance_cm: float = 120.0,
    ) -> None:
        self._lock = threading.RLock()
        self._state = _SimState(
            pir=pir,
            radar=radar,
            door_open=door_open,
            distance_cm=max(0.0, float(distance_cm)),
        )

    def read_pir(self) -> bool:
        with self._lock:
            return self._state.pir

    def read_radar(self) -> bool:
        with self._lock:
            return self._state.radar

    def read_door_open(self) -> bool:
        with self._lock:
            return self._state.door_open

    def read_distance_cm(self) -> float:
        with self._lock:
            return self._state.distance_cm

    def set_pir(self, active: bool) -> None:
        with self._lock:
            self._state.pir = bool(active)

    def set_radar(self, active: bool) -> None:
        with self._lock:
            self._state.radar = bool(active)

    def set_door_open(self, opened: bool) -> None:
        with self._lock:
            self._state.door_open = bool(opened)

    def set_distance_cm(self, distance_cm: float) -> None:
        with self._lock:
            self._state.distance_cm = max(0.0, float(distance_cm))

    def set_buzzer(self, on: bool) -> None:
        with self._lock:
            self._state.buzzer = bool(on)

    def set_led(self, on: bool) -> None:
        with self._lock:
            self._state.led = bool(on)

    def get_buzzer(self) -> bool:
        with self._lock:
            return self._state.buzzer

    def get_led(self) -> bool:
        with self._lock:
            return self._state.led

    def snapshot(self) -> dict[str, bool | float]:
        """Return a consistent snapshot of all sensor and actuator states."""
        with self._lock:
            return {
                "pir": self._state.pir,
                "radar": self._state.radar,
                "door_open": self._state.door_open,
                "distance_cm": self._state.distance_cm,
                "buzzer": self._state.buzzer,
                "led": self._state.led,
            }
