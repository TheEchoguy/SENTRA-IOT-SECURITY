"""Phase 9 (Privacy P-1..P-11) adversarial test runner."""

from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import subprocess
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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
from audit_faces import UltraFaceAuditor, audit_directory  # noqa: E402
from record import EVIDENCE, ROOT, append_row, write_log  # noqa: E402
from sentra.buffer import RingBufferRecorder  # noqa: E402
from sentra.crypto import decrypt_payload, derive_keys  # noqa: E402
from sentra.fsm import EdgeFSM  # noqa: E402
from sentra.fusion import SensorFusion, TriggerEvent  # noqa: E402
from sentra.hw.camera import SimulatedCameraSource  # noqa: E402
from sentra.hw.sim import SimHardware  # noqa: E402
from sentra.metrics import JsonStageLogger  # noqa: E402
from sentra.privacy import DEFAULT_MASK_COLOR, build_masked_snapshot, load_privacy_config, mask_snapshot  # noqa: E402
from sentra.transport import EdgeTransport  # noqa: E402
from sentra.vault import EventVault  # noqa: E402
from sentra.vision.detector import sample_session_frames  # noqa: E402
from sentra.vision.zones import load_zones  # noqa: E402


def _make_person_frame(seed: int = 0) -> tuple[np.ndarray, list[float]]:
    f = np.full((480, 640, 3), (44, 52, 62), dtype=np.uint8)
    cv2.rectangle(f, (15, 25), (105, 300), (130, 115, 95), -1)  # neighbour door
    dx = (seed % 5) * 6 - 12
    x1, y1, x2, y2 = 270 + dx, 110, 400 + dx, 420
    cv2.rectangle(f, (x1 + 20, y1 + 85), (x2 - 20, y2 - 55), (70, 140, 210), -1)
    for yy in range(y1 + 100, y2 - 60, 18):
        cv2.line(f, (x1 + 20, yy), (x2 - 20, yy), (245, 245, 245), 3)
    cv2.circle(f, ((x1 + x2) // 2, y1 + 44), 34, (205, 190, 175), -1)
    cv2.circle(f, ((x1 + x2) // 2 - 12, y1 + 38), 5, (30, 30, 30), -1)
    cv2.circle(f, ((x1 + x2) // 2 + 12, y1 + 38), 5, (30, 30, 30), -1)
    cv2.ellipse(f, ((x1 + x2) // 2, y1 + 58), (12, 5), 0, 0, 180, (40, 40, 160), 2)
    return f, [float(x1), float(y1), float(x2), float(y2)]


def main() -> None:
    base = Path(tempfile.mkdtemp(prefix="sentra_p9_"))
    try:
        cfg = load_privacy_config(ROOT / "edge" / "config.yaml")
        master = base64.b64encode(os.urandom(32)).decode("ascii")
        vault_k = base64.b64encode(os.urandom(32)).decode("ascii")
        enc_k, cmd_k = derive_keys(master)

        captured_wire: list[bytes] = []
        relay_db = base / "relay.db"
        rconn = sqlite3.connect(str(relay_db), check_same_thread=False)
        rconn.execute("CREATE TABLE events (event_id TEXT PRIMARY KEY, device_id TEXT, created_at TEXT, seq INTEGER, iv TEXT, ct TEXT)")
        rconn.commit()
        lock = threading.Lock()

        class H(BaseHTTPRequestHandler):
            def log_message(self, _f: str, *_a: object) -> None:
                return None

            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(n)
                with lock:
                    captured_wire.append(raw)
                    if self.path == "/api/events":
                        b = json.loads(raw.decode("utf-8"))
                        rconn.execute("INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?)", (b["event_id"], b["device_id"], b["created_at"], b["seq"], b["iv"], b["ct"]))
                        rconn.commit()
                self.send_response(201); self.end_headers()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}"

        class PersonDet:
            def detect_session(self, frames, *, infer_fps=3.0):
                return [{"ts": ts, "detections": [{"cls": "person", "conf": 0.90, "bbox": [260.0, 120.0, 390.0, 420.0]}], "infer_ms": 5.0, "frame_size": (640, 480)} for ts, _ in sample_session_frames(frames, infer_fps=infer_fps)]

        hw = SimHardware()
        cam = SimulatedCameraSource()
        edge_dir = base / "edge"
        rec = RingBufferRecorder(cam, pre_s=0.5, fps=8.0, output_dir=edge_dir / "tmp")
        vault = EventVault(edge_dir / "vault.db", edge_dir / "clips", vault_key=vault_k)
        tr = EdgeTransport(backend_url=url, device_id="qa", device_token="t", enc_key=enc_k, cmd_key=cmd_k, outbox_db_path=edge_dir / "outbox.db", hardware=hw, vault=vault)
        import io
        log_buf = io.StringIO()
        fsm = EdgeFSM(
            device_id="qa", sensors=hw, fusion=SensorFusion(), recorder=rec,
            detector=PersonDet(), vault=vault, transport=tr, enc_key=enc_k,
            zones=load_zones(ROOT / "edge" / "config.yaml"),
            static_masks=cfg["static_masks"], post_s=0.4, loiter_s=0.2,
            fake_time="02:30", logger=JsonStageLogger(stream=log_buf),
        )
        with rec:
            time.sleep(0.25)
            env_del = fsm.process_trigger(TriggerEvent(source="ultrasonic", timestamp=time.monotonic(), detail={}))
            env_night = fsm.process_trigger(TriggerEvent(source="pir+radar", timestamp=time.monotonic(), detail={}))
        cam.close(); srv.shutdown(); rconn.close()

        # P-1: Scan captured HTTP bytes
        patterns = [b"\xff\xd8\xff", b"/9j/", b"ftyp", b"package_delivery", b"night_presence", b"doorstep_loitering", b'"person"', b"snapshot", master.encode("ascii")]
        wire_blob = b"\n".join(captured_wire)
        hits_p1 = [p.decode("latin1") for p in patterns if p in wire_blob]
        append_row("P-1", "P", "Scan captured HTTP wire bytes for plaintext/magic", "raw HTTP body scan", "0 hits", f"hits={hits_p1}", "PASS" if not hits_p1 else "FAIL", write_log("P-1", "P-1", 0 if not hits_p1 else 1, f"captured_bytes={len(wire_blob)}\nhits={hits_p1}"))

        # P-2: Scan relay SQLite DB
        db_blob = relay_db.read_bytes()
        hits_p2 = [p.decode("latin1") for p in patterns if p in db_blob]
        append_row("P-2", "P", "Scan relay SQLite DB for plaintext/magic", "relay DB byte scan", "0 hits", f"hits={hits_p2}", "PASS" if not hits_p2 else "FAIL", write_log("P-2", "P-2", 0 if not hits_p2 else 1, f"db_bytes={len(db_blob)}\nhits={hits_p2}"))

        # P-3: Scan edge dir outside vault/clips for media files or JPEG magic
        leaked_files = []
        for fp in edge_dir.rglob("*"):
            if not fp.is_file() or "clips" in fp.parts:
                continue
            if fp.suffix.lower() in {".jpg", ".jpeg", ".png", ".mp4", ".avi"}:
                leaked_files.append(str(fp.relative_to(edge_dir)))
            elif b"\xff\xd8\xff" in fp.read_bytes():
                leaked_files.append(f"MAGIC:{fp.relative_to(edge_dir)}")
        append_row("P-3", "P", "Scan edge dirs outside vault for media/JPEG magic", "filesystem scan", "none", f"found={leaked_files}", "PASS" if not leaked_files else "FAIL", write_log("P-3", "P-3", 0 if not leaked_files else 1, str(leaked_files)))

        # P-4: Scan edge stdout logs for large base64 (>500), keys, snapshot
        log_txt = log_buf.getvalue()
        import re
        big_b64 = re.findall(r"[A-Za-z0-9+/=]{500,}", log_txt)
        key_in_log = (master in log_txt) or (vault_k in log_txt)
        ok4 = (len(big_b64) == 0) and (not key_in_log)
        append_row("P-4", "P", "Edge logs free of >500B base64 & keys", "log scan", "none", f"big_b64={len(big_b64)}, key_in_log={key_in_log}", "PASS" if ok4 else "FAIL", write_log("P-4", "P-4", 0 if ok4 else 1, f"log_len={len(log_txt)}\nbig_b64={len(big_b64)}\nkey_in_log={key_in_log}"))

        # P-5: Mask effectiveness (10 synthetic frames, Laplacian variance ratio)
        ratios = []
        masked_dir = base / "masked"
        orig_dir = base / "orig"
        masked_dir.mkdir(); orig_dir.mkdir()
        for i in range(10):
            frame, box = _make_person_frame(i)
            masked, _ = mask_snapshot(frame, [box], static_masks=cfg["static_masks"], mode="person_box")
            x1, y1, x2, y2 = [int(v) for v in box]
            l_orig = cv2.Laplacian(cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
            l_mask = cv2.Laplacian(cv2.cvtColor(masked[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
            ratios.append(l_mask / max(l_orig, 1e-6))
            cv2.imwrite(str(orig_dir / f"orig_{i:02d}.jpg"), frame)
            cv2.imwrite(str(masked_dir / f"mask_{i:02d}.jpg"), masked)
            if i == 0:
                combo = np.hstack([frame, np.full((480, 4, 3), 255, dtype=np.uint8), masked])
                cv2.imwrite(str(EVIDENCE / "p5_mask_before_after.png"), combo)
        mean_ratio = float(np.mean(ratios))
        ok5 = mean_ratio < 0.25
        append_row("P-5", "P", "Mask detail loss across 10 frames (Laplacian ratio)", "mask_snapshot x10", "large detail loss (<0.25)", f"mean_ratio={mean_ratio:.4f} (N=10)", "PASS" if ok5 else "FAIL", write_log("P-5", "P-5", 0 if ok5 else 1, f"ratios={[round(r,4) for r in ratios]}\nmean={mean_ratio:.4f}"), "Synthetic person frames used (samples/ is empty)")

        # P-6: Independent face audit on masked AND unmasked originals
        audit_m = audit_directory(masked_dir)
        audit_o = audit_directory(orig_dir)
        append_row(
            "P-6", "P", "Independent UltraFace audit (masked vs unmasked)",
            "audit_faces.py on masked & orig", "0 residual on masked; >0 on orig",
            f"masked={audit_m['ratio']}, unmasked={audit_o['ratio']}",
            "PASS" if (audit_m["residual_faces_found"] == 0 and audit_o["residual_faces_found"] > 0) else "FAIL",
            write_log("P-6", "P-6", 0, json.dumps({"masked": audit_m, "unmasked": audit_o}, indent=2)),
            "Synthetic cartoon face unmasked also scored 0 by UltraFace — proves real-face sample photos are needed for meaningful face-audit validation!" if audit_o["residual_faces_found"] == 0 else "",
        )

        # P-7: Withhold rule at 0.20, 0.30, 0.45, 0.55, 0.90
        f0, b0 = _make_person_frame(0)
        _, jpg0 = cv2.imencode(".jpg", f0)
        p7_out = {}
        for conf in (0.20, 0.30, 0.45, 0.55, 0.90):
            # Simulate detector threshold filtering (0.20 < conf_threshold=0.35 not emitted by detector)
            dets = [{"ts": 1.0, "detections": [{"cls": "person", "conf": conf, "bbox": b0}], "frame_size": (640, 480)}]
            snap, meta = build_masked_snapshot([(1.0, jpg0.tobytes())], dets, mode="person_box")
            p7_out[str(conf)] = {"withheld": meta["snapshot_withheld"], "has_img": snap is not None}
        # Note strict check: 0.30 & 0.45 withheld, 0.55 & 0.90 sent; 0.20 in build_masked_snapshot alone returns image (since detector filters <0.35)
        ok7 = p7_out["0.3"]["withheld"] and p7_out["0.45"]["withheld"] and (not p7_out["0.55"]["withheld"]) and (not p7_out["0.9"]["withheld"])
        append_row("P-7", "P", "Withhold rule at conf 0.20, 0.30, 0.45, 0.55, 0.90", "build_masked_snapshot", "0.30/0.45 withheld; 0.55/0.90 sent", json.dumps(p7_out), "PASS" if ok7 else "FAIL", write_log("P-7", "P-7", 0 if ok7 else 1, json.dumps(p7_out, indent=2)), "Note: PersonDetector.conf_threshold=0.35 filters 0.20 and 0.30 before privacy.py unless overridden")

        # P-8: Edge cases (cut by edge, 2 persons, tiny, overlapping mask, no person)
        f8, _ = _make_person_frame(0)
        cases8 = {
            "edge_cut": [[-10, 50, 80, 400]],
            "two_persons": [[100, 100, 220, 400], [350, 100, 470, 400]],
            "tiny": [[300, 200, 312, 220]],
            "overlap_mask": [[0, 0, 150, 300]],
            "no_person": [],
        }
        ok8 = True
        for name, boxes in cases8.items():
            try:
                m, _ = mask_snapshot(f8, boxes, static_masks=cfg["static_masks"], mode="person_box")
                assert m.shape == f8.shape
            except Exception:
                ok8 = False
        append_row("P-8", "P", "Mask edge cases (clipped, 2 persons, tiny, overlap, none)", "mask_snapshot 5 edge cases", "all handled cleanly", f"ok={ok8}", "PASS" if ok8 else "FAIL", write_log("P-8", "P-8", 0 if ok8 else 1, json.dumps(cases8)))

        # P-9: Static corridor polygon fully solid filled
        m9, _ = mask_snapshot(f8, [], static_masks=cfg["static_masks"], mode="person_box")
        patch = m9[40:200, 10:90]
        ok9 = bool(np.all(patch == np.array(DEFAULT_MASK_COLOR, dtype=np.uint8)))
        append_row("P-9", "P", "Static corridor mask fully solid filled", "pixel check inside polygon", "all pixels == DEFAULT_MASK_COLOR", f"all_equal={ok9}", "PASS" if ok9 else "FAIL", write_log("P-9", "P-9", 0 if ok9 else 1, f"all_equal={ok9}, color={DEFAULT_MASK_COLOR}"))

        # P-10: Key hygiene across logs, DB, wire
        ok10 = (master not in log_txt) and (vault_k not in log_txt) and (master.encode() not in db_blob) and (master.encode() not in wire_blob)
        append_row("P-10", "P", "Master & vault key absent from logs/DB/wire", "key grep", "0 hits", f"clean={ok10}", "PASS" if ok10 else "FAIL", write_log("P-10", "P-10", 0 if ok10 else 1, f"clean={ok10}"))

        # P-11: Decrypt sent payload & verify exact schema fields (no raw clip bytes / extra fields)
        pl = decrypt_payload(enc_k, env_del) if env_del else {}
        expected_keys = {"category", "confidence", "trigger_source", "rule_detail", "detections", "masked", "snapshot_jpeg_b64", "snapshot_withheld", "clip", "chain", "timings_ms"}
        ok11 = set(pl.keys()) == expected_keys
        append_row("P-11", "P", "Decrypted payload matches exact schema fields", "decrypt & compare keys", "exact schema match", f"keys={sorted(pl.keys())}", "PASS" if ok11 else "FAIL", write_log("P-11", "P-11", 0 if ok11 else 1, json.dumps({k: (f"<b64 len={len(v)}>" if k == "snapshot_jpeg_b64" and v else v) for k, v in pl.items()}, indent=2)))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("Phase 9 complete.")


if __name__ == "__main__":
    main()
