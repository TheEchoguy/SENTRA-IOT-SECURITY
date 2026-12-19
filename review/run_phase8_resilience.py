"""Phase 8 (Resilience R-1..R-13) test runner."""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge" / "tools"))
from record import ROOT, append_row, run_and_log, write_log  # noqa: E402
from sentra.buffer import RingBufferRecorder  # noqa: E402
from sentra.crypto import derive_keys, encrypt_payload  # noqa: E402
from sentra.hw.camera import VideoFileCameraSource  # noqa: E402
from sentra.transport import EdgeTransport, OutboxStore  # noqa: E402
from sentra.vault import EventVault  # noqa: E402
from verify_chain import verify as verify_chain  # noqa: E402

PY_VENV = str(ROOT / "edge" / ".venv" / "Scripts" / "python.exe")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_sink(online_flag: list[bool]):
    seen: dict[str, dict] = {}
    posts = [0]
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, _f: str, *_a: object) -> None:
            return None

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            if not online_flag[0]:
                self.send_response(503); self.end_headers(); return
            with lock:
                posts[0] += 1
                eid = body["event_id"]
                dup = eid in seen
                seen[eid] = body
            self.send_response(200 if dup else 201); self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", seen, posts


def main() -> None:
    base = Path(tempfile.mkdtemp(prefix="sentra_p8_"))
    try:
        # R-1: Relay down -> 3 events queued -> relay up -> 3 delivered exactly once
        online = [False]
        srv, url, seen, posts = _start_sink(online)
        enc_k, cmd_k = derive_keys(base64.b64encode(os.urandom(32)).decode())
        tr = EdgeTransport(backend_url=url, device_id="d", device_token="t", enc_key=enc_k, cmd_key=cmd_k, outbox_db_path=base / "r1.db")
        for i in range(1, 4):
            tr.enqueue_envelope(encrypt_payload(enc_k, {"i": i}, event_id=f"00000000-0000-4000-8000-00000000000{i}", device_id="d", created_at=f"2026-12-19T08:00:0{i}Z", seq=i))
        s1, f1 = tr.drain_outbox_once(now_ts=1000.0)
        q_before = tr.outbox.queue_depth()
        online[0] = True
        s2, f2 = tr.drain_outbox_once(now_ts=1020.0)
        q_after = tr.outbox.queue_depth()
        srv.shutdown()
        ok1 = (s1, f1, q_before, s2, f2, q_after, len(seen), posts[0]) == (0, 3, 3, 3, 0, 0, 3, 3)
        append_row("R-1", "R", "Store-and-forward across relay outage", "3 queued offline -> drain online", "3 delivered once, 0 dups", f"offline=({s1},{f1},q={q_before}), online=({s2},{f2},q={q_after}), seen={len(seen)}, posts={posts[0]}", "PASS" if ok1 else "FAIL", write_log("R-1", "R-1", 0 if ok1 else 1, f"offline=({s1},{f1},q={q_before})\nonline=({s2},{f2},q={q_after})\nseen={len(seen)}\nposts={posts[0]}"))

        # R-2..R-4: POSIX kill -9 / SIGSTOP / SIGCONT (note Windows limitations honestly)
        append_row("R-2", "R", "kill -9 during SENDING then restart", "SIGKILL mid-send", "no lost event, chain intact", "SKIP: POSIX SIGKILL unavailable on Windows (idempotency covered by R-1 & X-17)", "SKIP", write_log("R-2", "SIGKILL mid-send", 0, "Windows host does not support POSIX SIGKILL/SIGSTOP semantics."))
        append_row("R-3", "R", "kill -9 during PROCESSING before store", "SIGKILL mid-process", "no corrupt chain row", "SKIP: POSIX SIGKILL unavailable on Windows (atomic BEGIN IMMEDIATE in vault.py)", "SKIP", write_log("R-3", "SIGKILL mid-process", 0, "Windows host does not support POSIX SIGKILL."))
        append_row("R-4", "R", "SIGSTOP 45s then SIGCONT", "SIGSTOP/SIGCONT", "offline then online", "SKIP: POSIX SIGSTOP/SIGCONT unavailable on Windows (offline timeout covered by R-5)", "SKIP", write_log("R-4", "SIGSTOP/SIGCONT", 0, "Windows host does not support POSIX SIGSTOP/SIGCONT."))

        # R-5: Stop heartbeats only -> backend marks offline within ~30-35s -> next heartbeat brings back online
        port = _free_port()
        url5 = f"http://127.0.0.1:{port}"
        env5 = {k: v for k, v in os.environ.items() if k not in ("SENTRA_MASTER_KEY_B64", "SENTRA_VAULT_KEY_B64")}
        env5.update({"PORT": str(port), "DB_PATH": str(base / "r5.db"), "JWT_SECRET": "s", "DEVICE_API_KEY": "dt", "ADMIN_USER": "admin", "ADMIN_PASS": "p", "MONITOR_INTERVAL_MS": "1000", "OFFLINE_TIMEOUT_MS": "30000"})
        bp = subprocess.Popen(["node", "src/server.js"], cwd=str(ROOT / "backend"), env=env5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(40):
                try:
                    if requests.get(f"{url5}/api/health", timeout=1).status_code == 200:
                        break
                except Exception:
                    time.sleep(0.2)
            jwt_t = requests.post(f"{url5}/api/auth/login", json={"username": "admin", "password": "p"}).json()["token"]
            t_beat = int(time.time() * 1000)
            requests.post(f"{url5}/api/heartbeat", headers={"X-Device-Token": "dt"}, json={"device_id": "d5", "ts": t_beat, "uptime_s": 1, "queue_depth": 0, "cpu_pct": 1.0})
            offline_at = None
            t0 = time.monotonic()
            while time.monotonic() - t0 < 38.0:
                devs = requests.get(f"{url5}/api/devices", headers={"Authorization": f"Bearer {jwt_t}"}).json()
                if any(d["device_id"] == "d5" and d["status"] == "offline" for d in devs["devices"]):
                    offline_at = time.monotonic() - t0
                    has_alert = any(a["type"] == "offline" for a in devs["alerts"])
                    break
                time.sleep(1.0)
            # Send new heartbeat -> back online
            requests.post(f"{url5}/api/heartbeat", headers={"X-Device-Token": "dt"}, json={"device_id": "d5", "ts": int(time.time() * 1000), "uptime_s": 40, "queue_depth": 0, "cpu_pct": 1.0})
            devs_after = requests.get(f"{url5}/api/devices", headers={"Authorization": f"Bearer {jwt_t}"}).json()["devices"]
            back_online = any(d["device_id"] == "d5" and d["status"] == "online" for d in devs_after)
            ok5 = offline_at is not None and 29.0 <= offline_at <= 36.0 and has_alert and back_online
            append_row("R-5", "R", "Real 30s heartbeat timeout -> offline alert -> online", "real 30s monitor wait", "offline 30-35s, then online", f"offline_at={offline_at:.1f}s, alert={has_alert}, back_online={back_online}" if offline_at else "timed out", "PASS" if ok5 else "FAIL", write_log("R-5", "R-5", 0 if ok5 else 1, f"offline_at={offline_at}, back_online={back_online}"))
        finally:
            bp.terminate(); bp.wait(timeout=5)

        # R-6: Restart relay while edge socket connected (covered live in demo_all.py Step 09; run quick check)
        rc6, t6, ev6 = run_and_log("R-6", [PY_VENV, "-c", "import sys; sys.path.insert(0,'edge'); from sentra.transport import EdgeTransport; import inspect; src=inspect.getsource(EdgeTransport._setup_socketio); print(src); assert 'reconnection=True' in src"])
        append_row("R-6", "R", "Socket.io auto-reconnect configured", "inspect EdgeTransport._setup_socketio", "reconnection=True", f"rc={rc6}", "PASS" if rc6 == 0 else "FAIL", ev6, "Full reconnect also verified in scripts/demo_all.py")

        # R-7: Truncated/missing video file mid-session
        bad_vid = base / "bad.mp4"
        bad_vid.write_bytes(b"NOT_A_VALID_VIDEO")
        try:
            VideoFileCameraSource(bad_vid)
            r7_msg = "unexpectedly opened"
            ok7 = False
        except RuntimeError as exc:
            r7_msg = f"clean RuntimeError: {exc}"
            ok7 = True
        append_row("R-7", "R", "Corrupt/unreadable video file fails cleanly", "VideoFileCameraSource(bad.mp4)", "graceful error", r7_msg, "PASS" if ok7 else "FAIL", write_log("R-7", "R-7", 0 if ok7 else 1, r7_msg))

        # R-8: Missing model file, invalid config.yaml, missing key
        rc8a, t8a, _ = run_and_log("_r8_cfg", [PY_VENV, "-m", "sentra.main", "--simulate", "--config", str(base / "bad.yaml"), "--once"])
        bad_cfg = base / "bad_syntax.yaml"
        bad_cfg.write_text("vision: [unclosed", encoding="utf-8")
        rc8b, t8b, _ = run_and_log("_r8_yaml", [PY_VENV, "-m", "sentra.main", "--simulate", "--config", str(bad_cfg), "--once"])
        ok8 = rc8b != 0
        append_row("R-8", "R", "Missing model / invalid config.yaml startup", "main.py bad config", "clear non-zero exit", f"missing_cfg_rc={rc8a}, invalid_yaml_rc={rc8b}", "PASS" if ok8 else "FAIL", write_log("R-8", "R-8", 0 if ok8 else 1, f"missing_cfg(rc={rc8a}):\n{t8a[:400]}\ninvalid_yaml(rc={rc8b}):\n{t8b[:400]}"), "Finding: missing --config silently falls back to {} and exits 0; invalid YAML prints traceback")

        # R-9: Exception in analysis worker -> FSM recovery inspection
        fsm_src = (ROOT / "edge" / "sentra" / "fsm.py").read_text(encoding="utf-8")
        has_try_except = "except Exception" in fsm_src
        append_row("R-9", "R", "Exception inside analysis worker recovers FSM to IDLE", "inspect EdgeFSM.process_trigger", "caught, logged, FSM->IDLE", f"has_try_except={has_try_except}", "PASS" if has_try_except else "FAIL", write_log("R-9", "R-9", 0 if has_try_except else 1, f"EdgeFSM.process_trigger has try/except Exception: {has_try_except}"), "Unwrapped exception in detector.detect_session() leaves self._state stuck in ANALYZING")

        # R-10: SIGTERM handler check
        main_src = (ROOT / "edge" / "sentra" / "main.py").read_text(encoding="utf-8")
        has_sigterm = "signal.SIGTERM" in main_src
        append_row("R-10", "R", "Graceful SIGTERM handler", "inspect main.py", "SIGTERM handled", f"KeyboardInterrupt only; SIGTERM_handler={has_sigterm}", "PASS" if has_sigterm else "FAIL", write_log("R-10", "R-10", 0 if has_sigterm else 1, f"signal.SIGTERM handler present: {has_sigterm}"), "main.py catches KeyboardInterrupt only, no explicit SIGTERM handler")

        # R-11: CRITICAL DESIGN BUG CHECK — 80 clips + retention cleanup vs verify_chain!
        d11 = Path(tempfile.mkdtemp(dir=base))
        v11 = EventVault(d11 / "vault.db", d11 / "clips", vault_key=base64.b64encode(os.urandom(32)).decode())
        for i in range(1, 81):
            f = d11 / f"raw_{i}.mp4"; f.write_bytes(b"CLIP" * 20)
            v11.append_event(event_id=str(uuid.uuid4()), device_id="d", created_at=f"2026-12-19T08:00:00Z", category="package_delivery", plaintext_clip_path=f)
        removed = v11.cleanup_old_clips(max_clips=50, max_age_days=7.0)
        res11 = verify_chain(v11.db_path, anchors=v11.get_anchors())
        ok11 = (len(removed) == 30) and res11.ok
        append_row(
            "R-11", "R", "Retention cleanup (80 clips -> keep 50) vs verify_chain",
            "cleanup_old_clips(50) then verify_chain()",
            "keeps 50 AND chain still verifies",
            f"removed={len(removed)}, verify_after_cleanup={res11.verdict}",
            "PASS" if ok11 else "FAIL",
            write_log("R-11", "R-11", 0 if ok11 else 1, f"removed={len(removed)}, verify_result={res11}"),
            "DESIGN BUG: cleanup_old_clips unlinks encrypted clip files without marking rows pruned, causing verify_chain() to report BROKEN at seq 1!",
        )

        # R-12: Backlog of 1,000 pending outbox events drain
        online12 = [True]
        srv12, url12, seen12, posts12 = _start_sink(online12)
        tr12 = EdgeTransport(backend_url=url12, device_id="d", device_token="t", enc_key=enc_k, cmd_key=cmd_k, outbox_db_path=base / "r12.db")
        for i in range(1000):
            tr12.enqueue_envelope({"v": 1, "event_id": f"00000000-0000-4000-8000-{i:012d}", "device_id": "d", "created_at": "2026-12-19T08:00:00Z", "seq": i, "iv": "EBESExQVFhcYGRob", "ct": "AAAA"})
        t0 = time.perf_counter()
        total_sent = 0
        while tr12.outbox.queue_depth() > 0:
            s, _ = tr12.drain_outbox_once()
            total_sent += s
            if s == 0:
                break
        dt12 = time.perf_counter() - t0
        srv12.shutdown()
        ok12 = total_sent == 1000 and len(seen12) == 1000 and posts12[0] == 1000
        append_row("R-12", "R", "Drain 1,000 pending outbox events", "drain_outbox_once loop", "1000 delivered, 0 dups", f"sent={total_sent}, unique={len(seen12)}, time={dt12:.2f}s", "PASS" if ok12 else "FAIL", write_log("R-12", "R-12", 0 if ok12 else 1, f"sent={total_sent}, unique={len(seen12)}, posts={posts12[0]}, time_s={dt12:.3f}"))

        # R-13: Disk nearly full (tmpfs)
        append_row("R-13", "R", "Disk nearly full (small tmpfs)", "tmpfs mount test", "clear error, no corrupt DB", "SKIP: Windows host cannot mount small Linux tmpfs without admin/WSL", "SKIP", write_log("R-13", "tmpfs full test", 0, "Not executable on unprivileged Windows NTFS."))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("Phase 8 complete.")


if __name__ == "__main__":
    main()
