"""Automated 10-step end-to-end integration and security demo runner for SENTRA.

Starts a real Node.js blind-relay backend (serving built dashboard/dist) and a
real Python edge process in --simulate mode, executes all 10 verification steps,
prints a pass/fail summary with elapsed time, and cleanly shuts down all processes.
"""

from __future__ import annotations

import base64
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import requests
import socketio

REPO_ROOT = Path(__file__).resolve().parent.parent
EDGE_ROOT = REPO_ROOT / "edge"
BACKEND_ROOT = REPO_ROOT / "backend"
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))

from sentra.crypto import decrypt_payload, derive_keys, encrypt_payload, sign_command  # noqa: E402
from sentra.transport import OutboxStore  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(base_url: str, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = requests.get(f"{base_url}/api/health", timeout=1.0)
            if r.status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(0.2)
    raise RuntimeError(f"Backend did not become healthy at {base_url} within {timeout_s}s")


def _wait_for(predicate, *, desc: str, timeout_s: float = 15.0, interval_s: float = 0.25) -> Any:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(interval_s)
    raise AssertionError(f"Timed out waiting for: {desc}")


def _terminate_proc(proc: subprocess.Popen[str] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5.0)


def _fetch_decrypted_events(
    base_url: str, jwt_token: str, enc_key: bytes
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    r = requests.get(
        f"{base_url}/api/events?limit=200",
        headers={"Authorization": f"Bearer {jwt_token}"},
        timeout=5.0,
    )
    r.raise_for_status()
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for env in r.json()["events"]:
        out.append((env, decrypt_payload(enc_key, env)))
    return out


def _send_signed_cmd(
    base_url: str,
    jwt_token: str,
    device_id: str,
    command: dict[str, Any],
) -> requests.Response:
    return requests.post(
        f"{base_url}/api/commands",
        headers={"Authorization": f"Bearer {jwt_token}", "Content-Type": "application/json"},
        json={"device_id": device_id, "command": command},
        timeout=5.0,
    )


def _run_edge_scenario(
    python_bin: str,
    *,
    scenario: str,
    env: dict[str, str],
    data_dir: Path,
    fake_time: str | None = None,
) -> None:
    cmd = [
        python_bin,
        "-m",
        "sentra.main",
        "--simulate",
        "--camera",
        "sim",
        "--scenario",
        scenario,
        "--demo-person",
        "--data-dir",
        str(data_dir),
        "--once",
    ]
    if fake_time:
        cmd.extend(["--fake-time", fake_time])
    res = subprocess.run(cmd, cwd=str(EDGE_ROOT), env=env, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(
            f"Scenario '{scenario}' failed (exit {res.returncode}):\n{res.stdout}\n{res.stderr}"
        )


def main() -> int:
    t_start = time.monotonic()
    python_bin = sys.executable
    node_bin = shutil.which("node") or "node"

    work_dir = Path(tempfile.mkdtemp(prefix="sentra_demo_all_"))
    relay_db = work_dir / "relay.db"
    edge_data_dir = work_dir / "edge_data"
    edge_data_dir.mkdir(parents=True, exist_ok=True)

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    device_id = "sentra-demo-01"
    device_token = "demo-device-token-secret"
    jwt_secret = "demo-jwt-secret-value"
    admin_user = "admin"
    admin_pass = "sentra-demo-pass"

    master_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    vault_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    enc_key, cmd_key = derive_keys(master_b64)

    backend_proc: subprocess.Popen[str] | None = None
    edge_proc: subprocess.Popen[str] | None = None
    dash_sio = socketio.Client(reconnection=False)
    acks: list[dict[str, Any]] = []
    results: list[tuple[int, str, bool, str]] = []

    def record(step: int, label: str, ok: bool, detail: str = "") -> None:
        results.append((step, label, ok, detail))
        status = "PASS" if ok else "FAIL"
        suffix = f" ({detail})" if detail else ""
        print(f"[{status}] Step {step:02d}: {label}{suffix}", flush=True)

    try:
        # ── Step 1: Start Node.js blind-relay backend (NO master/vault keys in env) ──
        backend_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("SENTRA_MASTER_KEY_B64", "SENTRA_VAULT_KEY_B64")
        }
        backend_env.update(
            {
                "PORT": str(port),
                "DB_PATH": str(relay_db),
                "STATIC_DIR": str(REPO_ROOT / "dashboard" / "dist"),
                "JWT_SECRET": jwt_secret,
                "DEVICE_API_KEY": device_token,
                "ADMIN_USER": admin_user,
                "ADMIN_PASS": admin_pass,
                "MONITOR_INTERVAL_MS": "1000",
                "OFFLINE_TIMEOUT_MS": "5000",
            }
        )
        backend_proc = subprocess.Popen(
            [node_bin, "src/server.js"],
            cwd=str(BACKEND_ROOT),
            env=backend_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        _wait_for_health(base_url)
        login_res = requests.post(
            f"{base_url}/api/auth/login",
            json={"username": admin_user, "password": admin_pass},
            timeout=5.0,
        )
        login_res.raise_for_status()
        jwt_token = str(login_res.json()["token"])
        dash_html = requests.get(base_url, timeout=5.0)
        assert dash_html.status_code == 200 and "SENTRA" in dash_html.text
        record(1, "Start blind-relay backend serving built dashboard", True, base_url)

        # Subscribe to /dash Socket.io for live command:ack capture.
        @dash_sio.on("command:ack", namespace="/dash")
        def _on_ack(data: dict[str, Any]) -> None:
            acks.append(data)

        dash_sio.connect(
            base_url,
            namespaces=["/dash"],
            auth={"token": jwt_token},
            wait_timeout=5,
        )

        # ── Step 2: Start Python edge daemon in --simulate mode ──
        edge_env = dict(os.environ)
        edge_env.update(
            {
                "SENTRA_BACKEND_URL": base_url,
                "SENTRA_DEVICE_ID": device_id,
                "SENTRA_DEVICE_TOKEN": device_token,
                "SENTRA_MASTER_KEY_B64": master_b64,
                "SENTRA_VAULT_KEY_B64": vault_b64,
                "SENTRA_DATA_DIR": str(edge_data_dir),
                "SENTRA_HEARTBEAT_S": "1.0",
            }
        )
        edge_cmd = [
            python_bin,
            "-m",
            "sentra.main",
            "--simulate",
            "--camera",
            "sim",
            "--data-dir",
            str(edge_data_dir),
        ]
        edge_proc = subprocess.Popen(
            edge_cmd,
            cwd=str(EDGE_ROOT),
            env=edge_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )

        def _device_online() -> bool:
            d = requests.get(
                f"{base_url}/api/devices",
                headers={"Authorization": f"Bearer {jwt_token}"},
                timeout=3.0,
            ).json()["devices"]
            return any(x["device_id"] == device_id and x["status"] == "online" for x in d)

        _wait_for(_device_online, desc="edge device online heartbeat", timeout_s=15.0)
        record(2, "Start Python edge (--simulate) with heartbeat & /device socket", True, device_id)

        # ── Step 3: delivery -> package_delivery ──
        _run_edge_scenario(python_bin, scenario="delivery", env=edge_env, data_dir=edge_data_dir)
        events = _fetch_decrypted_events(base_url, jwt_token, enc_key)
        assert len(events) == 1 and events[0][1]["category"] == "package_delivery"
        record(3, "Run delivery scenario -> package_delivery", True, f"events={len(events)}")

        # ── Step 4: night_visitor (--fake-time 02:30) -> night_presence ──
        _run_edge_scenario(
            python_bin,
            scenario="night_visitor",
            env=edge_env,
            data_dir=edge_data_dir,
            fake_time="02:30",
        )
        events = _fetch_decrypted_events(base_url, jwt_token, enc_key)
        cats = [p["category"] for _, p in events]
        assert len(events) == 2 and "night_presence" in cats
        record(4, "Run night_visitor (--fake-time 02:30) -> night_presence", True, f"events={len(events)}")

        # ── Step 5: loitering -> doorstep_loitering ──
        _run_edge_scenario(python_bin, scenario="loitering", env=edge_env, data_dir=edge_data_dir)
        events = _fetch_decrypted_events(base_url, jwt_token, enc_key)
        cats = [p["category"] for _, p in events]
        assert len(events) == 3 and "doorstep_loitering" in cats
        record(5, "Run loitering scenario -> doorstep_loitering", True, f"events={len(events)}")

        # ── Step 6: pet_false_alarm -> 0 new events ──
        _run_edge_scenario(python_bin, scenario="pet_false_alarm", env=edge_env, data_dir=edge_data_dir)
        events = _fetch_decrypted_events(base_url, jwt_token, enc_key)
        assert len(events) == 3
        record(6, "Run pet_false_alarm scenario -> 0 new events", True, f"events={len(events)}")

        # ── Step 7: Signed BUZZER_ON -> accepted: true ──
        buzzer_cmd: dict[str, Any] = {
            "cmd": "BUZZER_ON",
            "arg": 5,
            "ts": int(time.time() * 1000),
            "nonce": os.urandom(16).hex(),
        }
        buzzer_cmd["sig"] = sign_command(cmd_key, buzzer_cmd)
        resp7 = _send_signed_cmd(base_url, jwt_token, device_id, buzzer_cmd)
        assert resp7.status_code == 202, resp7.text
        ack7 = _wait_for(
            lambda: next((a for a in acks if a.get("nonce") == buzzer_cmd["nonce"]), None),
            desc="BUZZER_ON accepted ack",
            timeout_s=10.0,
        )
        assert ack7["accepted"] is True and ack7["reason"] is None
        record(7, "Signed BUZZER_ON command -> accepted: true", True)

        # ── Step 8: Replay exact same signed command -> accepted: false, reason: replay ──
        acks.clear()
        resp8 = _send_signed_cmd(base_url, jwt_token, device_id, buzzer_cmd)
        assert resp8.status_code == 202, resp8.text
        ack8 = _wait_for(
            lambda: next((a for a in acks if a.get("nonce") == buzzer_cmd["nonce"]), None),
            desc="replayed BUZZER_ON ack",
            timeout_s=10.0,
        )
        assert ack8["accepted"] is False and ack8["reason"] == "replay"
        record(8, "Replay exact signed command -> rejected: replay", True)

        # ── Step 9: Stop edge -> offline alert -> queue offline event -> restart -> drain ──
        _terminate_proc(edge_proc)
        edge_proc = None

        def _device_offline_and_alerted() -> bool:
            data = requests.get(
                f"{base_url}/api/devices",
                headers={"Authorization": f"Bearer {jwt_token}"},
                timeout=3.0,
            ).json()
            is_off = any(x["device_id"] == device_id and x["status"] == "offline" for x in data["devices"])
            has_alert = any(a["type"] == "offline" for a in data["alerts"])
            return is_off and has_alert

        _wait_for(_device_offline_and_alerted, desc="offline status + alert", timeout_s=12.0)

        # Enqueue one synthetic offline event into the edge outbox while edge is stopped.
        offline_eid = str(uuid.uuid4())
        offline_payload = {
            "category": "system",
            "confidence": 1.0,
            "trigger_source": "door",
            "rule_detail": "queued while edge offline",
            "detections": [],
            "masked": {"mode": "none", "persons": 0, "faces_found": 0},
            "snapshot_jpeg_b64": None,
            "snapshot_withheld": False,
            "clip": {"sha256": "0" * 64, "stored_bytes": 0, "seconds": 0.0, "raw_bytes_equiv": 0},
            "chain": {"seq": 0, "row_hash": "0" * 64},
            "timings_ms": {
                "freeze_to_infer": 0.0,
                "infer": 0.0,
                "mask": 0.0,
                "store": 0.0,
                "encrypt": 0.0,
                "send": 0.0,
                "processing_total": 0.0,
                "time_to_alert": 0.0,
            },
        }
        offline_env = encrypt_payload(
            enc_key,
            offline_payload,
            event_id=offline_eid,
            device_id=device_id,
            created_at="2026-12-19T08:05:00Z",
            seq=999,
        )
        OutboxStore(edge_data_dir / "outbox.db").enqueue_envelope(offline_env)

        # Restart edge and confirm offline queued event drains cleanly with no duplicates.
        edge_proc = subprocess.Popen(
            edge_cmd,
            cwd=str(EDGE_ROOT),
            env=edge_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        _wait_for(_device_online, desc="edge back online after restart", timeout_s=15.0)

        def _offline_drained() -> bool:
            evts = _fetch_decrypted_events(base_url, jwt_token, enc_key)
            ids = [e["event_id"] for e, _ in evts]
            return offline_eid in ids and len(ids) == len(set(ids))

        _wait_for(_offline_drained, desc="offline outbox drained", timeout_s=12.0)
        record(9, "Offline alert on stop + zero-dup drain on restart", True)

        # ── Step 10: Tamper recompute-chain + VERIFY_CHAIN -> ANCHOR MISMATCH ──
        tamper_res = subprocess.run(
            [
                python_bin,
                str(EDGE_ROOT / "tools" / "tamper_demo.py"),
                "recompute-chain",
                "--db",
                str(edge_data_dir / "vault.db"),
                "--seq",
                "1",
                "--category",
                "laundered_event",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert tamper_res.returncode == 0, tamper_res.stderr

        # Allow > 2.0s command rate-limit window before sending VERIFY_CHAIN.
        time.sleep(2.1)
        acks.clear()
        verify_cmd: dict[str, Any] = {
            "cmd": "VERIFY_CHAIN",
            "arg": None,
            "ts": int(time.time() * 1000),
            "nonce": os.urandom(16).hex(),
        }
        verify_cmd["sig"] = sign_command(cmd_key, verify_cmd)
        resp10 = _send_signed_cmd(base_url, jwt_token, device_id, verify_cmd)
        assert resp10.status_code == 202, resp10.text

        def _chain_mismatch_arrived() -> str | None:
            for _, p in _fetch_decrypted_events(base_url, jwt_token, enc_key):
                if p["category"] == "chain_check" and "ANCHOR MISMATCH" in p["rule_detail"]:
                    return str(p["rule_detail"])
            return None

        verdict = _wait_for(_chain_mismatch_arrived, desc="chain_check ANCHOR MISMATCH", timeout_s=15.0)
        record(10, "recompute-chain + VERIFY_CHAIN -> ANCHOR MISMATCH", True, verdict)

        # Quick blind-relay DB privacy sanity check (no JPEG magic bytes or plaintext categories).
        relay_raw = relay_db.read_bytes()
        assert b"\xff\xd8\xff" not in relay_raw, "Raw JPEG magic bytes found in relay DB!"
        for word in (b"package_delivery", b"night_presence", b"doorstep_loitering", b"ANCHOR MISMATCH"):
            assert word not in relay_raw, f"Plaintext '{word.decode()}' found in relay DB!"

    finally:
        if dash_sio.connected:
            dash_sio.disconnect()
        _terminate_proc(edge_proc)
        _terminate_proc(backend_proc)
        shutil.rmtree(work_dir, ignore_errors=True)

    elapsed = time.monotonic() - t_start
    passed = sum(1 for _, _, ok, _ in results if ok)
    print("-" * 64)
    print(f"Summary: {passed}/10 steps passed in {elapsed:.2f}s (relay DB privacy check: OK)")
    return 0 if passed == 10 else 1


if __name__ == "__main__":
    sys.exit(main())
