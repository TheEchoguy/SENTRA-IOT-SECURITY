"""Assemble review/REVIEW_SUMMARY.md (<=200 lines) and review/PASTE_TO_REVIEWER.md (<=60,000 chars)."""

from __future__ import annotations

import csv
import json
import os
import platform
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVIEW = ROOT / "review"
EVIDENCE = REVIEW / "evidence"
LOGS = REVIEW / "logs"
MATRIX = REVIEW / "results_matrix.csv"

MAX_PASTE_CHARS = 60_000


def _read_rows() -> list[dict[str, str]]:
    with MATRIX.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _head_tail(path: Path, n: int = 40) -> str:
    if not path.exists():
        return "(log file missing)"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) <= n * 2:
        return "\n".join(lines)
    return "\n".join(lines[:n] + [f"... ({len(lines) - n * 2} lines truncated) ..."] + lines[-n:])


def main() -> None:
    rows = _read_rows()
    start_file = EVIDENCE / "start_time.txt"
    if start_file.exists():
        raw_st = start_file.read_bytes()
        start_ts = raw_st.decode("utf-16" if raw_st.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8", errors="replace").strip()
    else:
        start_ts = "?"
    end_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # Counts per result type & per phase
    totals = Counter(r["result"] for r in rows)
    by_phase: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        by_phase[r["phase"]][r["result"]] += 1

    fail_rows = [r for r in rows if r["result"] == "FAIL"]
    blocked_rows = [r for r in rows if r["result"] == "BLOCKED"]
    skip_rows = [r for r in rows if r["result"] == "SKIP"]
    survivors = [r for r in rows if r["phase"] == "M" and r["result"] == "FAIL"]

    k_metrics = json.loads((EVIDENCE / "k_series_metrics.json").read_text(encoding="utf-8")) if (EVIDENCE / "k_series_metrics.json").exists() else {}
    claims_md = (EVIDENCE / "claims_audit.md").read_text(encoding="utf-8") if (EVIDENCE / "claims_audit.md").exists() else ""
    excerpts_md = (EVIDENCE / "key_code_excerpts.md").read_text(encoding="utf-8") if (EVIDENCE / "key_code_excerpts.md").exists() else ""

    # ── Build REVIEW_SUMMARY.md (<=200 lines) ──────────────────────────────────
    sum_lines = [
        "# SENTRA Independent QA & Security Review Summary",
        "",
        "## Environment & Run Window",
        f"- **OS:** `{platform.platform()}`",
        f"- **CPU:** `{platform.processor() or platform.machine()}` ({os.cpu_count()} logical cores)",
        f"- **Python / Node:** See `review/evidence/environment.txt` (latency numbers are **NOT** Raspberry Pi numbers)",
        f"- **Start / End:** `{start_ts}` → `{end_ts}`",
        f"- **Total tests recorded:** `{len(rows)}`",
        "",
        "## Totals",
        f"- **PASS:** {totals['PASS']} | **FAIL:** {totals['FAIL']} | **BLOCKED:** {totals['BLOCKED']} | **SKIP:** {totals['SKIP']}",
        "",
        "| Phase | PASS | FAIL | BLOCKED | SKIP |",
        "|-------|------|------|---------|------|",
    ]
    for phase in ["S0", "B", "U", "M", "C", "E", "X", "T", "R", "P", "D", "K", "J", "A", "Q"]:
        c = by_phase.get(phase, Counter())
        sum_lines.append(f"| {phase} | {c['PASS']} | {c['FAIL']} | {c['BLOCKED']} | {c['SKIP']} |")

    sum_lines.extend(["", "## Every FAIL Item", "", "| ID | Description | Actual | Evidence |", "|----|-------------|--------|----------|"])
    for r in fail_rows:
        act = r["actual"].replace("|", "\\|").replace("\n", " ")[:120]
        sum_lines.append(f"| {r['test_id']} | {r['description']} | {act} | `{r['evidence_path']}` |")

    sum_lines.extend(["", "## Every BLOCKED Item", "", "| ID | Reason | Evidence |", "|----|--------|----------|"])
    for r in blocked_rows:
        act = r["actual"].replace("|", "\\|").replace("\n", " ")[:120]
        sum_lines.append(f"| {r['test_id']} | {act} | `{r['evidence_path']}` |")

    sum_lines.extend(["", "## Mutation Survivors (Phase 3)", ""])
    if survivors:
        for s in survivors:
            sum_lines.append(f"- **{s['test_id']}**: {s['description']} (`{s['evidence_path']}`)")
    else:
        sum_lines.append("- None (0 survivors out of 13 mutations).")

    sum_lines.extend([
        "",
        "## Claims Audit Highlights (Phase 13)",
        "- See `review/evidence/claims_audit.md` for full table.",
        "- **CONTRADICTED:** Retention cleanup (`edge/sentra/vault.py:280`) unlinks `.enc` clips causing `verify_chain()` to fail with `BROKEN at seq 1` (R-11); `edge/sentra/fsm.py:249-260` writes `encrypt_ms=0.0` / `send_ms=0.0` inside the encrypted payload (K-2).",
        "",
        "## Top 10 Risks Observed (Ranked)",
        "1. `edge/sentra/vault.py:280` — `cleanup_old_clips()` deletes `.enc` files referenced by `events_log`, breaking `verify_chain()` (R-11).",
        "2. `backend/src/routes/auth.js:18` — `POST /api/auth/login` has no rate limiter against brute force (X-14).",
        "3. `edge/sentra/main.py:216` — Hardcodes `pre_s=1.0` instead of the documented `5 s` RAM pre-roll (A-4).",
        "4. `edge/Dockerfile:1-9` — Does not fetch/bundle ONNX models while `edge/models/*.onnx` is gitignored (J-2, J-5).",
        "5. `edge/tools/verify_chain.py:66-135` — Returns bare `OK` when `anchors=None` and crashes on unreachable `backend_url` (T-8).",
        "6. `edge/sentra/fsm.py:249-260` — Payload `timings_ms.encrypt`/`send` are `0.0` placeholders vs real stdout logs (K-2).",
        "7. `edge/sentra/transport.py:278` — Logs raw `nonce` verbatim (1 MB nonce causes 1 MB log line DoS) (X-9).",
        "8. `edge/sentra/fsm.py:130-260` — No `try/except` in `process_trigger()`; unhandled worker error stalls FSM outside `IDLE` (R-9).",
        "9. `edge/sentra/main.py:240-255` — Catches `KeyboardInterrupt` only; no `signal.SIGTERM` handler (R-10).",
        "10. `bench/audit_faces.py` & `samples/` — No real human photos in repo; unmasked synthetic cartoon scored `0` faces (P-6).",
        "",
        "## Surprising / Suspicious Items",
        "- `edge/sentra/main.py:184` `--demo-person` bypasses real YOLOv8n inference for synthetic demos.",
        "- `edge/sentra/main.py:42` missing `--config` silently returns `{}` and exits `0` (R-8).",
        "- `backend/src/server.js:65` disables Helmet CSP and defaults `CORS_ORIGIN` to `*` (X-20).",
        "- `edge/sentra/vault.py:135` does not set restrictive ACL/chmod on created vault files (B-9).",
        "",
        "## What Was NOT Tested & Why",
        "- Live Playwright browser E2E (`D-1..D-10`, `D-14`, `D-16`): Playwright/Chromium not pre-installed.",
        "- POSIX `SIGKILL` / `SIGSTOP` / `tmpfs` (`R-2..R-4`, `R-13`): Windows host.",
        "- `git log` / `git worktree` (`S0-1`, `J-1`): Workspace has no `.git` directory.",
        "- `make setup` / `make test` (`B-1`, `J-6`): `make` not installed on Windows.",
        "- Edge `pytest-cov`, dashboard `@vitest/coverage-v8`, `pip-audit`, `ruff`/`mypy`: not installed.",
        "- 10-min soak (`K-5`): skipped for turn wall-clock budget (120s bounded RSS checked in K-4).",
        "",
    ])

    summary_text = "\n".join(sum_lines[:200]) + "\n"
    (REVIEW / "REVIEW_SUMMARY.md").write_text(summary_text, encoding="utf-8")

    # ── Build PASTE_TO_REVIEWER.md (<=60,000 chars) ───────────────────────────
    matrix_lines = [
        "## Full Results Matrix",
        "",
        "| ID | Phase | Description | Expected | Actual | Result | Evidence |",
        "|----|-------|-------------|----------|--------|--------|----------|",
    ]
    for r in rows:
        desc = r["description"].replace("|", "\\|")
        exp = r["expected"].replace("|", "\\|")
        act = r["actual"].replace("|", "\\|").replace("\n", " ")[:90]
        matrix_lines.append(f"| {r['test_id']} | {r['phase']} | {desc} | {exp} | {act} | **{r['result']}** | `{r['evidence_path']}` |")
    matrix_md = "\n".join(matrix_lines) + "\n"

    k_md = "## K-Series Performance Numbers (Laptop, NOT Raspberry Pi)\n```json\n" + json.dumps(k_metrics, indent=2) + "\n```\n"

    def build_fail_logs(lines_per_end: int) -> str:
        parts = ["## FAIL / BLOCKED / SURVIVED Log Excerpts\n"]
        for r in fail_rows + blocked_rows:
            lp = ROOT / r["evidence_path"]
            if lines_per_end == 0:
                parts.append(f"- **{r['test_id']}** ({r['result']}): `{r['evidence_path']}` — {r['actual'][:100]}")
            else:
                parts.append(f"### {r['test_id']} ({r['result']}) — `{r['evidence_path']}`\n```\n{_head_tail(lp, lines_per_end)}\n```\n")
        return "\n".join(parts)

    # Assemble, keeping matrix + claims + K-series + excerpts intact and shrinking logs first if > 60,000 chars.
    fixed_core = "\n".join([summary_text, matrix_md, claims_md, k_md])
    # Include as much of excerpts_md as fits cleanly after fixed_core.
    excerpt_budget = MAX_PASTE_CHARS - len(fixed_core) - 4000
    trimmed_excerpts = excerpts_md if len(excerpts_md) <= max(0, excerpt_budget) else (excerpts_md[: max(0, excerpt_budget - 80)] + "\n\n...(truncated; full excerpts in review/evidence/key_code_excerpts.md)...\n")

    paste_text = ""
    for n_lines in (40, 15, 5, 0):
        cand = "\n".join([summary_text, matrix_md, build_fail_logs(n_lines), claims_md, k_md, trimmed_excerpts])
        if len(cand) <= MAX_PASTE_CHARS:
            paste_text = cand
            break
    if not paste_text:
        paste_text = "\n".join([summary_text, matrix_md, build_fail_logs(0), claims_md, k_md])[:MAX_PASTE_CHARS]

    (REVIEW / "PASTE_TO_REVIEWER.md").write_text(paste_text, encoding="utf-8")

    # Print final machine-readable counts for the minimal final user message.
    fail_ids = [r["test_id"] for r in fail_rows]
    print(f"SUMMARY_LINES={len(summary_text.splitlines())}")
    print(f"PASTE_CHARS={len(paste_text)}")
    print(f"TOTAL={len(rows)} PASS={totals['PASS']} FAIL={totals['FAIL']} BLOCKED={totals['BLOCKED']} SKIP={totals['SKIP']}")
    print(f"FAIL_IDS={fail_ids}")


if __name__ == "__main__":
    main()
