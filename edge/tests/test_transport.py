"""Tests for EdgeTransport outbox offline drain, anchors, heartbeat, and command validation."""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from sentra.crypto import decrypt_payload, derive_keys, encrypt_payload, sign_command
from sentra.hw.sim import SimHardware
from sentra.transport import EdgeTransport
from sentra.vault import EventVault


class _MockRelayState:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {}
        self.event_posts = 0
        self.anchors: list[dict[str, Any]] = []
        self.heartbeats: list[dict[str, Any]] = []
        self.online = True
        self.lock = threading.Lock()


def _start_mock_relay(state: _MockRelayState) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: object) -> None:
            return None

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not state.online:
                self.send_response(503)
                self.end_headers()
                return

            if self.headers.get("X-Device-Token") != "dev-token-123":
                self.send_response(401)
                self.end_headers()
                return

            with state.lock:
                if self.path == "/api/events":
                    state.event_posts += 1
                    eid = body["event_id"]
                    is_dup = eid in state.events
                    state.events[eid] = body
                    self.send_response(200 if is_dup else 201)
                    self.end_headers()
                    return
                if self.path == "/api/anchors":
                    state.anchors.append(body)
                    self.send_response(201)
                    self.end_headers()
                    return
                if self.path == "/api/heartbeat":
                    state.heartbeats.append(body)
                    self.send_response(200)
                    self.end_headers()
                    return

            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def _make_keys() -> tuple[bytes, bytes]:
    master = base64.b64encode(os.urandom(32)).decode("ascii")
    return derive_keys(master)


def _signed_cmd(
    cmd_key: bytes,
    cmd: str,
    *,
    arg: float | None = None,
    ts: int,
    nonce: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"cmd": cmd, "arg": arg, "ts": ts, "nonce": nonce}
    payload["sig"] = sign_command(cmd_key, payload)
    return payload


def test_outbox_offline_queue_and_idempotent_drain(tmp_path: Path) -> None:
    enc_key, cmd_key = _make_keys()
    vault_key = base64.b64encode(os.urandom(32)).decode("ascii")
    vault = EventVault(tmp_path / "vault.db", tmp_path / "clips", vault_key=vault_key)

    raw_clip = tmp_path / "clip.mp4"
    raw_clip.write_bytes(b"TEST_CLIP" * 20)
    vault.append_event(
        event_id="11111111-1111-4111-8111-111111111111",
        device_id="sentra-edge-01",
        created_at="2026-12-19T08:00:00Z",
        category="package_delivery",
        plaintext_clip_path=raw_clip,
    )

    state = _MockRelayState()
    state.online = False
    server, base_url = _start_mock_relay(state)
    try:
        transport = EdgeTransport(
            backend_url=base_url,
            device_id="sentra-edge-01",
            device_token="dev-token-123",
            enc_key=enc_key,
            cmd_key=cmd_key,
            outbox_db_path=tmp_path / "outbox.db",
            vault=vault,
        )

        # Enqueue 2 envelopes; duplicate enqueue of same event_id is ignored.
        for i in (1, 2):
            env = encrypt_payload(
                enc_key,
                {"category": "package_delivery", "i": i},
                event_id=f"00000000-0000-4000-8000-00000000000{i}",
                device_id="sentra-edge-01",
                created_at=f"2026-12-19T08:00:0{i}Z",
                seq=i,
            )
            assert transport.enqueue_envelope(env) is True
            assert transport.enqueue_envelope(env) is False  # idempotent

        assert transport.outbox.queue_depth() == 2

        # Offline drain fails and schedules exponential backoff.
        sent, failed = transport.drain_outbox_once(now_ts=1000.0)
        assert (sent, failed) == (0, 2)
        assert transport.outbox.queue_depth() == 2

        # Before backoff window expires, nothing is retried.
        assert transport.drain_outbox_once(now_ts=1000.5) == (0, 0)

        # Server comes online; advance past backoff -> full drain with zero duplicates.
        state.online = True
        sent, failed = transport.drain_outbox_once(now_ts=1010.0)
        assert (sent, failed) == (2, 0)
        assert transport.outbox.queue_depth() == 0
        assert len(state.events) == 2
        assert state.event_posts == 2

        # Anchor drains too.
        a_sent, a_failed = transport.drain_anchors_once()
        assert (a_sent, a_failed) == (1, 0)
        assert len(state.anchors) == 1

        # Heartbeat succeeds.
        assert transport.send_heartbeat() is True
        assert len(state.heartbeats) == 1
        assert state.heartbeats[0]["queue_depth"] == 0
    finally:
        server.shutdown()


def test_commands_accepted_and_buzzer_clamped(tmp_path: Path) -> None:
    enc_key, cmd_key = _make_keys()
    vault_key = base64.b64encode(os.urandom(32)).decode("ascii")
    vault = EventVault(tmp_path / "vault.db", tmp_path / "clips", vault_key=vault_key)
    raw = tmp_path / "c.mp4"
    raw.write_bytes(b"CLIP" * 10)
    vault.append_event(
        event_id="22222222-2222-4222-8222-222222222222",
        device_id="sentra-edge-01",
        created_at="2026-12-19T08:00:00Z",
        category="package_delivery",
        plaintext_clip_path=raw,
    )

    hw = SimHardware()
    now_ms = 1_700_000_000_000
    mono = [100.0]

    transport = EdgeTransport(
        backend_url="http://127.0.0.1:1",
        device_id="sentra-edge-01",
        device_token="tok",
        enc_key=enc_key,
        cmd_key=cmd_key,
        outbox_db_path=tmp_path / "outbox.db",
        hardware=hw,
        vault=vault,
        time_ms_fn=lambda: now_ms,
        mono_fn=lambda: mono[0],
    )

    try:
        # BUZZER_ON with arg=30 must be clamped to <= 10.0s.
        c1 = _signed_cmd(cmd_key, "BUZZER_ON", arg=30, ts=now_ms, nonce="a" * 32)
        ack1 = transport.handle_command(c1)
        assert ack1 == {"nonce": "a" * 32, "cmd": "BUZZER_ON", "accepted": True, "reason": None}
        assert hw.get_buzzer() is True
        assert transport.last_buzzer_duration_s == 10.0

        # LED_ON after cooldown.
        mono[0] += 2.5
        c2 = _signed_cmd(cmd_key, "LED_ON", arg=None, ts=now_ms, nonce="b" * 32)
        ack2 = transport.handle_command(c2)
        assert ack2 == {"nonce": "b" * 32, "cmd": "LED_ON", "accepted": True, "reason": None}
        assert hw.get_led() is True

        # VERIFY_CHAIN enqueues an encrypted chain_check envelope.
        mono[0] += 2.5
        c3 = _signed_cmd(cmd_key, "VERIFY_CHAIN", arg=None, ts=now_ms, nonce="c" * 32)
        ack3 = transport.handle_command(c3)
        assert ack3 == {"nonce": "c" * 32, "cmd": "VERIFY_CHAIN", "accepted": True, "reason": None}

        pending = transport.outbox.pending()
        assert len(pending) == 1
        decrypted = decrypt_payload(enc_key, pending[0]["envelope"])
        assert decrypted["category"] == "chain_check"
        assert decrypted["rule_detail"] == "LOCAL_OK_UNVERIFIED (relay unreachable)"
    finally:
        transport.stop()
        time.sleep(0.05)


def test_commands_rejected_all_five_reasons(tmp_path: Path) -> None:
    enc_key, cmd_key = _make_keys()
    now_ms = 1_700_000_000_000
    mono = [100.0]

    transport = EdgeTransport(
        backend_url="http://127.0.0.1:1",
        device_id="sentra-edge-01",
        device_token="tok",
        enc_key=enc_key,
        cmd_key=cmd_key,
        outbox_db_path=tmp_path / "outbox.db",
        time_ms_fn=lambda: now_ms,
        mono_fn=lambda: mono[0],
    )

    # 1. bad_sig
    bad_sig = _signed_cmd(cmd_key, "LED_ON", ts=now_ms, nonce="1" * 32)
    bad_sig["sig"] = "0" * 64
    assert transport.handle_command(bad_sig) == {
        "nonce": "1" * 32,
        "cmd": "LED_ON",
        "accepted": False,
        "reason": "bad_sig",
    }

    # 2. stale (> 30s)
    stale = _signed_cmd(cmd_key, "LED_ON", ts=now_ms - 31_000, nonce="2" * 32)
    assert transport.handle_command(stale) == {
        "nonce": "2" * 32,
        "cmd": "LED_ON",
        "accepted": False,
        "reason": "stale",
    }

    # 3. replay (accepted first, then replayed)
    valid = _signed_cmd(cmd_key, "LED_ON", ts=now_ms, nonce="3" * 32)
    assert transport.handle_command(valid)["accepted"] is True
    mono[0] += 5.0
    assert transport.handle_command(valid) == {
        "nonce": "3" * 32,
        "cmd": "LED_ON",
        "accepted": False,
        "reason": "replay",
    }

    # 4. not_allowed
    not_allowed = _signed_cmd(cmd_key, "UNLOCK_DOOR", ts=now_ms, nonce="4" * 32)
    assert transport.handle_command(not_allowed) == {
        "nonce": "4" * 32,
        "cmd": "UNLOCK_DOOR",
        "accepted": False,
        "reason": "not_allowed",
    }

    # 5. rate_limited (< 2.0s since last accepted command)
    fresh = _signed_cmd(cmd_key, "LED_ON", ts=now_ms, nonce="5" * 32)
    assert transport.handle_command(fresh)["accepted"] is True
    mono[0] += 0.5
    too_fast = _signed_cmd(cmd_key, "LED_OFF", ts=now_ms, nonce="6" * 32)
    assert transport.handle_command(too_fast) == {
        "nonce": "6" * 32,
        "cmd": "LED_OFF",
        "accepted": False,
        "reason": "rate_limited",
    }

    assert [r["reason"] for r in transport.rejected_commands] == [
        "bad_sig",
        "stale",
        "replay",
        "not_allowed",
        "rate_limited",
    ]
