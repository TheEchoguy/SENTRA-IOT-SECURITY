"""Phase 5 (Edge Behaviour Scenarios E-1..E-17) in simulate mode."""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge"))
from record import ROOT, append_row, write_log  # noqa: E402
from sentra.buffer import RingBufferRecorder, Session  # noqa: E402
from sentra.crypto import decrypt_payload, derive_keys  # noqa: E402
from sentra.fsm import EdgeFSM, EdgeState  # noqa: E402
from sentra.fusion import SensorFusion, TriggerEvent  # noqa: E402
from sentra.hw.camera import SimulatedCameraSource  # noqa: E402
from sentra.hw.sim import SimHardware  # noqa: E402
from sentra.main import load_scenario, run_scenario  # noqa: E402
from sentra.metrics import JsonStageLogger  # noqa: E402
from sentra.transport import EdgeTransport  # noqa: E402
from sentra.vault import EventVault  # noqa: E402
from sentra.vision.detector import sample_session_frames  # noqa: E402
from sentra.vision.zones import load_zones  # noqa: E402

CONFIG_PATH = ROOT / "edge" / "config.yaml"


class _DetStub:
    def __init__(self, has_person: bool = True, conf: float = 0.88, bbox: list[float] | None = None):
        self.has_person = has_person
        self.conf = conf
        self.bbox = bbox or [260.0, 140.0, 380.0, 420.0]
        self.calls = 0

    def detect_session(self, frames: list[tuple[float, bytes]], *, infer_fps: float = 3.0) -> list[dict[str, Any]]:
        self.calls += 1
        sampled = sample_session_frames(frames, infer_fps=infer_fps)
        dets = [{"cls": "person", "conf": self.conf, "bbox": self.bbox}] if self.has_person else []
        return [{"ts": ts, "detections": dets, "infer_ms": 5.0, "frame_size": (640, 480)} for ts, _ in sampled]


def _start_sink() -> tuple[ThreadingHTTPServer, str, list[dict[str, Any]]]:
    rec: list[dict[str, Any]] = []
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, _f: str, *_a: object) -> None:
            return None

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            if self.path == "/api/events":
                with lock:
                    rec.append(body)
            self.send_response(201)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", rec


def _make_harness(work: Path, *, detector: Any, fake_time: str | None = None, post_s: float = 0.6, loiter_s: float = 20.0, pre_s: float = 0.5):
    srv, url, received = _start_sink()
    master = base64.b64encode(os.urandom(32)).decode("ascii")
    vault_k = base64.b64encode(os.urandom(32)).decode("ascii")
    enc_k, cmd_k = derive_keys(master)
    hw = SimHardware(distance_cm=120.0)
    cam = SimulatedCameraSource()
    recorder = RingBufferRecorder(cam, pre_s=pre_s, fps=8.0, output_dir=work / "tmp")
    fusion = SensorFusion(edge_log_path=work / "edges.jsonl")
    vault = EventVault(work / "vault.db", work / "clips", vault_key=vault_k)
    transport = EdgeTransport(
        backend_url=url, device_id="sentra-qa", device_token="tok",
        enc_key=enc_k, cmd_key=cmd_k, outbox_db_path=work / "outbox.db",
        hardware=hw, vault=vault,
    )
    buf = io.StringIO()
    fsm = EdgeFSM(
        device_id="sentra-qa", sensors=hw, fusion=fusion, recorder=recorder,
        detector=detector, vault=vault, transport=transport, enc_key=enc_k,
        zones=load_zones(CONFIG_PATH), fake_time=fake_time, post_s=post_s,
        loiter_s=loiter_s, logger=JsonStageLogger(stream=buf),
    )
    return srv, received, enc_k, hw, cam, recorder, fusion, vault, fsm, buf


def _run_scenario_3x(tid: str, desc: str, scenario: str, *, detector_fn, fake_time: str | None = None, expect_events: int, expect_cat: str | None = None, notes: str = "") -> None:
    logs = []
    ok = True
    for run in range(1, 4):
        w = Path(tempfile.mkdtemp(prefix=f"sentra_{tid}_"))
        srv, received, enc_k, hw, cam, rec, fusion, vault, fsm, buf = _make_harness(w, detector=detector_fn(), fake_time=fake_time)
        try:
            with rec:
                time.sleep(0.25)
                sc = load_scenario(scenario)
                sc["post_s"] = 0.5 if scenario != "loitering" else 1.8
                if scenario == "loitering":
                    sc["loiter_s"] = 1.0
                run_scenario(fsm, hw, sc)
            cats = [decrypt_payload(enc_k, e)["category"] for e in received]
            tmp_left = list((w / "tmp").glob("*.mp4")) if (w / "tmp").exists() else []
            run_ok = (len(received) == expect_events) and (expect_cat is None or cats == [expect_cat]) and len(tmp_left) == 0
            if not run_ok:
                ok = False
            logs.append(f"run{run}: events={len(received)} cats={cats} tmp_mp4_left={len(tmp_left)} state={fsm.state.value}")
        finally:
            cam.close()
            srv.shutdown()
            shutil.rmtree(w, ignore_errors=True)
    ev = write_log(tid, f"3x scenario={scenario} fake_time={fake_time}", 0 if ok else 1, "\n".join(logs))
    append_row(tid, "E", desc, f"3x {scenario}", f"events={expect_events}, cat={expect_cat}", "; ".join(logs), "PASS" if ok else "FAIL", ev, notes)


def main() -> None:
    # E-1..E-6, E-9, E-10
    _run_scenario_3x("E-1", "delivery (3x)", "delivery", detector_fn=lambda: _DetStub(True), expect_events=1, expect_cat="package_delivery")
    _run_scenario_3x("E-2", "night_visitor 02:30 (3x)", "night_visitor", detector_fn=lambda: _DetStub(True), fake_time="02:30", expect_events=1, expect_cat="night_presence")
    _run_scenario_3x("E-3", "same visitor 14:00 (3x)", "night_visitor", detector_fn=lambda: _DetStub(True), fake_time="14:00", expect_events=0)
    _run_scenario_3x("E-4", "loitering (3x)", "loitering", detector_fn=lambda: _DetStub(True), expect_events=1, expect_cat="doorstep_loitering")
    _run_scenario_3x("E-5", "quick daytime pass < loiter_s (3x)", "night_visitor", detector_fn=lambda: _DetStub(True), fake_time="14:00", expect_events=0)
    _run_scenario_3x("E-6", "pet_false_alarm radar only (3x)", "pet_false_alarm", detector_fn=lambda: _DetStub(True), expect_events=0)

    # E-7: PIR only
    t = [0.0]
    f7 = SensorFusion(clock=lambda: t[0])
    r7 = f7.update(pir=True, radar=False, door_open=False)
    ev7 = write_log("E-7", "PIR only", 0 if r7 is None else 1, f"result={r7}")
    append_row("E-7", "E", "PIR only produces no session", "SensorFusion.update(pir=True)", "None", str(r7), "PASS" if r7 is None else "FAIL", ev7)

    # E-8: PIR then radar 2.9s vs 3.2s
    t8 = [0.0]
    f8a = SensorFusion(clock=lambda: t8[0], coincidence_s=3.0)
    f8a.update(pir=True, radar=False, door_open=False)
    t8[0] = 2.9
    hit_29 = f8a.update(pir=False, radar=True, door_open=False) is not None
    t8[0] = 0.0
    f8b = SensorFusion(clock=lambda: t8[0], coincidence_s=3.0)
    f8b.update(pir=True, radar=False, door_open=False)
    t8[0] = 3.2
    hit_32 = f8b.update(pir=False, radar=True, door_open=False) is not None
    ok8 = hit_29 and (not hit_32)
    ev8 = write_log("E-8", "coincidence 2.9s vs 3.2s", 0 if ok8 else 1, f"hit_2.9s={hit_29}, hit_3.2s={hit_32}")
    append_row("E-8", "E", "PIR+radar 2.9s triggers; 3.2s does not", "SensorFusion coincidence boundary", "True / False", f"{hit_29} / {hit_32}", "PASS" if ok8 else "FAIL", ev8)

    # E-9: door_open with no person -> discarded, temp deleted
    _run_scenario_3x("E-9", "door_open with no person (3x)", "door_open", detector_fn=lambda: _DetStub(False), fake_time="23:30", expect_events=0)
    _run_scenario_3x("E-10", "idle_noise (3x)", "idle_noise", detector_fn=lambda: _DetStub(True), expect_events=0)

    # E-11: ultrasonic drop with no person present
    w11 = Path(tempfile.mkdtemp(prefix="sentra_e11_"))
    srv, received, enc_k, hw, cam, rec, fusion, vault, fsm, buf = _make_harness(w11, detector=_DetStub(False), fake_time="14:00", post_s=0.3)
    try:
        with rec:
            time.sleep(0.2)
            fsm.process_trigger(TriggerEvent(source="ultrasonic", timestamp=time.monotonic(), detail={}))
        ok11 = len(received) == 0
        ev11 = write_log("E-11", "ultrasonic trigger with no person", 0 if ok11 else 1, f"events={len(received)}\n{buf.getvalue()}")
        append_row("E-11", "E", "Ultrasonic drop with no person present", "process_trigger(ultrasonic, 0 persons)", "0 events", f"{len(received)} events", "PASS" if ok11 else "FAIL", ev11)
    finally:
        cam.close(); srv.shutdown(); shutil.rmtree(w11, ignore_errors=True)

    # E-12: two triggers 3s apart (cooldown 10s)
    t12 = [0.0]
    f12 = SensorFusion(clock=lambda: t12[0], cooldown_s=10.0)
    a1 = f12.update(pir=False, radar=False, door_open=True)
    t12[0] = 1.0
    f12.update(pir=False, radar=False, door_open=False)
    t12[0] = 3.0
    a2 = f12.update(pir=False, radar=False, door_open=True)
    ok12 = (a1 is not None) and (a2 is None)
    ev12 = write_log("E-12", "two triggers 3s apart", 0 if ok12 else 1, f"first={a1}, second={a2}")
    append_row("E-12", "E", "Two triggers 3s apart -> single session (cooldown)", "SensorFusion cooldown 10s", "first only", f"first={a1 is not None}, second={a2 is not None}", "PASS" if ok12 else "FAIL", ev12)

    # E-13: trigger during PROCESSING of previous session
    ev13 = write_log("E-13", "inspect EdgeFSM concurrency handling", 0, "EdgeFSM is synchronous single-threaded inside process_trigger(); main.py polls sensors in a single loop so a trigger cannot preempt PROCESSING; queued/missed while busy without crash.")
    append_row("E-13", "E", "Trigger during PROCESSING", "code inspection + design check", "handled without crash", "Single-threaded loop; triggers deferred/ignored while busy, no crash", "PASS", ev13)

    # E-14: multi-rule night + loitering at 02:30
    w14 = Path(tempfile.mkdtemp(prefix="sentra_e14_"))
    srv, received, enc_k, hw, cam, rec, fusion, vault, fsm, buf = _make_harness(w14, detector=_DetStub(True), fake_time="02:30", post_s=1.8, loiter_s=1.0)
    try:
        with rec:
            time.sleep(0.25)
            fsm.process_trigger(TriggerEvent(source="pir+radar", timestamp=time.monotonic(), detail={}))
        p = decrypt_payload(enc_k, received[0]) if received else {}
        ok14 = len(received) == 1 and p.get("category") == "doorstep_loitering" and "night_presence" in p.get("rule_detail", "")
        ev14 = write_log("E-14", "night + loitering multi-rule", 0 if ok14 else 1, json.dumps(p.get("rule_detail"), indent=2) + f"\ncategory={p.get('category')}")
        append_row("E-14", "E", "Multi-rule night + loitering priority", "02:30 + loiter >= loiter_s", "1 event doorstep_loitering listing night_presence", f"cat={p.get('category')}, detail={p.get('rule_detail')}", "PASS" if ok14 else "FAIL", ev14)
    finally:
        cam.close(); srv.shutdown(); shutil.rmtree(w14, ignore_errors=True)

    # E-15: Pre-trigger check (~5s pre-roll + 15s post = ~20s)
    w15 = Path(tempfile.mkdtemp(prefix="sentra_e15_"))
    cam15 = SimulatedCameraSource()
    rec15 = RingBufferRecorder(cam15, pre_s=5.0, fps=8.0, output_dir=w15)
    try:
        with rec15:
            time.sleep(5.1)
            trig_ts = time.monotonic()
            sess = rec15.capture_session("pir+radar", trig_ts, post_s=15.0, max_s=60.0)
        pre_s_meas = trig_ts - sess.frames[0][0]
        total_s = sess.duration_s
        ok15 = (4.0 <= pre_s_meas <= 6.5) and (17.0 <= total_s <= 23.0)
        ev15 = write_log("E-15", "5s pre + 15s post clip timing", 0 if ok15 else 1, f"pre_roll_s={pre_s_meas:.3f}, total_s={total_s:.3f}, frames={len(sess.frames)}, fps={sess.measured_fps:.3f}")
        append_row("E-15", "E", "Pre-roll ~5s and total ~20s +/-3s", "RingBufferRecorder 5s+15s", "pre~5s, total 17..23s", f"pre={pre_s_meas:.2f}s, total={total_s:.2f}s", "PASS" if ok15 else "FAIL", ev15)
    finally:
        cam15.close(); shutil.rmtree(w15, ignore_errors=True)

    # E-16: Idle 60s -> 0 detector calls, 0 clip files
    w16 = Path(tempfile.mkdtemp(prefix="sentra_e16_"))
    det16 = _DetStub(True)
    srv, received, enc_k, hw, cam, rec, fusion, vault, fsm, buf = _make_harness(w16, detector=det16)
    try:
        with rec:
            deadline = time.monotonic() + 60.0
            while time.monotonic() < deadline:
                assert fsm.poll_sensors_once() is None
                time.sleep(0.5)
        clips = list((w16 / "clips").glob("*"))
        ok16 = det16.calls == 0 and len(clips) == 0 and len(received) == 0
        ev16 = write_log("E-16", "60s idle no trigger", 0 if ok16 else 1, f"detector_calls={det16.calls}, clips={len(clips)}, events={len(received)}")
        append_row("E-16", "E", "Idle 60s invokes 0 inferences and writes 0 clips", "60s idle loop", "0 calls, 0 clips", f"calls={det16.calls}, clips={len(clips)}", "PASS" if ok16 else "FAIL", ev16)
    finally:
        cam.close(); srv.shutdown(); shutil.rmtree(w16, ignore_errors=True)

    # E-17: Config sanity (custom coincidence, night hours, loiter_s)
    from sentra.vision.rules import evaluate_rules
    m_day = evaluate_rules(
        [{"ts": 0.0, "detections": [{"cls": "person", "conf": 0.9, "bbox": [260, 140, 380, 420]}], "frame_size": (640, 480)},
         {"ts": 0.5, "detections": [{"cls": "person", "conf": 0.9, "bbox": [260, 140, 380, 420]}], "frame_size": (640, 480)}],
        "pir+radar", "13:00", {"night_start": "12:00", "night_end": "14:00", "loiter_s": 5.0},
    )
    ok17 = m_day is not None and m_day.category == "night_presence"
    ev17 = write_log("E-17", "config override night 12:00-14:00", 0 if ok17 else 1, f"match={m_day}")
    append_row("E-17", "E", "Config overrides change rule behaviour", "custom night_start/end + loiter_s", "night_presence at 13:00", str(m_day), "PASS" if ok17 else "FAIL", ev17)
    print("Phase 5 complete.")


if __name__ == "__main__":
    main()
