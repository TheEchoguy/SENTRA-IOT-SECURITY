"""CLI entry point for the SENTRA edge node runtime and scenario runner."""

from __future__ import annotations

import argparse
import base64
import os
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import yaml

EDGE_ROOT = Path(__file__).resolve().parent.parent
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))

from sentra.buffer import RingBufferRecorder  # noqa: E402
from sentra.crypto import derive_keys  # noqa: E402
from sentra.fsm import EdgeFSM  # noqa: E402
from sentra.fusion import SensorFusion  # noqa: E402
from sentra.hw.camera import (  # noqa: E402
    CameraSource,
    OpenCVCameraSource,
    PiCameraSource,
    SimulatedCameraSource,
    VideoFileCameraSource,
)
from sentra.hw.gpio import GpioHardware  # noqa: E402
from sentra.hw.sim import SimHardware  # noqa: E402
from sentra.metrics import JsonStageLogger  # noqa: E402
from sentra.privacy import load_privacy_config  # noqa: E402
from sentra.transport import EdgeTransport  # noqa: E402
from sentra.vault import EventVault  # noqa: E402
from sentra.vision.detector import PersonDetector  # noqa: E402
from sentra.vision.zones import load_zones  # noqa: E402

SCENARIOS_DIR = EDGE_ROOT / "scenarios"


def _load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}


def _build_camera(camera_kind: str, video_path: str | None) -> CameraSource:
    if camera_kind == "pi":
        return PiCameraSource()
    if camera_kind == "usb":
        return OpenCVCameraSource(0)
    if camera_kind == "file":
        if not video_path:
            raise ValueError("--video PATH is required when --camera file")
        return VideoFileCameraSource(video_path)
    return SimulatedCameraSource()


def _print_banner(*, simulate: bool, camera_kind: str, backend_url: str, scenario: str | None) -> None:
    mode = "SIMULATED" if simulate else "REAL GPIO"
    print("=" * 60)
    print(f"SENTRA Edge Node | mode={mode} | camera={camera_kind}")
    print(f"Backend URL      : {backend_url}")
    if scenario:
        print(f"Scenario         : {scenario}")
    print("=" * 60)


def load_scenario(name_or_path: str) -> dict[str, Any]:
    """Load a scenario YAML by name (in ``edge/scenarios/``) or explicit path."""
    candidate = Path(name_or_path)
    if candidate.exists():
        path = candidate
    else:
        stem = name_or_path[:-5] if name_or_path.endswith(".yaml") else name_or_path
        path = SCENARIOS_DIR / f"{stem}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Scenario not found: {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def run_scenario(
    fsm: EdgeFSM,
    sim_hw: SimHardware,
    scenario: dict[str, Any],
) -> list[dict[str, Any]]:
    """Execute timed sensor steps from a scenario YAML against ``SimHardware`` + ``EdgeFSM``."""
    if "baseline_cm" in scenario:
        baseline = float(scenario["baseline_cm"])
        fsm.fusion.calibrate([baseline] * 10)
    if scenario.get("loiter_s") is not None:
        fsm.loiter_s = float(scenario["loiter_s"])
    if scenario.get("post_s") is not None:
        fsm.post_s = float(scenario["post_s"])
    if scenario.get("fake_time") is not None and fsm.fake_time is None:
        fsm.fake_time = str(scenario["fake_time"])

    emitted: list[dict[str, Any]] = []
    start_ts = time.monotonic()
    last_t = 0.0
    for step in scenario.get("steps") or []:
        target_t = float(step.get("t", last_t))
        wait_s = target_t - last_t
        if wait_s > 0:
            time.sleep(min(wait_s, 10.0))
        last_t = target_t

        if "pir" in step:
            sim_hw.set_pir(bool(step["pir"]))
        if "radar" in step:
            sim_hw.set_radar(bool(step["radar"]))
        if "door_open" in step:
            sim_hw.set_door_open(bool(step["door_open"]))
        if "distance_cm" in step:
            sim_hw.set_distance_cm(float(step["distance_cm"]))

        trigger = fsm.poll_sensors_once()
        if trigger is not None:
            env = fsm.process_trigger(
                trigger,
                ultrasonic_drop_override=bool(scenario.get("ultrasonic_drop", False)),
            )
            if env is not None:
                emitted.append(env)

    _ = start_ts
    return emitted


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SENTRA edge node runtime.")
    parser.add_argument("--simulate", action="store_true", help="Run with simulated GPIO/sensors.")
    parser.add_argument("--camera", choices=["pi", "usb", "file", "sim"], default="sim")
    parser.add_argument("--video", default=None, help="Video path for --camera file.")
    parser.add_argument("--scenario", default=None, help="Scenario name in edge/scenarios/.")
    parser.add_argument("--fake-time", default=None, help="Override local time as HH:MM.")
    parser.add_argument("--config", type=Path, default=EDGE_ROOT / "config.yaml")
    parser.add_argument("--data-dir", type=Path, default=None, help="Persistent dir for vault/outbox.")
    parser.add_argument(
        "--demo-person",
        action="store_true",
        help="Use synthetic person detections for offline SimulatedCameraSource demos.",
    )
    parser.add_argument("--once", action="store_true", help="Run one scenario/session and exit.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    cfg = _load_config(args.config)
    simulate = args.simulate or bool(cfg.get("simulate", True))
    backend_url = os.environ.get("SENTRA_BACKEND_URL", str(cfg.get("backend_url", "http://localhost:3000")))
    device_id = os.environ.get("SENTRA_DEVICE_ID", str(cfg.get("device_id", "sentra-edge-01")))
    device_token = os.environ.get("SENTRA_DEVICE_TOKEN", os.environ.get("DEVICE_API_KEY", "dev-token"))

    master_b64 = os.environ.get("SENTRA_MASTER_KEY_B64") or base64.b64encode(os.urandom(32)).decode("ascii")
    vault_b64 = os.environ.get("SENTRA_VAULT_KEY_B64") or base64.b64encode(os.urandom(32)).decode("ascii")
    enc_key, cmd_key = derive_keys(master_b64)

    _print_banner(
        simulate=simulate,
        camera_kind=args.camera,
        backend_url=backend_url,
        scenario=args.scenario,
    )

    hw: Any = SimHardware() if simulate else GpioHardware()
    camera = _build_camera(args.camera, args.video)
    data_dir = (
        args.data_dir
        if args.data_dir is not None
        else Path(os.environ.get("SENTRA_DATA_DIR", tempfile.mkdtemp(prefix="sentra_edge_")))
    )
    data_dir.mkdir(parents=True, exist_ok=True)

    logger = JsonStageLogger()
    vision_cfg = cfg.get("vision") or {}
    rules_cfg = cfg.get("rules") or {}
    privacy_cfg = load_privacy_config(args.config) if args.config.exists() else {}
    zones = load_zones(args.config) if args.config.exists() else []

    if args.demo_person:
        from sentra.vision.detector import sample_session_frames  # noqa: PLC0415

        class _DemoPersonDetector:
            def detect_session(
                self,
                frames: list[tuple[float, bytes]],
                *,
                infer_fps: float = 3.0,
            ) -> list[dict[str, Any]]:
                return [
                    {
                        "ts": ts,
                        "detections": [
                            {
                                "cls": "person",
                                "conf": 0.89,
                                "bbox": [260.0, 140.0, 380.0, 420.0],
                            }
                        ],
                        "infer_ms": 10.0,
                        "frame_size": (640, 480),
                    }
                    for ts, _ in sample_session_frames(frames, infer_fps=infer_fps)
                ]

        detector: Any = _DemoPersonDetector()
    else:
        model_path = Path(str(vision_cfg.get("model_path", EDGE_ROOT / "models" / "yolov8n.onnx")))
        if not model_path.is_absolute():
            model_path = (EDGE_ROOT.parent / model_path).resolve()
        detector = PersonDetector(
            model_path,
            input_size=int(vision_cfg.get("input_size", 320)),
            conf_threshold=float(vision_cfg.get("conf_threshold", 0.25)),
        )

    buffer_cfg = cfg.get("buffer") or {}
    pre_s = float(buffer_cfg.get("pre_s", 5.0))
    capture_fps = float(buffer_cfg.get("capture_fps", 8.0))
    fusion = SensorFusion(edge_log_path=data_dir / "edges.jsonl")
    recorder = RingBufferRecorder(camera, pre_s=pre_s, fps=capture_fps, output_dir=data_dir / "tmp")
    vault = EventVault(data_dir / "vault.db", data_dir / "clips", vault_key=vault_b64)
    heartbeat_s = float(os.environ.get("SENTRA_HEARTBEAT_S", "10.0"))
    transport = EdgeTransport(
        backend_url=backend_url,
        device_id=device_id,
        device_token=device_token,
        enc_key=enc_key,
        cmd_key=cmd_key,
        outbox_db_path=data_dir / "outbox.db",
        hardware=hw,
        vault=vault,
        heartbeat_interval_s=heartbeat_s,
    )

    fsm = EdgeFSM(
        device_id=device_id,
        sensors=hw,
        fusion=fusion,
        recorder=recorder,
        detector=detector,
        vault=vault,
        transport=transport,
        enc_key=enc_key,
        zones=zones,
        static_masks=privacy_cfg.get("static_masks", []),
        privacy_mode=privacy_cfg.get("mode", "person_box"),
        max_width=privacy_cfg.get("max_width", 480),
        jpeg_quality=privacy_cfg.get("jpeg_quality", 70),
        infer_fps=float(vision_cfg.get("infer_fps", 3.0)),
        loiter_s=float(rules_cfg.get("loiter_s", 20.0)),
        night_start=str(rules_cfg.get("night_start", "22:00")),
        night_end=str(rules_cfg.get("night_end", "05:00")),
        fake_time=args.fake_time,
        logger=logger,
    )

    with recorder:
        time.sleep(0.5)  # Allow initial ring-buffer pre-roll frames
        if args.scenario:
            if not isinstance(hw, SimHardware):
                raise RuntimeError("--scenario requires --simulate")
            scenario = load_scenario(args.scenario)
            run_scenario(fsm, hw, scenario)
        elif not args.once:
            stop_event = threading.Event()

            def _handle_stop(_signum: int, _frame: Any) -> None:
                stop_event.set()

            signal.signal(signal.SIGTERM, _handle_stop)
            transport.start(connect_socket=True)
            try:
                while not stop_event.is_set():
                    trig = fsm.poll_sensors_once()
                    if trig is not None:
                        fsm.process_trigger(trig)
                    stop_event.wait(0.1)
            except KeyboardInterrupt:
                pass
            finally:
                transport.stop()

    camera.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
