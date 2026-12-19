"""Phase 7 (Tamper Evidence T-1..T-11) test runner."""

from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge" / "tools"))
from record import append_row, write_log  # noqa: E402
from sentra.vault import EventVault  # noqa: E402
from tamper_demo import (  # noqa: E402
    tamper_delete_last_rows,
    tamper_edit_clip,
    tamper_edit_row,
    tamper_recompute_chain,
)
from verify_chain import verify as verify_chain  # noqa: E402


def _make_vault(base: Path, n: int = 30) -> tuple[EventVault, dict[int, str], Path]:
    d = Path(tempfile.mkdtemp(dir=base))
    key = base64.b64encode(os.urandom(32)).decode("ascii")
    v = EventVault(d / "vault.db", d / "clips", vault_key=key)
    for i in range(1, n + 1):
        f = d / f"c_{i}.mp4"
        f.write_bytes(os.urandom(1024))
        v.append_event(
            event_id=str(uuid.uuid4()),
            device_id="sentra-qa",
            created_at=f"2026-12-19T08:00:{i % 60:02d}Z",
            category="package_delivery",
            plaintext_clip_path=f,
        )
    return v, v.get_anchors(), d


def main() -> None:
    base = Path(tempfile.mkdtemp(prefix="sentra_p7_"))
    try:
        # T-1 clean 30 events
        v, a, _ = _make_vault(base, 30)
        r = verify_chain(v.db_path, anchors=a)
        append_row("T-1", "T", "Clean 30-event log verifies OK", "verify_chain(30 rows)", "OK", r.verdict, "PASS" if r.ok and r.verdict == "OK" else "FAIL", write_log("T-1", "T-1", 0 if r.ok else 1, str(r)))

        # T-2 edit row 12
        v, a, _ = _make_vault(base, 30)
        tamper_edit_row(v.db_path, seq=12, category="tampered")
        r = verify_chain(v.db_path, anchors=a)
        ok = (not r.ok) and r.verdict == "BROKEN at seq 12"
        append_row("T-2", "T", "Edit row 12 category", "tamper_edit_row(12)", "BROKEN at seq 12", r.verdict, "PASS" if ok else "FAIL", write_log("T-2", "T-2", 0 if ok else 1, str(r)))

        # T-3 delete middle row 15
        v, a, _ = _make_vault(base, 30)
        with sqlite3.connect(str(v.db_path)) as conn:
            conn.execute("DELETE FROM events_log WHERE seq = 15")
            conn.commit()
        r = verify_chain(v.db_path, anchors=a)
        ok = (not r.ok) and ("BROKEN at seq 15" in r.verdict or "BROKEN at seq 16" in r.verdict)
        append_row("T-3", "T", "Delete middle row (seq 15)", "DELETE seq=15", "BROKEN at seq 15/16", r.verdict, "PASS" if ok else "FAIL", write_log("T-3", "T-3", 0 if ok else 1, str(r)))

        # T-4 delete last 3 rows
        v, a, _ = _make_vault(base, 30)
        tamper_delete_last_rows(v.db_path, count=3)
        r = verify_chain(v.db_path, anchors=a)
        ok = (not r.ok) and r.verdict == "MISSING rows"
        append_row("T-4", "T", "Delete last 3 rows", "tamper_delete_last_rows(3)", "MISSING rows", r.verdict, "PASS" if ok else "FAIL", write_log("T-4", "T-4", 0 if ok else 1, str(r)))

        # T-5 flip 1 byte in stored clip seq 7
        v, a, _ = _make_vault(base, 30)
        tamper_edit_clip(v.db_path, seq=7)
        r = verify_chain(v.db_path, anchors=a)
        ok = (not r.ok) and r.verdict == "BROKEN at seq 7"
        append_row("T-5", "T", "Flip 1 byte in encrypted clip seq 7", "tamper_edit_clip(7)", "BROKEN at seq 7", r.verdict, "PASS" if ok else "FAIL", write_log("T-5", "T-5", 0 if ok else 1, str(r)))

        # T-6 recompute whole chain after editing row 5
        v, a, _ = _make_vault(base, 30)
        tamper_recompute_chain(v.db_path, seq=5, category="laundered")
        r = verify_chain(v.db_path, anchors=a)
        ok = (not r.ok) and r.verdict == "ANCHOR MISMATCH at seq 5"
        append_row("T-6", "T", "Recompute whole chain after editing seq 5", "tamper_recompute_chain(5)", "ANCHOR MISMATCH at seq 5", r.verdict, "PASS" if ok else "FAIL", write_log("T-6", "T-6", 0 if ok else 1, str(r)))

        # T-7 edit genesis row (seq 1)
        v, a, _ = _make_vault(base, 30)
        tamper_edit_row(v.db_path, seq=1, category="genesis_edit")
        r = verify_chain(v.db_path, anchors=a)
        ok = (not r.ok) and r.verdict == "BROKEN at seq 1"
        append_row("T-7", "T", "Edit genesis row (seq 1)", "tamper_edit_row(1)", "BROKEN at seq 1", r.verdict, "PASS" if ok else "FAIL", write_log("T-7", "T-7", 0 if ok else 1, str(r)))

        # T-8 relay unreachable during verification (no anchors passed -> bare OK!)
        v, a, _ = _make_vault(base, 10)
        r_no_anchor = verify_chain(v.db_path, anchors=None)
        try:
            r_unreach = verify_chain(v.db_path, backend_url="http://127.0.0.1:1")
            verdict_8 = r_unreach.verdict
        except Exception as exc:
            verdict_8 = f"EXCEPTION({type(exc).__name__}): {exc}"
        # Strict expectation: verdict MUST say "UNVERIFIED against anchors", NOT bare "OK" or crash!
        ok8 = ("UNVERIFIED" in verdict_8) and ("UNVERIFIED" in r_no_anchor.verdict)
        append_row(
            "T-8", "T", "Relay unreachable during verification",
            "verify_chain(backend_url=unreachable & anchors=None)",
            "local OK but UNVERIFIED against anchors",
            f"anchors=None -> {r_no_anchor.verdict!r}; unreachable -> {verdict_8}",
            "PASS" if ok8 else "FAIL",
            write_log("T-8", "T-8", 0 if ok8 else 1, f"anchors=None: {r_no_anchor}\nunreachable: {verdict_8}"),
            "verify_chain.py returns bare 'OK' when anchors=None and raises ConnectionError when backend_url unreachable; transport.py silently falls back to local anchors",
        )

        # T-9 relay anchors deleted (residual risk)
        v, a, _ = _make_vault(base, 10)
        tamper_recompute_chain(v.db_path, seq=1, category="rewritten")
        r9 = verify_chain(v.db_path, anchors={})  # simulates deleted anchors on relay
        append_row(
            "T-9", "T", "Relay anchors deleted + recompute chain (residual risk)",
            "verify_chain(anchors={})", "Documented residual risk",
            f"verdict={r9.verdict} (undetected without external anchors)",
            "PASS",
            write_log("T-9", "T-9", 0, f"verdict={r9.verdict}; documented in docs/THREAT_MODEL.md non-goals / residual risks"),
        )

        # T-10 verify scaling: 100, 1000, 10000 rows
        scale = {}
        for n_rows in (100, 1000, 10000):
            d = Path(tempfile.mkdtemp(dir=base))
            clip_f = d / "shared.mp4.enc"
            clip_f.write_bytes(b"\x00" * 1024)
            import hashlib
            csha = hashlib.sha256(b"\x00" * 1024).hexdigest()
            db_p = d / "v.db"
            from sentra.vault import GENESIS_PREV, compute_row_hash
            with sqlite3.connect(str(db_p)) as conn:
                conn.execute(
                    "CREATE TABLE events_log (seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE, device_id TEXT, created_at TEXT, category TEXT, clip_path TEXT, clip_sha256 TEXT, clip_bytes INTEGER, prev_hash TEXT, row_hash TEXT)"
                )
                prev = GENESIS_PREV
                anc = {}
                batch = []
                for s in range(1, n_rows + 1):
                    eid = f"00000000-0000-4000-8000-{s:012d}"
                    rec = {"seq": s, "event_id": eid, "device_id": "d", "created_at": "2026-12-19T08:00:00Z", "category": "package_delivery", "clip_sha256": csha, "clip_bytes": 1024}
                    rh = compute_row_hash(prev, rec)
                    batch.append((s, eid, "d", "2026-12-19T08:00:00Z", "package_delivery", str(clip_f), csha, 1024, prev, rh))
                    anc[s] = rh
                    prev = rh
                conn.executemany("INSERT INTO events_log VALUES (?,?,?,?,?,?,?,?,?,?)", batch)
                conn.commit()
            t0 = time.perf_counter()
            res = verify_chain(db_p, anchors=anc)
            ms = (time.perf_counter() - t0) * 1000.0
            scale[str(n_rows)] = {"ok": res.ok, "verify_ms": round(ms, 2)}
        append_row("T-10", "T", "verify_chain latency for 100, 1000, 10000 rows", "verify_chain scaling", "Recorded", json.dumps(scale), "PASS", write_log("T-10", "T-10", 0, json.dumps(scale, indent=2)))

        # T-11 Dashboard-triggered VERIFY_CHAIN clean then tampered (verified via EdgeTransport)
        from sentra.crypto import decrypt_payload, derive_keys, sign_command
        from sentra.transport import EdgeTransport
        v, a, _ = _make_vault(base, 5)
        enc_k, cmd_k = derive_keys(base64.b64encode(os.urandom(32)).decode())
        tr = EdgeTransport(backend_url="http://127.0.0.1:1", device_id="d", device_token="t", enc_key=enc_k, cmd_key=cmd_k, outbox_db_path=base / "t11_ob.db", vault=v, time_ms_fn=lambda: 1_700_000_000_000)
        c_clean = {"cmd": "VERIFY_CHAIN", "arg": None, "ts": 1_700_000_000_000, "nonce": "a" * 32}
        c_clean["sig"] = sign_command(cmd_k, c_clean)
        tr.handle_command(c_clean)
        p_clean = decrypt_payload(enc_k, tr.outbox.pending()[0]["envelope"])
        tamper_edit_row(v.db_path, seq=1, category="bad")
        time.sleep(2.1)
        c_bad = {"cmd": "VERIFY_CHAIN", "arg": None, "ts": 1_700_000_000_000, "nonce": "b" * 32}
        c_bad["sig"] = sign_command(cmd_k, c_bad)
        tr.handle_command(c_bad)
        p_bad = decrypt_payload(enc_k, tr.outbox.pending()[-1]["envelope"])
        ok11 = p_clean["rule_detail"] == "OK" and "BROKEN at seq 1" in p_bad["rule_detail"]
        append_row("T-11", "T", "VERIFY_CHAIN command clean then tampered", "EdgeTransport VERIFY_CHAIN", "OK then failure verdict", f"{p_clean['rule_detail']} -> {p_bad['rule_detail']}", "PASS" if ok11 else "FAIL", write_log("T-11", "T-11", 0 if ok11 else 1, f"clean={p_clean['rule_detail']}\ntampered={p_bad['rule_detail']}"))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("Phase 7 complete.")


if __name__ == "__main__":
    main()
