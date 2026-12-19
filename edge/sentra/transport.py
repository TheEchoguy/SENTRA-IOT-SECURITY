"""SQLite outbox, anchor shipper, heartbeat sender, and Socket.io /device command listener."""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil
import requests
import socketio

from sentra.crypto import encrypt_payload, verify_command
from sentra.hw.gpio import ActuatorInterface
from sentra.vault import EventVault

logger = logging.getLogger("sentra.transport")

ALLOWED_COMMANDS = frozenset({"BUZZER_ON", "LED_ON", "LED_OFF", "VERIFY_CHAIN"})
STALE_WINDOW_MS = 30_000
REPLAY_CACHE_SIZE = 1000
MIN_COMMAND_INTERVAL_S = 2.0
BUZZER_DEFAULT_S = 5.0
BUZZER_MAX_S = 10.0
MAX_BACKOFF_S = 60.0

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _backoff_delay_s(attempts: int) -> float:
    return min(MAX_BACKOFF_S, float(2 ** min(max(0, attempts), 6)))


class OutboxStore:
    """Idempotent SQLite outbox storing encrypted envelopes pending relay delivery."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS outbox (
                    event_id TEXT PRIMARY KEY,
                    envelope_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_try_ts REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )

    def enqueue_envelope(self, envelope: dict[str, Any]) -> bool:
        """Insert an envelope idempotently by ``event_id``. Returns True if newly inserted."""
        event_id = str(envelope["event_id"])
        created_at = str(envelope.get("created_at") or _iso_now())
        encoded = json.dumps(envelope, separators=(",", ":"), sort_keys=True)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO outbox (event_id, envelope_json, status, attempts, next_try_ts, created_at)
                VALUES (?, ?, 'pending', 0, 0, ?)
                """,
                (event_id, encoded, created_at),
            )
            return cur.rowcount == 1

    def pending(self, *, now_ts: float | None = None, limit: int = 50) -> list[dict[str, Any]]:
        now = time.time() if now_ts is None else float(now_ts)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT event_id, envelope_json, attempts
                FROM outbox
                WHERE status = 'pending' AND next_try_ts <= ?
                ORDER BY created_at ASC, rowid ASC
                LIMIT ?
                """,
                (now, int(limit)),
            ).fetchall()
        return [
            {
                "event_id": str(r["event_id"]),
                "envelope": json.loads(str(r["envelope_json"])),
                "attempts": int(r["attempts"]),
            }
            for r in rows
        ]

    def queue_depth(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM outbox WHERE status = 'pending'").fetchone()
        return int(row[0]) if row else 0

    def mark_sent(self, event_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE outbox SET status = 'sent', attempts = attempts + 1 WHERE event_id = ?",
                (str(event_id),),
            )

    def mark_retry(self, event_id: str, attempts: int, *, now_ts: float | None = None) -> float:
        now = time.time() if now_ts is None else float(now_ts)
        next_attempts = int(attempts) + 1
        next_try = now + _backoff_delay_s(next_attempts)
        with self._connect() as conn:
            conn.execute(
                "UPDATE outbox SET attempts = ?, next_try_ts = ? WHERE event_id = ?",
                (next_attempts, next_try, str(event_id)),
            )
        return next_try

    def status_counts(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM outbox GROUP BY status"
            ).fetchall()
        return {str(r["status"]): int(r["cnt"]) for r in rows}


class EdgeTransport:
    """Manages outbound relay HTTP delivery, heartbeats, and Socket.io ``/device`` commands."""

    def __init__(
        self,
        *,
        backend_url: str,
        device_id: str,
        device_token: str,
        enc_key: bytes,
        cmd_key: bytes,
        outbox_db_path: str | Path,
        hardware: ActuatorInterface | None = None,
        vault: EventVault | None = None,
        heartbeat_interval_s: float = 10.0,
        drain_interval_s: float = 2.0,
        time_ms_fn: Callable[[], int] | None = None,
        mono_fn: Callable[[], float] | None = None,
    ) -> None:
        self.backend_url = backend_url.rstrip("/")
        self.device_id = device_id
        self.device_token = device_token
        self.enc_key = enc_key
        self.cmd_key = cmd_key
        self.outbox = OutboxStore(outbox_db_path)
        self.hardware = hardware
        self.vault = vault
        self.heartbeat_interval_s = float(heartbeat_interval_s)
        self.drain_interval_s = float(drain_interval_s)

        self._time_ms = time_ms_fn if time_ms_fn is not None else (lambda: int(time.time() * 1000))
        self._mono = mono_fn if mono_fn is not None else time.monotonic
        self._start_mono = self._mono()

        self._seen_nonces: OrderedDict[str, None] = OrderedDict()
        self._cmd_lock = threading.Lock()
        self._last_accepted_mono: float | None = None
        self._buzzer_timer: threading.Timer | None = None
        self.last_buzzer_duration_s: float | None = None
        self._chain_check_seq = 100000

        self._stop_event = threading.Event()
        self._sender_thread: threading.Thread | None = None
        self._heartbeat_thread: threading.Thread | None = None
        self._sio: socketio.Client | None = None
        self.rejected_commands: list[dict[str, Any]] = []

    def _headers(self) -> dict[str, str]:
        return {
            "X-Device-Token": self.device_token,
            "Content-Type": "application/json",
        }

    def enqueue_envelope(self, envelope: dict[str, Any]) -> bool:
        return self.outbox.enqueue_envelope(envelope)

    def drain_outbox_once(self, *, now_ts: float | None = None, timeout: float = 5.0) -> tuple[int, int]:
        """Attempt to send all ready pending envelopes. Returns ``(sent_count, failed_count)``."""
        sent = 0
        failed = 0
        url = f"{self.backend_url}/api/events"
        for item in self.outbox.pending(now_ts=now_ts):
            event_id = item["event_id"]
            try:
                resp = requests.post(url, json=item["envelope"], headers=self._headers(), timeout=timeout)
                if resp.status_code in (200, 201):
                    self.outbox.mark_sent(event_id)
                    sent += 1
                else:
                    self.outbox.mark_retry(event_id, item["attempts"], now_ts=now_ts)
                    failed += 1
            except requests.RequestException:
                self.outbox.mark_retry(event_id, item["attempts"], now_ts=now_ts)
                failed += 1
        return sent, failed

    def drain_anchors_once(self, *, timeout: float = 5.0) -> tuple[int, int]:
        """Attempt to POST pending vault anchors to ``/api/anchors``."""
        if self.vault is None:
            return 0, 0
        sent = 0
        failed = 0
        url = f"{self.backend_url}/api/anchors"
        for entry in self.vault.pending_anchors():
            seq = entry["seq"]
            payload = {"device_id": self.device_id, "seq": seq, "row_hash": entry["row_hash"]}
            try:
                resp = requests.post(url, json=payload, headers=self._headers(), timeout=timeout)
                if resp.status_code in (200, 201):
                    self.vault.mark_anchor_sent(seq)
                    sent += 1
                else:
                    self.vault.record_anchor_attempt(seq)
                    failed += 1
            except requests.RequestException:
                self.vault.record_anchor_attempt(seq)
                failed += 1
        return sent, failed

    def send_heartbeat(self, *, timeout: float = 5.0) -> bool:
        """Send a single heartbeat payload to ``POST /api/heartbeat``."""
        payload = {
            "device_id": self.device_id,
            "ts": self._time_ms(),
            "uptime_s": round(max(0.0, self._mono() - self._start_mono), 2),
            "queue_depth": self.outbox.queue_depth(),
            "cpu_pct": float(psutil.cpu_percent(interval=None)),
        }
        try:
            resp = requests.post(
                f"{self.backend_url}/api/heartbeat",
                json=payload,
                headers=self._headers(),
                timeout=timeout,
            )
            return resp.status_code in (200, 201)
        except requests.RequestException:
            return False

    def _record_nonce(self, nonce: str) -> None:
        self._seen_nonces[nonce] = None
        self._seen_nonces.move_to_end(nonce)
        while len(self._seen_nonces) > REPLAY_CACHE_SIZE:
            self._seen_nonces.popitem(last=False)

    def _reject(self, command: dict[str, Any], reason: str) -> dict[str, Any]:
        raw_nonce = command.get("nonce")
        safe_nonce = raw_nonce[:64] if isinstance(raw_nonce, str) else raw_nonce
        ack = {
            "nonce": raw_nonce,
            "cmd": command.get("cmd"),
            "accepted": False,
            "reason": reason,
        }
        self.rejected_commands.append(ack)
        logger.warning(
            json.dumps(
                {
                    "event": "command_rejected",
                    "nonce": safe_nonce,
                    "cmd": command.get("cmd"),
                    "accepted": False,
                    "reason": reason,
                }
            )
        )
        return ack

    def _execute_command(self, command: dict[str, Any]) -> None:
        cmd = str(command["cmd"])
        arg = command.get("arg")

        if cmd == "BUZZER_ON":
            duration = BUZZER_DEFAULT_S if arg is None else max(0.0, min(BUZZER_MAX_S, float(arg)))
            self.last_buzzer_duration_s = duration
            if self.hardware is not None:
                self.hardware.set_buzzer(True)
                if self._buzzer_timer is not None:
                    self._buzzer_timer.cancel()
                if duration > 0:
                    self._buzzer_timer = threading.Timer(
                        duration, lambda: self.hardware.set_buzzer(False) if self.hardware else None
                    )
                    self._buzzer_timer.daemon = True
                    self._buzzer_timer.start()
        elif cmd == "LED_ON":
            if self.hardware is not None:
                self.hardware.set_led(True)
        elif cmd == "LED_OFF":
            if self.hardware is not None:
                self.hardware.set_led(False)
        elif cmd == "VERIFY_CHAIN":
            verdict = "MISSING rows"
            tip_seq = 0
            tip_hash = "0" * 64
            if self.vault is not None:
                from verify_chain import verify as verify_vault_chain  # noqa: PLC0415

                result = verify_vault_chain(
                    self.vault.db_path,
                    backend_url=self.backend_url,
                    device_token=self.device_token,
                )
                verdict = result.verdict
                tip_seq = result.tip_seq
                tip_hash = result.tip_hash

            self._chain_check_seq += 1
            created_at = _iso_now()
            event_id = str(uuid.uuid4())
            payload = {
                "category": "chain_check",
                "confidence": 1.0,
                "trigger_source": "door",
                "rule_detail": verdict,
                "detections": [],
                "masked": {"mode": "none", "persons": 0, "faces_found": 0},
                "snapshot_jpeg_b64": None,
                "snapshot_withheld": False,
                "clip": {"sha256": "0" * 64, "stored_bytes": 0, "seconds": 0.0, "raw_bytes_equiv": 0},
                "chain": {"seq": tip_seq, "row_hash": tip_hash},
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
            envelope = encrypt_payload(
                self.enc_key,
                payload,
                event_id=event_id,
                device_id=self.device_id,
                created_at=created_at,
                seq=self._chain_check_seq,
            )
            self.enqueue_envelope(envelope)

    def handle_command(self, command: dict[str, Any]) -> dict[str, Any]:
        """Validate and execute an inbound command, returning the exact ``ack`` payload."""
        with self._cmd_lock:
            # 1. bad_sig
            if not verify_command(self.cmd_key, command):
                return self._reject(command, "bad_sig")

            # 2. stale
            ts = command.get("ts")
            if not isinstance(ts, (int, float)) or abs(self._time_ms() - int(ts)) > STALE_WINDOW_MS:
                return self._reject(command, "stale")

            # 3. replay
            nonce = str(command.get("nonce", ""))
            if not nonce or nonce in self._seen_nonces:
                return self._reject(command, "replay")
            self._record_nonce(nonce)

            # 4. not_allowed
            cmd = str(command.get("cmd", ""))
            if cmd not in ALLOWED_COMMANDS:
                return self._reject(command, "not_allowed")

            # 5. rate_limited
            now_mono = self._mono()
            if (
                self._last_accepted_mono is not None
                and (now_mono - self._last_accepted_mono) < MIN_COMMAND_INTERVAL_S
            ):
                return self._reject(command, "rate_limited")

            self._last_accepted_mono = now_mono

        self._execute_command(command)
        ack = {
            "nonce": command.get("nonce"),
            "cmd": command.get("cmd"),
            "accepted": True,
            "reason": None,
        }
        logger.info(json.dumps({"event": "command_accepted", **ack}))
        return ack

    def _sender_loop(self) -> None:
        while not self._stop_event.is_set():
            self.drain_outbox_once()
            self.drain_anchors_once()
            self._stop_event.wait(self.drain_interval_s)

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set():
            self.send_heartbeat()
            self._stop_event.wait(self.heartbeat_interval_s)

    def _setup_socketio(self) -> None:
        sio = socketio.Client(reconnection=True, reconnection_delay=1, reconnection_delay_max=30)

        @sio.on("command", namespace="/device")
        def _on_command(data: dict[str, Any]) -> None:
            ack = self.handle_command(data)
            sio.emit("ack", ack, namespace="/device")

        self._sio = sio
        try:
            sio.connect(
                self.backend_url,
                namespaces=["/device"],
                auth={"token": self.device_token, "device_id": self.device_id},
                wait_timeout=5,
            )
        except Exception as exc:
            logger.warning(json.dumps({"event": "socketio_connect_failed", "error": str(exc)}))

    def start(self, *, connect_socket: bool = True) -> None:
        """Start background outbox sender, heartbeat loop, and optional Socket.io listener."""
        self._stop_event.clear()
        self._sender_thread = threading.Thread(target=self._sender_loop, name="sentra-outbox", daemon=True)
        self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop, name="sentra-heartbeat", daemon=True)
        self._sender_thread.start()
        self._heartbeat_thread.start()
        if connect_socket:
            self._setup_socketio()

    def stop(self) -> None:
        """Stop all background threads, timers, and Socket.io connection."""
        self._stop_event.set()
        if self._buzzer_timer is not None:
            self._buzzer_timer.cancel()
        if self._sio is not None and self._sio.connected:
            try:
                self._sio.disconnect()
            except Exception:
                pass
        if self._sender_thread is not None:
            self._sender_thread.join(timeout=3.0)
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=3.0)
