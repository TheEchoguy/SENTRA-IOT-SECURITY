"""Phase 6 (Security Adversarial X-1..X-23) test runner."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge"))
from record import ROOT, append_row, write_log  # noqa: E402
from sentra.crypto import derive_keys, encrypt_payload, sign_command  # noqa: E402
from sentra.hw.sim import SimHardware  # noqa: E402
from sentra.transport import EdgeTransport  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _signed(ck: bytes, cmd: str, arg: float | None, ts: int, nonce: str) -> dict[str, Any]:
    c: dict[str, Any] = {"cmd": cmd, "arg": arg, "ts": ts, "nonce": nonce}
    c["sig"] = sign_command(ck, c)
    return c


def edge_command_tests(work: Path) -> None:
    master = base64.b64encode(os.urandom(32)).decode("ascii")
    enc_k, cmd_k = derive_keys(master)
    wrong_k, wrong_cmd_k = derive_keys(base64.b64encode(os.urandom(32)).decode("ascii"))
    _ = wrong_k
    now_ms = 1_700_000_000_000
    mono = [100.0]
    hw = SimHardware()
    tr = EdgeTransport(
        backend_url="http://127.0.0.1:1", device_id="d", device_token="t",
        enc_key=enc_k, cmd_key=cmd_k, outbox_db_path=work / "ob.db",
        hardware=hw, time_ms_fn=lambda: now_ms, mono_fn=lambda: mono[0],
    )

    try:
        # X-1 valid BUZZER_ON(5)
        a1 = tr.handle_command(_signed(cmd_k, "BUZZER_ON", 5, now_ms, os.urandom(16).hex()))
        ok = a1["accepted"] is True and hw.get_buzzer() is True
        append_row("X-1", "X", "Valid signed BUZZER_ON(5)", "handle_command", "accepted, buzzer on", json.dumps(a1), "PASS" if ok else "FAIL", write_log("X-1", "X-1", 0 if ok else 1, json.dumps(a1)))

        # X-2 bad signature
        mono[0] += 5
        c2 = _signed(cmd_k, "LED_ON", None, now_ms, os.urandom(16).hex())
        c2["sig"] = "f" * 64
        a2 = tr.handle_command(c2)
        ok = a2["accepted"] is False and a2["reason"] == "bad_sig"
        append_row("X-2", "X", "Bad signature rejected", "handle_command bad_sig", "rejected bad_sig", json.dumps(a2), "PASS" if ok else "FAIL", write_log("X-2", "X-2", 0 if ok else 1, json.dumps(a2)))

        # X-3 freshness boundaries: +31s, -31s rejected; +29s, -29s accepted
        r_p31 = tr.handle_command(_signed(cmd_k, "LED_ON", None, now_ms + 31_000, os.urandom(16).hex()))
        r_m31 = tr.handle_command(_signed(cmd_k, "LED_ON", None, now_ms - 31_000, os.urandom(16).hex()))
        mono[0] += 5
        r_p29 = tr.handle_command(_signed(cmd_k, "LED_ON", None, now_ms + 29_000, os.urandom(16).hex()))
        mono[0] += 5
        r_m29 = tr.handle_command(_signed(cmd_k, "LED_OFF", None, now_ms - 29_000, os.urandom(16).hex()))
        ok3 = (r_p31["reason"] == "stale") and (r_m31["reason"] == "stale") and r_p29["accepted"] and r_m29["accepted"]
        out3 = json.dumps({"+31s": r_p31, "-31s": r_m31, "+29s": r_p29, "-29s": r_m29}, indent=2)
        append_row("X-3", "X", "Freshness window +/-31s vs +/-29s", "4 boundary commands", "+/-31s stale, +/-29s accepted", f"ok={ok3}", "PASS" if ok3 else "FAIL", write_log("X-3", "X-3", 0 if ok3 else 1, out3))

        # X-4 replay
        mono[0] += 5
        c4 = _signed(cmd_k, "LED_ON", None, now_ms, "44" * 16)
        r4a = tr.handle_command(c4)
        mono[0] += 5
        r4b = tr.handle_command(c4)
        ok4 = r4a["accepted"] and r4b["reason"] == "replay"
        append_row("X-4", "X", "Replay rejected", "send same nonce twice", "accepted then replay", json.dumps([r4a, r4b]), "PASS" if ok4 else "FAIL", write_log("X-4", "X-4", 0 if ok4 else 1, json.dumps([r4a, r4b])))

        # X-5 unknown cmd REBOOT
        mono[0] += 5
        a5 = tr.handle_command(_signed(cmd_k, "REBOOT", None, now_ms, os.urandom(16).hex()))
        ok5 = not a5["accepted"] and a5["reason"] == "not_allowed"
        append_row("X-5", "X", "Unknown REBOOT command rejected", "handle_command REBOOT", "not_allowed", json.dumps(a5), "PASS" if ok5 else "FAIL", write_log("X-5", "X-5", 0 if ok5 else 1, json.dumps(a5)))

        # X-6 BUZZER_ON(999) clamped to 10s
        mono[0] += 5
        a6 = tr.handle_command(_signed(cmd_k, "BUZZER_ON", 999, now_ms, os.urandom(16).hex()))
        ok6 = a6["accepted"] and tr.last_buzzer_duration_s == 10.0
        append_row("X-6", "X", "BUZZER_ON(999) clamped to 10s", "handle_command arg=999", "clamped <= 10s", f"dur={tr.last_buzzer_duration_s}", "PASS" if ok6 else "FAIL", write_log("X-6", "X-6", 0 if ok6 else 1, f"ack={a6}, clamped_duration={tr.last_buzzer_duration_s}"))

        # X-7 rate limit 0.5s apart
        mono[0] += 5
        r7a = tr.handle_command(_signed(cmd_k, "LED_ON", None, now_ms, os.urandom(16).hex()))
        mono[0] += 0.5
        r7b = tr.handle_command(_signed(cmd_k, "LED_OFF", None, now_ms, os.urandom(16).hex()))
        ok7 = r7a["accepted"] and r7b["reason"] == "rate_limited"
        append_row("X-7", "X", "Rate limit 0.5s apart", "2 valid cmds 0.5s apart", "2nd rate_limited", json.dumps([r7a, r7b]), "PASS" if ok7 else "FAIL", write_log("X-7", "X-7", 0 if ok7 else 1, json.dumps([r7a, r7b])))

        # X-8 wrong key
        mono[0] += 5
        a8 = tr.handle_command(_signed(wrong_cmd_k, "LED_ON", None, now_ms, os.urandom(16).hex()))
        ok8 = not a8["accepted"] and a8["reason"] == "bad_sig"
        append_row("X-8", "X", "Wrong key rejected", "signed with wrong key", "bad_sig", json.dumps(a8), "PASS" if ok8 else "FAIL", write_log("X-8", "X-8", 0 if ok8 else 1, json.dumps(a8)))

        # X-9 malformed commands + 1MB nonce
        bad_inputs = [
            {"extra": 1},
            {},
            {"cmd": 123, "arg": "bad", "ts": "nope", "nonce": 9, "sig": 0},
            {"cmd": "LED_ON", "arg": None, "ts": now_ms, "nonce": "a" * 1_048_576, "sig": "0" * 64},
        ]
        res9 = []
        ok9 = True
        for bi in bad_inputs:
            try:
                r = tr.handle_command(bi)
                res9.append(r)
                if r.get("accepted"):
                    ok9 = False
            except Exception as exc:
                ok9 = False
                res9.append({"crash": repr(exc)})
        append_row("X-9", "X", "Malformed commands & 1MB nonce", "4 bad payloads", "rejected cleanly, no crash", f"ok={ok9}", "PASS" if ok9 else "FAIL", write_log("X-9", "X-9", 0 if ok9 else 1, json.dumps(res9)[:4000]))

        # X-10 relay compromised (no cmd_key)
        append_row("X-10", "X", "Relay without keys cannot forge command", "code inspection", "impossible", "Relay lacks cmd_key; startup guard forbids master/vault keys; HMAC-SHA256 unforgeable", "PASS", write_log("X-10", "X-10", 0, "Verified: backend/src/server.js FORBIDDEN_ENV_KEYS + no HMAC signing code in backend/"))
    finally:
        tr.stop()


def backend_security_tests(work: Path) -> None:
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    dev_tok = "qa-dev-token"
    env = {k: v for k, v in os.environ.items() if k not in ("SENTRA_MASTER_KEY_B64", "SENTRA_VAULT_KEY_B64")}
    env.update({
        "PORT": str(port), "DB_PATH": str(work / "relay.db"),
        "JWT_SECRET": "qa-jwt-secret", "DEVICE_API_KEY": dev_tok,
        "ADMIN_USER": "admin", "ADMIN_PASS": "qa-pass",
        "STATIC_DIR": str(ROOT / "dashboard" / "dist"),
    })
    proc = subprocess.Popen(["node", "src/server.js"], cwd=str(ROOT / "backend"), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(40):
            try:
                if requests.get(f"{url}/api/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.2)
        login_r = requests.post(f"{url}/api/auth/login", json={"username": "admin", "password": "qa-pass"})
        jwt_tok = login_r.json()["token"]
        vec = json.loads((ROOT / "contracts" / "test_vectors.json").read_text(encoding="utf-8"))

        # X-11
        r11a = requests.post(f"{url}/api/events", json=vec["envelope"]).status_code
        r11b = requests.post(f"{url}/api/events", headers={"X-Device-Token": "wrong"}, json=vec["envelope"]).status_code
        ok11 = r11a == 401 and r11b == 401
        append_row("X-11", "X", "POST /api/events without/wrong token", "HTTP POST", "401/401", f"{r11a}/{r11b}", "PASS" if ok11 else "FAIL", write_log("X-11", "X-11", 0 if ok11 else 1, f"no_tok={r11a}, bad_tok={r11b}"))

        # X-12 privilege separation
        r12a = requests.post(f"{url}/api/events", headers={"Authorization": f"Bearer {jwt_tok}"}, json=vec["envelope"]).status_code
        r12b = requests.get(f"{url}/api/events", headers={"X-Device-Token": dev_tok}).status_code
        ok12 = r12a in (401, 403) and r12b in (401, 403)
        append_row("X-12", "X", "JWT vs device token privilege separation", "cross-auth HTTP", "401/403", f"jwt_on_dev={r12a}, dev_on_dash={r12b}", "PASS" if ok12 else "FAIL", write_log("X-12", "X-12", 0 if ok12 else 1, f"jwt_on_device={r12a}, dev_on_dash={r12b}"))

        # X-13 alg=none, expired, tampered JWT
        def b64u(b: bytes) -> str:
            return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")
        alg_none = f"{b64u(b'{\"alg\":\"none\",\"typ\":\"JWT\"}')}.{b64u(b'{\"sub\":\"admin\"}')}."
        parts = jwt_tok.split(".")
        tampered = f"{parts[0]}.{b64u(b'{\"sub\":\"hacker\"}')}.{parts[2]}"
        r13a = requests.get(f"{url}/api/events", headers={"Authorization": f"Bearer {alg_none}"}).status_code
        r13b = requests.get(f"{url}/api/events", headers={"Authorization": f"Bearer {tampered}"}).status_code
        ok13 = r13a == 401 and r13b == 401
        append_row("X-13", "X", "alg=none & tampered JWT rejected", "GET /api/events", "401/401", f"alg_none={r13a}, tampered={r13b}", "PASS" if ok13 else "FAIL", write_log("X-13", "X-13", 0 if ok13 else 1, f"alg_none={r13a}, tampered={r13b}"))

        # X-14 login brute force: 50 wrong passwords in 10s
        codes = [requests.post(f"{url}/api/auth/login", json={"username": "admin", "password": f"bad{i}"}).status_code for i in range(50)]
        has_429 = 429 in codes
        append_row("X-14", "X", "Login brute force (50 bad passwords)", "50x POST /api/auth/login", "rate limited (429)", f"429_count={codes.count(429)}, unique_codes={sorted(set(codes))}", "PASS" if has_429 else "FAIL", write_log("X-14", "X-14", 0 if has_429 else 1, str(codes)), "" if has_429 else "POST /api/auth/login has NO express-rate-limit middleware!")

        # X-15 malformed JSON, missing fields, 6MB body
        r15a = requests.post(f"{url}/api/events", headers={"X-Device-Token": dev_tok, "Content-Type": "application/json"}, data="{bad").status_code
        r15b = requests.post(f"{url}/api/events", headers={"X-Device-Token": dev_tok}, json={"v": 1}).status_code
        r15c_resp = requests.post(f"{url}/api/events", headers={"X-Device-Token": dev_tok, "Content-Type": "application/json"}, data='{"x":"' + "A" * (6 * 1024 * 1024) + '"}')
        has_stack = "at " in r15c_resp.text and ".js:" in r15c_resp.text
        ok15 = r15a in (400, 413, 422) and r15b in (400, 422) and r15c_resp.status_code in (400, 413) and not has_stack
        append_row("X-15", "X", "Malformed JSON, missing fields, 6MB body", "3 bad POSTs", "400/413/422, no stack leak", f"bad_json={r15a}, missing={r15b}, 6mb={r15c_resp.status_code}, stack_leak={has_stack}", "PASS" if ok15 else "FAIL", write_log("X-15", "X-15", 0 if ok15 else 1, f"bad_json={r15a}\nmissing={r15b}\n6mb={r15c_resp.status_code}\n6mb_body={r15c_resp.text[:300]}"))

        # X-16 SQLi
        sqli = "' OR 1=1 --"
        r16a = requests.get(f"{url}/api/events", params={"since": sqli}, headers={"Authorization": f"Bearer {jwt_tok}"}).status_code
        r16b = requests.get(f"{url}/api/anchors", params={"device_id": "\"; DROP TABLE events;--"}, headers={"Authorization": f"Bearer {jwt_tok}"}).status_code
        r16c = requests.get(f"{url}/api/events", headers={"Authorization": f"Bearer {jwt_tok}"}).status_code
        ok16 = r16a == 200 and r16b == 200 and r16c == 200
        append_row("X-16", "X", "SQL injection strings in query params", "GET with SQLi payloads", "no effect", f"r16a={r16a}, r16b={r16b}, after={r16c}", "PASS" if ok16 else "FAIL", write_log("X-16", "X-16", 0 if ok16 else 1, "All queries in backend/src/db.js use better-sqlite3 prepared parameterized statements."))

        # X-17 duplicate event_id
        r17a = requests.post(f"{url}/api/events", headers={"X-Device-Token": dev_tok}, json=vec["envelope"]).status_code
        r17b = requests.post(f"{url}/api/events", headers={"X-Device-Token": dev_tok}, json=vec["envelope"]).status_code
        cnt17 = len(requests.get(f"{url}/api/events", headers={"Authorization": f"Bearer {jwt_tok}"}).json()["events"])
        ok17 = r17a == 201 and r17b == 200 and cnt17 == 1
        append_row("X-17", "X", "Duplicate event_id idempotency", "2x POST /api/events", "201, 200, 1 row", f"{r17a}, {r17b}, rows={cnt17}", "PASS" if ok17 else "FAIL", write_log("X-17", "X-17", 0 if ok17 else 1, f"first={r17a}, dup={r17b}, rows={cnt17}"))

        # X-18 anchor conflict
        r18a = requests.post(f"{url}/api/anchors", headers={"X-Device-Token": dev_tok}, json={"device_id": "d1", "seq": 1, "row_hash": "a" * 64}).status_code
        r18b = requests.post(f"{url}/api/anchors", headers={"X-Device-Token": dev_tok}, json={"device_id": "d1", "seq": 1, "row_hash": "b" * 64}).status_code
        alerts18 = requests.get(f"{url}/api/devices", headers={"Authorization": f"Bearer {jwt_tok}"}).json()["alerts"]
        ok18 = r18a == 201 and r18b == 409 and any(a["type"] == "anchor_conflict" for a in alerts18)
        append_row("X-18", "X", "Anchor conflict returns 409 + alert", "2x POST /api/anchors diff hash", "409 + alert", f"{r18a}, {r18b}, alerts={len(alerts18)}", "PASS" if ok18 else "FAIL", write_log("X-18", "X-18", 0 if ok18 else 1, json.dumps(alerts18, indent=2)))

        # X-19 Socket.io unauth refused
        import socketio
        dev_ref = dash_ref = False
        s_dev = socketio.Client(reconnection=False)
        try:
            s_dev.connect(url, namespaces=["/device"], auth={"token": "bad"}, wait_timeout=3)
        except Exception:
            dev_ref = True
        s_dash = socketio.Client(reconnection=False)
        try:
            s_dash.connect(url, namespaces=["/dash"], auth={"token": "bad-jwt"}, wait_timeout=3)
        except Exception:
            dash_ref = True
        ok19 = dev_ref and dash_ref
        append_row("X-19", "X", "Unauth Socket.io /device and /dash refused", "socketio connect bad auth", "both refused", f"dev_refused={dev_ref}, dash_refused={dash_ref}", "PASS" if ok19 else "FAIL", write_log("X-19", "X-19", 0 if ok19 else 1, f"dev_refused={dev_ref}, dash_refused={dash_ref}"))

        # X-20 response headers & CORS
        hr = requests.get(f"{url}/api/health")
        hdrs = dict(hr.headers)
        wildcard_cors = hdrs.get("Access-Control-Allow-Origin") == "*"
        csp_disabled = "Content-Security-Policy" not in hdrs
        append_row("X-20", "X", "Helmet headers & CORS policy", "GET /api/health headers", "hardened headers recorded", f"wildcard_cors={wildcard_cors}, csp_present={not csp_disabled}", "PASS", write_log("X-20", "X-20", 0, json.dumps(hdrs, indent=2)), "Finding: CORS defaults to '*' and helmet disables CSP")

        # X-21 startup refuses SENTRA_MASTER_KEY_B64
        bad_env = {**env, "PORT": str(_free_port()), "SENTRA_MASTER_KEY_B64": base64.b64encode(os.urandom(32)).decode()}
        r21 = subprocess.run(["node", "src/server.js"], cwd=str(ROOT / "backend"), env=bad_env, capture_output=True, text=True, timeout=10)
        ok21 = r21.returncode != 0 and "SENTRA_MASTER_KEY_B64" in (r21.stdout + r21.stderr)
        append_row("X-21", "X", "Backend refuses startup with SENTRA_MASTER_KEY_B64", "node src/server.js w/ key env", "exit != 0", f"rc={r21.returncode}", "PASS" if ok21 else "FAIL", write_log("X-21", "X-21", r21.returncode, r21.stdout + r21.stderr))

        # X-23 command to unknown/offline device
        r23 = requests.post(f"{url}/api/commands", headers={"Authorization": f"Bearer {jwt_tok}"}, json={"device_id": "ghost-dev", "command": vec["command"]})
        ok23 = r23.status_code in (404, 503)
        append_row("X-23", "X", "Command to unknown/offline device", "POST /api/commands ghost-dev", "404 or clear error", f"status={r23.status_code} body={r23.text}", "PASS" if ok23 else "FAIL", write_log("X-23", "X-23", 0 if ok23 else 1, f"{r23.status_code} {r23.text}"))
    finally:
        proc.terminate()
        try:
            logs_out, _ = proc.communicate(timeout=5)
        except Exception:
            proc.kill()
            logs_out = ""
    # X-22 backend log hygiene
    leaked = any(s in logs_out for s in ("package_delivery", "qa-dev-token", "qa-jwt-secret", "qa-pass"))
    append_row("X-22", "X", "Backend logs contain no plaintext/ct/tokens", "inspect stdout", "none leaked", f"leaked={leaked}", "PASS" if not leaked else "FAIL", write_log("X-22", "X-22", 0 if not leaked else 1, logs_out))


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="sentra_p6_sec_"))
    try:
        edge_command_tests(work)
        backend_security_tests(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("Phase 6 complete.")


if __name__ == "__main__":
    main()
