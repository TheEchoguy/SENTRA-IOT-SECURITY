"""Encrypted local clip vault, tamper-evident SQLite hash chain, and anchor queue."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

GENESIS_PREV = "0" * 64
KEY_LEN = 32
IV_LEN = 12


@dataclass(frozen=True)
class VaultEntry:
    """Metadata for a single appended vault row."""

    seq: int
    event_id: str
    device_id: str
    created_at: str
    category: str
    clip_path: Path
    clip_sha256: str
    clip_bytes: int
    prev_hash: str
    row_hash: str


def compute_row_hash(prev_hash: str, record: dict[str, Any]) -> str:
    """Compute the exact contract SHA-256 hash-chain link for an event row."""
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> tuple[str, int]:
    """Compute ``(hex_digest, byte_size)`` of a file on disk."""
    h = hashlib.sha256()
    total = 0
    with Path(path).open("rb") as handle:
        while chunk := handle.read(65536):
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def _load_vault_key(vault_key: bytes | str | None = None) -> bytes:
    """Load and validate the 32-byte edge-only AES-256-GCM vault key."""
    key_input = vault_key if vault_key is not None else os.environ.get("SENTRA_VAULT_KEY_B64")
    if key_input is None:
        raise ValueError("Vault key not provided and SENTRA_VAULT_KEY_B64 is not set")
    raw = base64.b64decode(key_input) if isinstance(key_input, str) else key_input
    if len(raw) != KEY_LEN:
        raise ValueError(f"Vault key must be {KEY_LEN} bytes, got {len(raw)}")
    return raw


def _secure_delete(path: Path) -> None:
    """Overwrite a temporary plaintext file with zeros before unlinking it."""
    if not path.exists():
        return
    try:
        size = path.stat().st_size
        if size > 0:
            with path.open("r+b") as handle:
                remaining = size
                zero_chunk = b"\x00" * min(65536, size)
                while remaining > 0:
                    write_n = min(len(zero_chunk), remaining)
                    handle.write(zero_chunk[:write_n])
                    remaining -= write_n
                handle.flush()
                os.fsync(handle.fileno())
    finally:
        path.unlink(missing_ok=True)


def encrypt_clip_file(
    plaintext_path: str | Path,
    dest_path: str | Path,
    vault_key: bytes,
    *,
    secure_delete_source: bool = True,
) -> tuple[str, int]:
    """Encrypt ``plaintext_path`` as ``iv(12) || ct || tag`` into ``dest_path``.

    Securely deletes the plaintext source file once encrypted output is flushed.
    Returns ``(clip_sha256, clip_bytes)`` of the stored encrypted file.
    """
    src = Path(plaintext_path)
    dst = Path(dest_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    plaintext = src.read_bytes()
    iv = os.urandom(IV_LEN)
    ct_and_tag = AESGCM(vault_key).encrypt(iv, plaintext, None)
    blob = iv + ct_and_tag

    with dst.open("wb") as handle:
        handle.write(blob)
        handle.flush()
        os.fsync(handle.fileno())

    if secure_delete_source:
        _secure_delete(src)

    return hashlib.sha256(blob).hexdigest(), len(blob)


def decrypt_clip_file(encrypted_path: str | Path, vault_key: bytes | str) -> bytes:
    """Decrypt a stored vault clip (``iv(12) || ct || tag``) back into raw MP4 bytes."""
    key = _load_vault_key(vault_key)
    blob = Path(encrypted_path).read_bytes()
    if len(blob) < IV_LEN + 16:
        raise ValueError("Encrypted clip file is truncated")
    iv = blob[:IV_LEN]
    ct_and_tag = blob[IV_LEN:]
    return AESGCM(key).decrypt(iv, ct_and_tag, None)


class EventVault:
    """SQLite-backed encrypted clip vault with hash-chained log and anchor queue."""

    def __init__(
        self,
        db_path: str | Path,
        clips_dir: str | Path,
        vault_key: bytes | str | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.clips_dir = Path(clips_dir)
        self._vault_key = _load_vault_key(vault_key)

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events_log (
                    seq INTEGER PRIMARY KEY,
                    event_id TEXT UNIQUE,
                    device_id TEXT,
                    created_at TEXT,
                    category TEXT,
                    clip_path TEXT,
                    clip_sha256 TEXT,
                    clip_bytes INTEGER,
                    prev_hash TEXT,
                    row_hash TEXT,
                    clip_pruned INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS anchor_queue (
                    seq INTEGER PRIMARY KEY,
                    row_hash TEXT,
                    sent INTEGER DEFAULT 0,
                    attempts INTEGER DEFAULT 0
                );
                """
            )
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(events_log)").fetchall()
            }
            if "clip_pruned" not in cols:
                conn.execute("ALTER TABLE events_log ADD COLUMN clip_pruned INTEGER DEFAULT 0")

    def append_event(
        self,
        *,
        event_id: str,
        device_id: str,
        created_at: str,
        category: str,
        plaintext_clip_path: str | Path,
        secure_delete_source: bool = True,
    ) -> VaultEntry:
        """Encrypt the raw clip, securely delete the temp file, append row + anchor atomically."""
        enc_clip_path = self.clips_dir / f"{event_id}.mp4.enc"
        clip_sha256, clip_bytes = encrypt_clip_file(
            plaintext_clip_path,
            enc_clip_path,
            self._vault_key,
            secure_delete_source=secure_delete_source,
        )

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT seq, row_hash FROM events_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            if row is None:
                seq = 1
                prev_hash = GENESIS_PREV
            else:
                seq = int(row["seq"]) + 1
                prev_hash = str(row["row_hash"])

            record = {
                "seq": seq,
                "event_id": event_id,
                "device_id": device_id,
                "created_at": created_at,
                "category": category,
                "clip_sha256": clip_sha256,
                "clip_bytes": clip_bytes,
            }
            row_hash = compute_row_hash(prev_hash, record)

            conn.execute(
                """
                INSERT INTO events_log (
                    seq, event_id, device_id, created_at, category,
                    clip_path, clip_sha256, clip_bytes, prev_hash, row_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    seq,
                    event_id,
                    device_id,
                    created_at,
                    category,
                    str(enc_clip_path),
                    clip_sha256,
                    clip_bytes,
                    prev_hash,
                    row_hash,
                ),
            )
            conn.execute(
                """
                INSERT INTO anchor_queue (seq, row_hash, sent, attempts)
                VALUES (?, ?, 0, 0)
                """,
                (seq, row_hash),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return VaultEntry(
            seq=seq,
            event_id=event_id,
            device_id=device_id,
            created_at=created_at,
            category=category,
            clip_path=enc_clip_path,
            clip_sha256=clip_sha256,
            clip_bytes=clip_bytes,
            prev_hash=prev_hash,
            row_hash=row_hash,
        )

    def get_anchors(self) -> dict[int, str]:
        """Return ``{seq: row_hash}`` for all queued anchors."""
        with self._connect() as conn:
            rows = conn.execute("SELECT seq, row_hash FROM anchor_queue ORDER BY seq ASC").fetchall()
        return {int(r["seq"]): str(r["row_hash"]) for r in rows}

    def pending_anchors(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return unsent anchor entries ready to POST to ``/api/anchors``."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT seq, row_hash, attempts FROM anchor_queue WHERE sent = 0 ORDER BY seq ASC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {"seq": int(r["seq"]), "row_hash": str(r["row_hash"]), "attempts": int(r["attempts"])}
            for r in rows
        ]

    def mark_anchor_sent(self, seq: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE anchor_queue SET sent = 1, attempts = attempts + 1 WHERE seq = ?",
                (int(seq),),
            )

    def record_anchor_attempt(self, seq: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE anchor_queue SET attempts = attempts + 1 WHERE seq = ?",
                (int(seq),),
            )

    def cleanup_old_clips(self, *, max_clips: int = 50, max_age_days: float = 7.0) -> list[Path]:
        """Delete encrypted clips exceeding ``max_clips`` or older than ``max_age_days``.

        Marks ``clip_pruned = 1`` on corresponding ``events_log`` rows so
        ``verify_chain.py`` preserves chain verification while skipping pruned files.
        """
        clips = sorted(
            (p for p in self.clips_dir.iterdir() if p.is_file() and p.suffix == ".enc"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        cutoff = time.time() - (float(max_age_days) * 86400.0)
        removed: list[Path] = []
        for idx, clip_path in enumerate(clips):
            if idx >= max_clips or clip_path.stat().st_mtime < cutoff:
                clip_path.unlink(missing_ok=True)
                removed.append(clip_path)

        if removed:
            with self._connect() as conn:
                conn.executemany(
                    "UPDATE events_log SET clip_pruned = 1 WHERE clip_path = ?",
                    [(str(p),) for p in removed],
                )
        return removed
