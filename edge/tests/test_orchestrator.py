"""End-to-end orchestrator tests running all 6 scenarios through EdgeFSM + mock relay."""

from __future__ import annotations

import base64
import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from sentra.buffer import RingBufferRecorder
from sentra.crypto import decrypt_payload, derive_keys
from sentra.fsm import EdgeFSM, EdgeState
from sentra.fusion import SensorFusion
from sentra.hw.camera import SimulatedCameraSource
from sentra.hw.sim import SimHardware
from sentra.main import load_scenario, run_scenario
from sentra.metrics import JsonStageLogger
from sentra.transport import EdgeTransport
from sentra.vault import EventVault
from sentra.vision.detector import sample_session_frames
from sentra.vision.zones import load_zones

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"
EXPECTED_TIMING_KEYS = {
    "freeze_to_infer",
    "infer",
    "mask",
    "store",
    "encrypt",
    "send",
    "processing_total",
    "time_to_alert",
}


class DeterministicPersonDetector:
    """Returns a person inside the doorstep zone for every sampled frame."""

    def __init__(self, conf: float = 0.88) -> None:
        self.conf = conf

    def detect_session(
        self,
        frames: list[tuple[float, bytes]],
        *,
        infer_fps: float = 3.0,
    ) -> list[dict[str, Any]]:
        sampled = sample_session_frames(frames, infer_fps=infer_fps)
        return [
            {
                "ts": ts,
                "detections": [
                    {
                        "cls": "person",
                        "conf": self.conf,
                        "bbox": [260.0, 140.0, 380.0, 420.0],
                    }
                ],
                "infer_ms": 12.0,
                "frame_size": (640, 480),
            }
            for ts, _ in sampled
        ]


def _start_mock_relay() -> tuple[ThreadingHTTPServer, str, list[dict[str, Any]]]:
    received: list[dict[str, Any]] = []
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            return None

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/api/events":
                with lock:
                    received.append(body)
                self.send_response(201)
                self.end_headers()
                return
            if self.path in ("/api/anchors", "/api/heartbeat"):
                self.send_response(201)
                self.end_headers()
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}", received


def _run_one_scenario(
    tmp_path: Path,
    scenario_name: str,
    *,
    detector: Any,
    fake_time_override: str | None = None,
) -> tuple[list[dict[str, Any]], bytes, str, EdgeFSM]:
    server, base_url, received = _start_mock_relay()
    master_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    vault_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    enc_key, cmd_key = derive_keys(master_b64)

    hw = SimHardware(distance_cm=120.0)
    cam = SimulatedCameraSource()
    recorder = RingBufferRecorder(cam, pre_s=1.0, fps=8.0, output_dir=tmp_path / "tmp")
    fusion = SensorFusion(edge_log_path=tmp_path / "edges.jsonl")
    vault = EventVault(tmp_path / "vault.db", tmp_path / "clips", vault_key=vault_b64)
    transport = EdgeTransport(
        backend_url=base_url,
        device_id="sentra-sim-01",
        device_token="tok",
        enc_key=enc_key,
        cmd_key=cmd_key,
        outbox_db_path=tmp_path / "outbox.db",
        hardware=hw,
        vault=vault,
    )
    log_buf = io.StringIO()
    logger = JsonStageLogger(stream=log_buf)

    fsm = EdgeFSM(
        device_id="sentra-sim-01",
        sensors=hw,
        fusion=fusion,
        recorder=recorder,
        detector=detector,
        vault=vault,
        transport=transport,
        enc_key=enc_key,
        zones=load_zones(CONFIG_PATH),
        fake_time=fake_time_override,
        logger=logger,
    )

    scenario = load_scenario(scenario_name)
    try:
        with recorder:
            time.sleep(0.4)
            run_scenario(fsm, hw, scenario)
    finally:
        cam.close()
        server.shutdown()

    return received, enc_key, log_buf.getvalue(), fsm


@pytest.mark.parametrize(
    ("scenario_name", "expected_category"),
    [
        ("delivery", "package_delivery"),
        ("night_visitor", "night_presence"),
        ("loitering", "doorstep_loitering"),
        ("door_open", "night_presence"),
    ],
)
def test_positive_scenarios_emit_encrypted_envelope(
    tmp_path: Path,
    scenario_name: str,
    expected_category: str,
) -> None:
    received, enc_key, logs, fsm = _run_one_scenario(
        tmp_path,
        scenario_name,
        detector=DeterministicPersonDetector(),
    )
    assert fsm.state == EdgeState.IDLE
    assert len(received) == 1

    decrypted = decrypt_payload(enc_key, received[0])
    assert decrypted["category"] == expected_category
    assert set(decrypted["timings_ms"].keys()) == EXPECTED_TIMING_KEYS
    assert decrypted["timings_ms"]["processing_total"] >= 0.0
    assert decrypted["timings_ms"]["time_to_alert"] >= 0.0
    assert decrypted["chain"]["seq"] == 1
    assert len(decrypted["chain"]["row_hash"]) == 64

    # Verify structured JSON log lines were produced.
    parsed_logs = [json.loads(line) for line in logs.strip().splitlines()]
    stages = {entry["stage"] for entry in parsed_logs}
    assert {"state_change", "capture_session", "infer", "mask", "store", "encrypt", "send"} <= stages


@pytest.mark.parametrize("scenario_name", ["pet_false_alarm", "idle_noise"])
def test_negative_scenarios_emit_zero_events(tmp_path: Path, scenario_name: str) -> None:
    received, _, _, fsm = _run_one_scenario(
        tmp_path,
        scenario_name,
        detector=DeterministicPersonDetector(),
    )
    assert fsm.state == EdgeState.IDLE
    assert len(received) == 0


def test_fsm_recovers_to_idle_on_detector_exception(tmp_path: Path) -> None:
    class ExplodingDetector:
        def detect_session(self, _frames: list[tuple[float, bytes]], *, infer_fps: float = 3.0) -> list[dict[str, Any]]:
            raise RuntimeError("boom during inference")

    received, _, logs, fsm = _run_one_scenario(
        tmp_path,
        "delivery",
        detector=ExplodingDetector(),
    )
    assert len(received) == 0
    assert fsm.state == EdgeState.IDLE
    parsed = [json.loads(line) for line in logs.strip().splitlines()]
    assert any(entry["stage"] == "error" and entry.get("error") == "RuntimeError" for entry in parsed)
