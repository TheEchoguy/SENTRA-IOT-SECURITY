"""Hardware abstraction interfaces and Raspberry Pi GPIO implementation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

# Locked BCM pin map for SENTRA Raspberry Pi hardware.
PIN_PIR = 17  # PIR sensor OUT
PIN_RADAR = 27  # RCWL-0516 microwave radar OUT
PIN_DOOR = 22  # MC-38 magnetic reed switch (internal pull-up)
PIN_US_TRIG = 23  # HC-SR04 TRIG
PIN_US_ECHO = 24  # HC-SR04 ECHO
PIN_BUZZER = 18  # Active buzzer
PIN_LED = 25  # Status/deterrent LED


class SensorInterface(ABC):
    """Abstract interface for entryway presence and door sensors."""

    @abstractmethod
    def read_pir(self) -> bool:
        """Return True when the PIR sensor detects motion."""

    @abstractmethod
    def read_radar(self) -> bool:
        """Return True when the RCWL-0516 radar detects motion."""

    @abstractmethod
    def read_door_open(self) -> bool:
        """Return True when the MC-38 reed switch indicates the door is open."""

    @abstractmethod
    def read_distance_cm(self) -> float:
        """Return the measured ultrasonic distance to the floor zone in centimeters."""


class ActuatorInterface(ABC):
    """Abstract interface for deterrent actuators."""

    @abstractmethod
    def set_buzzer(self, on: bool) -> None:
        """Enable or disable the active buzzer."""

    @abstractmethod
    def set_led(self, on: bool) -> None:
        """Enable or disable the LED."""

    @abstractmethod
    def get_buzzer(self) -> bool:
        """Return current buzzer state."""

    @abstractmethod
    def get_led(self) -> bool:
        """Return current LED state."""

    def close(self) -> None:
        """Release underlying hardware resources if applicable."""


class GpioHardware(SensorInterface, ActuatorInterface):
    """Raspberry Pi GPIO implementation backed by lazy-imported ``gpiozero``.

    The ``gpiozero`` import is deferred to ``__init__`` so this module can be
    imported safely on Windows and other non-Pi development machines.

    For the MC-38 reed switch configured with ``pull_up=True``, a closed door
    pulls GPIO22 low (``is_pressed == True``), while an open door leaves the
    switch open (``is_pressed == False``).
    """

    def __init__(
        self,
        *,
        pir_pin: int = PIN_PIR,
        radar_pin: int = PIN_RADAR,
        door_pin: int = PIN_DOOR,
        us_trig_pin: int = PIN_US_TRIG,
        us_echo_pin: int = PIN_US_ECHO,
        buzzer_pin: int = PIN_BUZZER,
        led_pin: int = PIN_LED,
        ultrasonic_max_m: float = 4.0,
    ) -> None:
        from gpiozero import Button, Buzzer, DistanceSensor, LED, MotionSensor

        self._pir: Any = MotionSensor(pir_pin)
        self._radar: Any = MotionSensor(radar_pin)
        self._door: Any = Button(door_pin, pull_up=True)
        self._ultrasonic: Any = DistanceSensor(
            echo=us_echo_pin,
            trigger=us_trig_pin,
            max_distance=ultrasonic_max_m,
        )
        self._buzzer: Any = Buzzer(buzzer_pin)
        self._led: Any = LED(led_pin)

    def read_pir(self) -> bool:
        return bool(self._pir.motion_detected)

    def read_radar(self) -> bool:
        return bool(self._radar.motion_detected)

    def read_door_open(self) -> bool:
        # Internal pull-up: closed magnet pulls line low (pressed); open releases line.
        return not bool(self._door.is_pressed)

    def read_distance_cm(self) -> float:
        return float(self._ultrasonic.distance) * 100.0

    def set_buzzer(self, on: bool) -> None:
        if on:
            self._buzzer.on()
        else:
            self._buzzer.off()

    def set_led(self, on: bool) -> None:
        if on:
            self._led.on()
        else:
            self._led.off()

    def get_buzzer(self) -> bool:
        return bool(self._buzzer.is_active)

    def get_led(self) -> bool:
        return bool(self._led.is_lit)

    def close(self) -> None:
        for dev in (self._pir, self._radar, self._door, self._ultrasonic, self._buzzer, self._led):
            dev.close()
