"""CLI tool and reusable library to verify SENTRA vault hash-chain integrity."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EDGE_ROOT = Path(__file__).resolve().parent.parent
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))

from sentra.vault import GENESIS_PREV, compute_row_hash, sha256_file  # noqa: E402


@dataclass(frozen=True)
class VerifyResult:
    """Structured result returned by ``verify()``."""

    ok: bool
    verdict: str
    checked_rows: int
    tip_seq: int
    tip_hash: str

    def __str__(self) -> str:
        return self.verdict


def _normalize_anchors(
    anchors: Mapping[int | str, str] | Sequence[Mapping[str, Any]] | None,
) -> dict[int, str]:
    if anchors is None:
        return {}
    if isinstance(anchors, Mapping):
        return {int(k): str(v) for k, v in anchors.items()}
    return {int(item["seq"]): str(item["row_hash"]) for item in anchors}


def _fetch_backend_anchors(backend_url: str, device_token: str | None) -> dict[int, str]:
    import requests

    headers = {"Authorization": f"Bearer {device_token}"} if device_token else {}
    url = f"{backend_url.rstrip('/')}/api/anchors"
    resp = requests.get(url, headers=headers, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    items = data.get("anchors", data) if isinstance(data, dict) else data
    return _normalize_anchors(items)


def verify(
    db_path: str | Path,
    anchors: Mapping[int | str, str] | Sequence[Mapping[str, Any]] | None = None,
    backend_url: str | None = None,
    device_token: str | None = None,
) -> VerifyResult:
    """Verify the entire ``events_log`` hash chain, clip hashes, and external anchors.

    Returns a ``VerifyResult`` whose ``verdict`` is one of:
    - ``OK``
    - ``LOCAL_OK_UNVERIFIED`` (no anchors supplied)
    - ``LOCAL_OK_UNVERIFIED (relay unreachable)`` (backend_url failed)
    - ``BROKEN at seq N``
    - ``MISSING rows``
    - ``ANCHOR MISMATCH at seq N``
    """
    path = Path(db_path)
    if not path.exists():
        return VerifyResult(False, "MISSING rows", 0, 0, GENESIS_PREV)

    anchor_map = _normalize_anchors(anchors)
    relay_unreachable = False
    if anchors is None and backend_url:
        try:
            anchor_map = _fetch_backend_anchors(backend_url, device_token)
        except Exception:
            relay_unreachable = True
            anchor_map = {}

    anchors_provided = (anchors is not None) or (backend_url is not None and not relay_unreachable)

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(events_log)").fetchall()
        }
        pruned_col = "clip_pruned" if "clip_pruned" in cols else "0 AS clip_pruned"
        rows = conn.execute(
            f"""
            SELECT seq, event_id, device_id, created_at, category,
                   clip_path, clip_sha256, clip_bytes, prev_hash, row_hash, {pruned_col}
            FROM events_log
            ORDER BY seq ASC
            """
        ).fetchall()
    finally:
        conn.close()

    max_local_seq = int(rows[-1]["seq"]) if rows else 0
    if anchor_map and max(anchor_map.keys()) > max_local_seq:
        tip_hash = str(rows[-1]["row_hash"]) if rows else GENESIS_PREV
        return VerifyResult(False, "MISSING rows", len(rows), max_local_seq, tip_hash)

    expected_prev = GENESIS_PREV
    expected_seq = 1
    local_hashes: dict[int, str] = {}

    for row in rows:
        seq = int(row["seq"])
        if seq != expected_seq:
            return VerifyResult(False, f"BROKEN at seq {expected_seq}", len(local_hashes), max_local_seq, expected_prev)

        if str(row["prev_hash"]) != expected_prev:
            return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)

        clip_pruned = int(row["clip_pruned"] or 0) == 1
        if not clip_pruned:
            clip_path = Path(str(row["clip_path"]))
            if not clip_path.exists():
                return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)

            actual_sha256, actual_bytes = sha256_file(clip_path)
            if actual_sha256 != str(row["clip_sha256"]) or actual_bytes != int(row["clip_bytes"]):
                return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)

        record = {
            "seq": seq,
            "event_id": str(row["event_id"]),
            "device_id": str(row["device_id"]),
            "created_at": str(row["created_at"]),
            "category": str(row["category"]),
            "clip_sha256": str(row["clip_sha256"]),
            "clip_bytes": int(row["clip_bytes"]),
        }
        recomputed = compute_row_hash(expected_prev, record)
        if recomputed != str(row["row_hash"]):
            return VerifyResult(False, f"BROKEN at seq {seq}", len(local_hashes), max_local_seq, expected_prev)

        local_hashes[seq] = recomputed
        expected_prev = recomputed
        expected_seq += 1

    # Compare against external anchors (catches full chain recomputation).
    if relay_unreachable:
        return VerifyResult(
            False,
            "LOCAL_OK_UNVERIFIED (relay unreachable)",
            len(local_hashes),
            max_local_seq,
            expected_prev,
        )
    if not anchors_provided:
        return VerifyResult(
            False,
            "LOCAL_OK_UNVERIFIED",
            len(local_hashes),
            max_local_seq,
            expected_prev,
        )

    for a_seq in sorted(anchor_map.keys()):
        if a_seq not in local_hashes:
            return VerifyResult(False, "MISSING rows", len(local_hashes), max_local_seq, expected_prev)
        if local_hashes[a_seq] != anchor_map[a_seq]:
            return VerifyResult(
                False,
                f"ANCHOR MISMATCH at seq {a_seq}",
                len(local_hashes),
                max_local_seq,
                expected_prev,
            )

    return VerifyResult(True, "OK", len(local_hashes), max_local_seq, expected_prev)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify SENTRA vault hash-chain integrity.")
    parser.add_argument("db_path", type=Path, help="Path to the vault SQLite database.")
    parser.add_argument("--backend-url", default=None, help="Optional backend URL for /api/anchors.")
    parser.add_argument("--device-token", default=None, help="Optional bearer token for /api/anchors.")
    args = parser.parse_args()

    result = verify(args.db_path, backend_url=args.backend_url, device_token=args.device_token)
    print(result.verdict)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
