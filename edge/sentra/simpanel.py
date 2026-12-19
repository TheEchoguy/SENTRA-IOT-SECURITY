"""Lightweight Flask simulation control panel on localhost:7070."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from flask import Flask, Response, jsonify, request

from sentra.hw.sim import SimHardware

logger = logging.getLogger("sentra.simpanel")

PANEL_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>SENTRA Sim Panel</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; max-width: 560px; margin: 2rem auto; padding: 0 1rem; }
    h1 { font-size: 1.4rem; margin-bottom: 1rem; }
    .card { background: #1e293b; border-radius: 10px; padding: 1rem 1.25rem; margin-bottom: 1rem; }
    .row { display: flex; align-items: center; justify-content: space-between; margin: 0.65rem 0; }
    button { padding: 0.45rem 1rem; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; background: #334155; color: #f8fafc; }
    button.on { background: #16a34a; }
    .badge { padding: 0.25rem 0.65rem; border-radius: 999px; font-size: 0.85rem; font-weight: 600; background: #334155; }
    .badge.on { background: #f59e0b; color: #0f172a; }
    input[type="range"] { width: 60%; }
    code { font-size: 0.9rem; color: #93c5fd; }
  </style>
</head>
<body>
  <h1>SENTRA Sensor Simulation Panel</h1>
  <div class="card">
    <div class="row"><span>PIR Motion (GPIO17)</span><button id="btn-pir" onclick="toggle('pir')">OFF</button></div>
    <div class="row"><span>RCWL-0516 Radar (GPIO27)</span><button id="btn-radar" onclick="toggle('radar')">OFF</button></div>
    <div class="row"><span>MC-38 Door Open (GPIO22)</span><button id="btn-door_open" onclick="toggle('door_open')">CLOSED</button></div>
    <div class="row">
      <span>HC-SR04 Distance: <code id="val-dist">120</code> cm</span>
      <input id="slider-dist" type="range" min="10" max="250" step="1" value="120" oninput="setDist(this.value)" />
    </div>
  </div>
  <div class="card">
    <div class="row"><span>Active Buzzer (GPIO18)</span><span id="ind-buzzer" class="badge">OFF</span></div>
    <div class="row"><span>Status LED (GPIO25)</span><span id="ind-led" class="badge">OFF</span></div>
  </div>
  <script>
    function render(s) {
      for (const k of ['pir', 'radar', 'door_open']) {
        const b = document.getElementById('btn-' + k);
        b.classList.toggle('on', Boolean(s[k]));
        b.textContent = k === 'door_open' ? (s[k] ? 'OPEN' : 'CLOSED') : (s[k] ? 'ON' : 'OFF');
      }
      document.getElementById('val-dist').textContent = Math.round(s.distance_cm);
      document.getElementById('slider-dist').value = Math.round(s.distance_cm);
      for (const a of ['buzzer', 'led']) {
        const el = document.getElementById('ind-' + a);
        el.classList.toggle('on', Boolean(s[a]));
        el.textContent = s[a] ? 'ON' : 'OFF';
      }
    }
    async function refresh() {
      const res = await fetch('/api/state');
      render(await res.json());
    }
    async function toggle(sensor) {
      const res = await fetch('/api/toggle/' + sensor, { method: 'POST' });
      render(await res.json());
    }
    async function setDist(v) {
      const res = await fetch('/api/sensors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ distance_cm: Number(v) }),
      });
      render(await res.json());
    }
    refresh();
    setInterval(refresh, 500);
  </script>
</body>
</html>
"""

_SENSOR_SETTERS = {
    "pir": ("read_pir", "set_pir"),
    "radar": ("read_radar", "set_radar"),
    "door_open": ("read_door_open", "set_door_open"),
}


def _log_change(changes: dict[str, Any]) -> None:
    logger.info(
        json.dumps(
            {
                "event": "simpanel_update",
                "ts": time.time(),
                "changes": changes,
            }
        )
    )


def create_app(hw: SimHardware | None = None) -> Flask:
    """Create the Flask control-panel app bound to a ``SimHardware`` instance."""
    hardware = hw if hw is not None else SimHardware()
    app = Flask(__name__)
    app.config["SIM_HARDWARE"] = hardware

    @app.get("/")
    def index() -> Response:
        return Response(PANEL_HTML, mimetype="text/html")

    @app.get("/api/state")
    def get_state() -> Response:
        return jsonify(hardware.snapshot())

    @app.post("/api/sensors")
    def update_sensors() -> tuple[Response, int]:
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return jsonify({"error": "JSON object expected"}), 400

        changes: dict[str, Any] = {}
        for key in ("pir", "radar", "door_open"):
            if key in data:
                val = bool(data[key])
                getattr(hardware, _SENSOR_SETTERS[key][1])(val)
                changes[key] = val

        if "distance_cm" in data:
            try:
                dist = float(data["distance_cm"])
            except (TypeError, ValueError):
                return jsonify({"error": "distance_cm must be numeric"}), 400
            hardware.set_distance_cm(dist)
            changes["distance_cm"] = hardware.read_distance_cm()

        if changes:
            _log_change(changes)
        return jsonify(hardware.snapshot()), 200

    @app.post("/api/toggle/<sensor>")
    def toggle_sensor(sensor: str) -> tuple[Response, int]:
        if sensor not in _SENSOR_SETTERS:
            return jsonify({"error": f"Unknown sensor '{sensor}'"}), 404
        getter_name, setter_name = _SENSOR_SETTERS[sensor]
        new_val = not getattr(hardware, getter_name)()
        getattr(hardware, setter_name)(new_val)
        _log_change({sensor: new_val})
        return jsonify(hardware.snapshot()), 200

    return app


def main(host: str = "127.0.0.1", port: int = 7070) -> None:
    """Run the standalone simulation panel server."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    app = create_app()
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
