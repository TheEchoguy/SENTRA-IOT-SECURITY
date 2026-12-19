"""Demo tool to apply controlled tamper modes against a SENTRA vault SQLite DB."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

EDGE_ROOT = Path(__file__).resolve().parent.parent
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))

from sentra.vault import GENESIS_PREV, compute_row_hash  # noqa: E402


def tamper_edit_row(db_path: str | Path, seq: int = 1, category: str = "tampered") -> None:
    """Modify a row's category without updating hashes."""
    with sqlite3.connect(str(db_path)) as conn:
        cur = conn.execute(
            "UPDATE events_log SET category = ? WHERE seq = ?",
            (category, int(seq)),
        )
        if cur.rowcount == 0:
            raise ValueError(f"No row found at seq {seq}")
        conn.commit()


def tamper_delete_last_rows(db_path: str | Path, count: int = 1) -> None:
    """Delete the latest ``count`` rows from ``events_log``."""
    with sqlite3.connect(str(db_path)) as conn:
        rows = conn.execute(
            "SELECT seq FROM events_log ORDER BY seq DESC LIMIT ?",
            (int(count),),
        ).fetchall()
        if not rows:
            raise ValueError("No rows to delete")
        seqs = [int(r[0]) for r in rows]
        conn.executemany("DELETE FROM events_log WHERE seq = ?", [(s,) for s in seqs])
        conn.commit()


def tamper_edit_clip(db_path: str | Path, seq: int = 1) -> None:
    """Flip bytes inside the stored encrypted clip file for row ``seq``."""
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            "SELECT clip_path FROM events_log WHERE seq = ?",
            (int(seq),),
        ).fetchone()
    if row is None:
        raise ValueError(f"No row found at seq {seq}")

    clip_path = Path(str(row[0]))
    data = bytearray(clip_path.read_bytes())
    if not data:
        raise ValueError(f"Clip file is empty: {clip_path}")
    flip_idx = min(len(data) - 1, 16)
    data[flip_idx] ^= 0xFF
    clip_path.write_bytes(bytes(data))


def tamper_recompute_chain(db_path: str | Path, seq: int = 1, category: str = "recomputed") -> None:
    """Edit a row AND recompute every subsequent ``prev_hash`` and ``row_hash``."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(
            "UPDATE events_log SET category = ? WHERE seq = ?",
            (category, int(seq)),
        )
        if cur.rowcount == 0:
            raise ValueError(f"No row found at seq {seq}")

        rows = conn.execute(
            """
            SELECT seq, event_id, device_id, created_at, category, clip_sha256, clip_bytes
            FROM events_log
            ORDER BY seq ASC
            """
        ).fetchall()

        prev_hash = GENESIS_PREV
        for row in rows:
            record = {
                "seq": int(row["seq"]),
                "event_id": str(row["event_id"]),
                "device_id": str(row["device_id"]),
                "created_at": str(row["created_at"]),
                "category": str(row["category"]),
                "clip_sha256": str(row["clip_sha256"]),
                "clip_bytes": int(row["clip_bytes"]),
            }
            new_hash = compute_row_hash(prev_hash, record)
            conn.execute(
                "UPDATE events_log SET prev_hash = ?, row_hash = ? WHERE seq = ?",
                (prev_hash, new_hash, int(row["seq"])),
            )
            prev_hash = new_hash
        conn.commit()
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply a tamper mode to a SENTRA vault DB.")
    parser.add_argument(
        "mode",
        choices=["edit-row", "delete-last-rows", "edit-clip", "recompute-chain"],
    )
    parser.add_argument("--db", type=Path, required=True, help="Path to vault SQLite DB.")
    parser.add_argument("--seq", type=int, default=1, help="Target sequence number.")
    parser.add_argument("--count", type=int, default=1, help="Rows to delete for delete-last-rows.")
    parser.add_argument("--category", default="tampered", help="Replacement category.")
    args = parser.parse_args()

    if args.mode == "edit-row":
        tamper_edit_row(args.db, seq=args.seq, category=args.category)
    elif args.mode == "delete-last-rows":
        tamper_delete_last_rows(args.db, count=args.count)
    elif args.mode == "edit-clip":
        tamper_edit_clip(args.db, seq=args.seq)
    elif args.mode == "recompute-chain":
        tamper_recompute_chain(args.db, seq=args.seq, category=args.category)

    print(f"Applied tamper mode '{args.mode}' to {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
