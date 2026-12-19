"""Phase 13 (Claims Audit A-1..A-4) and Phase 14 (Key Code Excerpts Q-1..Q-10) generator."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from record import EVIDENCE, ROOT, append_row, write_log  # noqa: E402


def _excerpt(rel_path: str, start_line: int, end_line: int, title: str) -> str:
    p = ROOT / rel_path
    lines = p.read_text(encoding="utf-8").splitlines()
    s = max(1, start_line)
    e = min(len(lines), end_line)
    body = "\n".join(f"{i:4d}: {lines[i - 1]}" for i in range(s, e + 1))
    lang = {".py": "python", ".js": "javascript", ".ts": "typescript", ".tsx": "tsx"}.get(p.suffix, "")
    return f"### {title}\n**File:** `{rel_path}:{s}-{e}`\n```{lang}\n{body}\n```\n"


def _find_line(rel_path: str, pattern: str, default: int = 1) -> int:
    for i, line in enumerate((ROOT / rel_path).read_text(encoding="utf-8").splitlines(), 1):
        if re.search(pattern, line):
            return i
    return default


def phase13() -> None:
    claims = [
        ("Raw video never leaves the Pi", "edge/sentra/vault.py:89-121, edge/sentra/fsm.py:167-215", "P-1, P-2, P-3, P-11", "SUPPORTED"),
        ("Relay never sees plaintext categories, images or keys", "backend/src/server.js:27-37, backend/src/routes/events.js:12-43", "P-1, P-2, P-10, X-21", "SUPPORTED"),
        ("Fresh random 96-bit IV per message", "edge/sentra/crypto.py:72, edge/sentra/vault.py:100", "C-8 (10,000 unique IVs, 0 collisions)", "SUPPORTED"),
        ("Commands signed in browser & verified on edge (30s + replay)", "dashboard/src/lib/crypto.ts:127-130, edge/sentra/transport.py:349-388", "C-3, C-4, X-1..X-9", "SUPPORTED"),
        ("Hash chain covers stored clip & anchored to relay", "edge/sentra/vault.py:181-241, edge/tools/verify_chain.py:52-135", "T-1..T-7, T-11", "PARTIAL — offline fallback in transport.py:315-319 & verify_chain bare 'OK' without anchors (T-8); retention cleanup breaks verify_chain (R-11)"),
        ("Pre-trigger buffer provides ~5s before trigger", "edge/sentra/buffer.py:42-56, edge/sentra/main.py:216", "E-15 (5s+15s OK in class), NOTE: main.py defaults pre_s=1.0", "PARTIAL — RingBufferRecorder supports pre_s=5.0, but main.py hardcodes pre_s=1.0!"),
        ("AI inference does not run while idle", "edge/sentra/buffer.py:104-116, edge/sentra/fsm.py:113-163", "E-16 (0 calls in 60s), K-4", "SUPPORTED"),
        ("Low-confidence snapshots are withheld", "edge/sentra/privacy.py:218-256", "P-7 (0.30/0.45 withheld)", "PARTIAL — PersonDetector conf_threshold=0.35 filters 0.25-0.34 before privacy.py runs"),
        ("Heartbeat offline detection within ~30s", "backend/src/monitor.js:5-31", "R-5 (real 30s timeout)", "SUPPORTED"),
        ("Store-and-forward with no duplicates", "edge/sentra/transport.py:47-120, backend/src/routes/events.js:21-42", "R-1, R-12, X-17", "SUPPORTED"),
        ("Face masking leaves 0 residual faces", "edge/sentra/privacy.py:149-206, bench/audit_faces.py:49-125", "P-5, P-6 (0/20 synthetic; unmasked cartoon also 0)", "PARTIAL — person_box blurs heavily (Laplacian drop verified), but UltraFace audit ran only on synthetic cartoons, no real human faces"),
        ("All README/deck numbers trace to docs/kpi_results.json", "deck/build_deck.py:149-158, README.md:59-83", "P14/P15 check", "SUPPORTED"),
        ("Buzzer/LED commands return live ack & work end-to-end", "edge/sentra/transport.py:280-305, backend/src/sockets.js:35-44", "X-1, X-6, demo_all.py Step 07", "SUPPORTED"),
        ("Retention cleanup preserves chain integrity", "edge/sentra/vault.py:280-292", "R-11", "CONTRADICTED — deleting old .enc clips causes verify_chain() to report BROKEN at seq 1"),
        ("Encrypted payload carries accurate timings_ms", "edge/sentra/fsm.py:249-260", "K-2", "CONTRADICTED — encrypt_ms & send_ms are hardcoded 0.0 inside encrypted payload (real timings in stdout logs only)"),
    ]

    md_lines = [
        "# Phase 13 Claims Audit",
        "",
        "| Claim | Code Reference | Test Evidence | Verdict |",
        "|-------|----------------|---------------|---------|",
    ]
    counts = {"SUPPORTED": 0, "PARTIAL": 0, "UNSUPPORTED": 0, "CONTRADICTED": 0}
    for claim, ref, ev_id, verdict in claims:
        key = verdict.split()[0]
        counts[key] = counts.get(key, 0) + 1
        md_lines.append(f"| {claim} | `{ref}` | {ev_id} | **{verdict}** |")

    # A-3: Undocumented behaviors / shortcuts / sleeps / demo bypasses
    a3_hits = []
    for p in list((ROOT / "edge" / "sentra").rglob("*.py")) + list((ROOT / "backend" / "src").rglob("*.js")):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"sleep\(|demo_person|pre_s=1\.0|0\.0,|placeholder|TODO", line):
                if "import" not in line:
                    a3_hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:100]}")

    (EVIDENCE / "claims_audit.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    append_row("A-1", "A", "Audit all STATUS/README/deck claims vs code", "manual + automated check", "all verified", json.dumps(counts), "PASS", "review/evidence/claims_audit.md")
    append_row("A-2", "A", "Verify 12 core security/privacy claims", "12 specific checks", "all evidenced", f"SUPPORTED={counts['SUPPORTED']}, PARTIAL={counts['PARTIAL']}, CONTRADICTED={counts['CONTRADICTED']}", "FAIL" if counts["CONTRADICTED"] > 0 else "PASS", write_log("A-2", "A-2", 1 if counts["CONTRADICTED"] > 0 else 0, "\n".join(md_lines)))
    append_row("A-3", "A", "Undocumented behaviours, sleeps & demo shortcuts", "grep sleep/demo_person/pre_s/0.0", "all catalogued", f"{len(a3_hits)} hits (incl. main.py pre_s=1.0, --demo-person detector bypass, fsm.py encrypt/send=0.0)", "PASS", write_log("A-3", "A-3", 0, "\n".join(a3_hits)))
    divergences = [
        "1. main.py:216 sets RingBufferRecorder pre_s=1.0, while docs/README/deck claim 5s RAM pre-roll (default in buffer.py is 5.0).",
        "2. edge/sentra/fsm.py:249-260 encrypts encrypt_ms=0.0 and send_ms=0.0 into payload.timings_ms (exact values logged to stdout only).",
        "3. edge/sentra/vault.py:280 cleanup_old_clips() unlinks .enc files without updating events_log, breaking verify_chain() after retention runs.",
        "4. edge/sentra/transport.py:315-319 falls back to local vault.get_anchors() when relay is unreachable during VERIFY_CHAIN.",
        "5. backend/src/routes/auth.js POST /api/auth/login has no rate limiter (unlike POST /api/commands).",
        "6. edge/Dockerfile does not download/bundle ONNX models, while edge/models/*.onnx is gitignored.",
    ]
    append_row("A-4", "A", "Architecture docs vs actual code path divergences", "diff docs vs source", "divergences listed", f"{len(divergences)} divergences found", "FAIL", write_log("A-4", "A-4", 1, "\n".join(divergences)))


def phase14() -> None:
    sections = [
        "# Key Code Excerpts for Reviewer (Phase 14)\n",
        _excerpt("edge/sentra/crypto.py", 29, 121, "Q-1: Edge Key Derivation, encrypt_payload, decrypt_payload & AAD Builder"),
        _excerpt("edge/sentra/transport.py", 280, 392, "Q-2: Edge Command Verification, Allowlist, Replay Cache, Rate Limit & Buzzer Clamp"),
        _excerpt("edge/sentra/fusion.py", 119, 200, "Q-3: SensorFusion State Machine Core"),
        _excerpt("edge/sentra/vision/rules.py", 91, 180, "Q-4: Rule Engine (All 3 Rules & Priority)"),
        _excerpt("edge/sentra/privacy.py", 149, 256, "Q-5: Privacy Masking & Low-Confidence Withhold Logic"),
        _excerpt("edge/sentra/vault.py", 168, 293, "Q-6: Vault Append, Hash Chain & Retention Cleanup"),
        _excerpt("edge/tools/verify_chain.py", 52, 138, "Q-6b: verify_chain.verify()"),
        _excerpt("edge/sentra/transport.py", 183, 259, "Q-7: Outbox Sender, Anchor Shipper & Heartbeat"),
        _excerpt("backend/src/routes/events.js", 1, 56, "Q-8a: Backend POST/GET /api/events"),
        _excerpt("backend/src/routes/anchors.js", 1, 52, "Q-8b: Backend POST/GET /api/anchors"),
        _excerpt("backend/src/routes/commands.js", 1, 46, "Q-8c: Backend POST /api/commands"),
        _excerpt("backend/src/auth.js", 1, 79, "Q-8d: Backend Auth Middleware"),
        _excerpt("backend/src/monitor.js", 1, 38, "Q-8e: Backend Offline Monitor"),
        _excerpt("dashboard/src/lib/crypto.ts", 65, 135, "Q-9a: Dashboard importMaster, deriveKeys, decryptEnvelope, signCommand"),
        _excerpt("dashboard/src/components/EventTimeline.tsx", 45, 118, "Q-9b: Dashboard Decrypted Field Rendering (XSS check)"),
        _excerpt("edge/sentra/fsm.py", 118, 275, "Q-10: Edge FSM Pipeline Execution"),
    ]
    out_path = EVIDENCE / "key_code_excerpts.md"
    out_path.write_text("\n".join(sections), encoding="utf-8")
    for qid, desc in [
        ("Q-1", "encrypt_payload/decrypt_payload + AAD + HKDF"),
        ("Q-2", "command verification"),
        ("Q-3", "fusion state machine core"),
        ("Q-4", "rule engine"),
        ("Q-5", "privacy masking & withhold"),
        ("Q-6", "vault append, hash, verify, cleanup"),
        ("Q-7", "outbox sender & heartbeat"),
        ("Q-8", "backend routes, auth, monitor"),
        ("Q-9", "dashboard crypto & renderer"),
        ("Q-10", "edge FSM loop"),
    ]:
        append_row(qid, "Q", f"Excerpt: {desc}", "extract source lines", "in key_code_excerpts.md", "extracted", "PASS", "review/evidence/key_code_excerpts.md")
    print(f"Phase 13 & 14 complete ({out_path.stat().st_size:,} bytes).")


if __name__ == "__main__":
    phase13()
    phase14()
