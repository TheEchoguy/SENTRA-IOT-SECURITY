"""Tests for SimHardware and the simpanel Flask routes."""

from __future__ import annotations

from sentra.hw.sim import SimHardware
from sentra.simpanel import create_app


def test_simpanel_routes_toggle_hardware_state() -> None:
    hw = SimHardware()
    app = create_app(hw)
    client = app.test_client()

    # HTML page loads
    page = client.get("/")
    assert page.status_code == 200
    assert b"SENTRA Sensor Simulation Panel" in page.data

    # Initial state
    state = client.get("/api/state").get_json()
    assert state == {
        "pir": False,
        "radar": False,
        "door_open": False,
        "distance_cm": 120.0,
        "buzzer": False,
        "led": False,
    }

    # Toggle PIR, Radar, Door via POST /api/toggle/<sensor>
    assert client.post("/api/toggle/pir").get_json()["pir"] is True
    assert hw.read_pir() is True

    assert client.post("/api/toggle/radar").get_json()["radar"] is True
    assert hw.read_radar() is True

    assert client.post("/api/toggle/door_open").get_json()["door_open"] is True
    assert hw.read_door_open() is True

    # Set ultrasonic distance via POST /api/sensors
    resp = client.post("/api/sensors", json={"distance_cm": 75.5})
    assert resp.status_code == 200
    assert resp.get_json()["distance_cm"] == 75.5
    assert hw.read_distance_cm() == 75.5

    # Actuator state updated externally is reflected live in /api/state
    hw.set_buzzer(True)
    hw.set_led(True)
    updated = client.get("/api/state").get_json()
    assert updated["buzzer"] is True
    assert updated["led"] is True
