"""Unit tests for EventVault encryption, hash chain, anchors, verify_chain, and tamper_demo."""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

from sentra.vault import EventVault, decrypt_clip_file

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from tamper_demo import (  # noqa: E402
    tamper_delete_last_rows,
    tamper_edit_clip,
    tamper_edit_row,
    tamper_recompute_chain,
)
from verify_chain import verify  # noqa: E402


def _make_vault(tmp_path: Path, count: int = 3) -> tuple[EventVault, dict[int, str], bytes]:
    vault_key = os.urandom(32)
    vault_key_b64 = base64.b64encode(vault_key).decode("ascii")
    vault = EventVault(tmp_path / "vault.db", tmp_path / "clips", vault_key=vault_key_b64)

    for i in range(1, count + 1):
        raw_mp4 = tmp_path / f"raw_{i}.mp4"
        payload = f"FAKE_MP4_HEADER_CLIP_{i}".encode("utf-8") * 50
        raw_mp4.write_bytes(payload)

        entry = vault.append_event(
            event_id=f"00000000-0000-4000-8000-00000000000{i}",
            device_id="sentra-edge-01",
            created_at=f"2026-12-19T08:00:0{i}Z",
            category="package_delivery",
            plaintext_clip_path=raw_mp4,
        )
        # Plaintext temp file must be deleted and stored clip must be encrypted.
        assert not raw_mp4.exists()
        assert entry.clip_path.exists()
        stored_bytes = entry.clip_path.read_bytes()
        assert payload not in stored_bytes
        assert decrypt_clip_file(entry.clip_path, vault_key_b64) == payload

    anchors = vault.get_anchors()
    assert len(anchors) == count
    return vault, anchors, vault_key


def test_clean_vault_verifies_ok(tmp_path: Path) -> None:
    vault, anchors, _ = _make_vault(tmp_path)
    res = verify(vault.db_path, anchors=anchors)
    assert res.ok is True
    assert res.verdict == "OK"
    assert res.checked_rows == 3


def test_tamper_edit_row(tmp_path: Path) -> None:
    vault, anchors, _ = _make_vault(tmp_path)
    tamper_edit_row(vault.db_path, seq=2, category="forged_event")
    res = verify(vault.db_path, anchors=anchors)
    assert res.ok is False
    assert res.verdict == "BROKEN at seq 2"


def test_tamper_delete_last_rows(tmp_path: Path) -> None:
    vault, anchors, _ = _make_vault(tmp_path)
    tamper_delete_last_rows(vault.db_path, count=1)
    res = verify(vault.db_path, anchors=anchors)
    assert res.ok is False
    assert res.verdict == "MISSING rows"


def test_tamper_edit_clip(tmp_path: Path) -> None:
    vault, anchors, _ = _make_vault(tmp_path)
    tamper_edit_clip(vault.db_path, seq=1)
    res = verify(vault.db_path, anchors=anchors)
    assert res.ok is False
    assert res.verdict == "BROKEN at seq 1"


def test_tamper_recompute_chain_caught_by_anchor(tmp_path: Path) -> None:
    vault, anchors, _ = _make_vault(tmp_path)
    tamper_recompute_chain(vault.db_path, seq=1, category="laundered_event")

    # Without external anchors, local chain is intact but MUST report UNVERIFIED.
    no_anchor = verify(vault.db_path, anchors=None)
    assert no_anchor.ok is False
    assert no_anchor.verdict == "LOCAL_OK_UNVERIFIED"

    # With external anchors, the forgery is immediately caught.
    with_anchor = verify(vault.db_path, anchors=anchors)
    assert with_anchor.ok is False
    assert with_anchor.verdict == "ANCHOR MISMATCH at seq 1"


def test_offline_verify_honesty(tmp_path: Path) -> None:
    vault, _, _ = _make_vault(tmp_path)
    res = verify(vault.db_path, backend_url="http://127.0.0.1:1")
    assert res.ok is False
    assert res.verdict == "LOCAL_OK_UNVERIFIED (relay unreachable)"


def test_retention_cleanup_keeps_chain_valid(tmp_path: Path) -> None:
    import uuid as _uuid

    vault_key_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    vault = EventVault(tmp_path / "vault60.db", tmp_path / "clips60", vault_key=vault_key_b64)
    for i in range(1, 61):
        raw_mp4 = tmp_path / f"raw60_{i}.mp4"
        raw_mp4.write_bytes(b"CLIP60" * 20)
        vault.append_event(
            event_id=str(_uuid.uuid4()),
            device_id="sentra-edge-01",
            created_at=f"2026-12-19T08:{i % 60:02d}:00Z",
            category="package_delivery",
            plaintext_clip_path=raw_mp4,
        )

    removed = vault.cleanup_old_clips(max_clips=50, max_age_days=7.0)
    assert len(removed) == 10
    res = verify(vault.db_path, anchors=vault.get_anchors())
    assert res.ok is True
    assert res.verdict == "OK"
    assert res.checked_rows == 60


def test_modified_prev_hash_breaks_chain(tmp_path: Path) -> None:
    import sqlite3 as _sqlite3

    vault, anchors, _ = _make_vault(tmp_path)
    with _sqlite3.connect(str(vault.db_path)) as conn:
        conn.execute("UPDATE events_log SET prev_hash = ? WHERE seq = 2", ("f" * 64,))
        conn.commit()
    res = verify(vault.db_path, anchors=anchors)
    assert res.ok is False
    assert res.verdict == "BROKEN at seq 2"

    # Also verify row_hash genuinely binds prev_hash (kills M-7 mutation!).
    from sentra.vault import compute_row_hash

    rec = {
        "seq": 1,
        "event_id": "e",
        "device_id": "d",
        "created_at": "t",
        "category": "package_delivery",
        "clip_sha256": "0" * 64,
        "clip_bytes": 1,
    }
    assert compute_row_hash("0" * 64, rec) != compute_row_hash("1" * 64, rec)
