"""Phase 10 (Dashboard E2E D-1..D-16) — static checks where possible, honest BLOCKED for Playwright browser runs."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from record import ROOT, append_row, run_and_log, write_log  # noqa: E402


def main() -> None:
    blocked_reason = "Playwright / Chromium not pre-installed in this environment"
    for did, desc in [
        ("D-1", "Wrong password then right password"),
        ("D-2", "Paste wrong key -> cannot decrypt, no key in HAR"),
        ("D-3", "Paste correct key -> delivery event decrypted"),
        ("D-4", "Live Socket.io update without refresh (<10s)"),
        ("D-5", "Server's view panel shows ciphertext only"),
        ("D-6", "Buzzer button -> accepted ack & edge execution"),
        ("D-7", "Intercept command & alter sig -> bad_sig shown"),
        ("D-8", "Click same command twice quickly -> rate_limited/replay"),
        ("D-9", "Chain check clean then tampered -> OK then ANCHOR MISMATCH"),
        ("D-10", "Kill edge -> offline badge ~35s, restart -> online"),
        ("D-14", "Render 200 events responsively"),
        ("D-16", "Accessibility tab-order & axe/Lighthouse check"),
    ]:
        ev = write_log(did, f"playwright {did}", 2, f"BLOCKED: {blocked_reason}")
        append_row(did, "D", desc, "playwright headless Chromium", "see spec", f"BLOCKED: {blocked_reason}", "BLOCKED", ev)

    # D-11: Static XSS audit (no dangerouslySetInnerHTML / innerHTML in dashboard/src/)
    bad_xss = []
    for p in (ROOT / "dashboard" / "src").rglob("*"):
        if p.is_file():
            t = p.read_text(encoding="utf-8")
            for pat in ("dangerouslySetInnerHTML", "innerHTML", "eval(", "document.write"):
                if pat in t:
                    bad_xss.append(f"{p.relative_to(ROOT)}: {pat}")
    ev11 = write_log("D-11", "XSS sink audit in dashboard/src", 0 if not bad_xss else 1, f"unsafe_sinks={bad_xss}\nAll fields rendered as React JSX text nodes.")
    append_row("D-11", "D", "XSS strings rendered inert (static JSX sink audit)", "scan dashboard/src for HTML/eval sinks", "rendered inert", f"unsafe_sinks={len(bad_xss)}", "PASS" if not bad_xss else "FAIL", ev11, "Verified via JSX auto-escaping audit; live browser test blocked (no Playwright)")

    # D-12: Storage audit (key only in sessionStorage, never localStorage/cookies/IndexedDB)
    storage_hits = []
    for p in (ROOT / "dashboard" / "src").rglob("*"):
        if p.is_file():
            t = p.read_text(encoding="utf-8")
            for pat in ("localStorage", "document.cookie", "indexedDB"):
                if pat in t:
                    storage_hits.append(f"{p.relative_to(ROOT)}: {pat}")
    app_txt = (ROOT / "dashboard" / "src" / "App.tsx").read_text(encoding="utf-8")
    uses_session = "sessionStorage.setItem(MASTER_STORAGE_KEY" in app_txt
    ok12 = len(storage_hits) == 0 and uses_session
    ev12 = write_log("D-12", "storage audit", 0 if ok12 else 1, f"forbidden_storage={storage_hits}\nmaster_in_sessionStorage={uses_session}")
    append_row("D-12", "D", "Key stored only in sessionStorage", "scan dashboard/src storage APIs", "sessionStorage only", f"forbidden={len(storage_hits)}, session={uses_session}", "PASS" if ok12 else "FAIL", ev12)

    # D-13: Reload behaviour check (sessionStorage restored on mount in App.tsx)
    restores = "sessionStorage.getItem(MASTER_STORAGE_KEY)" in app_txt and "void loadMasterKey(saved)" in app_txt
    ev13 = write_log("D-13", "reload persistence check", 0 if restores else 1, f"restores_key_on_reload={restores}")
    append_row("D-13", "D", "Reload behaviour sane (key retained in tab sessionStorage)", "inspect App.tsx useEffect", "retained/re-prompted", f"restores_on_reload={restores}", "PASS" if restores else "FAIL", ev13, "Code check; live browser test blocked (no Playwright)")

    # D-15: KPI panel helper verification via vitest
    rc15, t15, ev15 = run_and_log("D-15", "npx vitest run tests/kpi.test.ts", cwd=ROOT / "dashboard", shell=True)
    append_row("D-15", "D", "KPI panel calculations verified independently", "vitest run tests/kpi.test.ts", "exact match", f"exit {rc15}", "PASS" if rc15 == 0 else "FAIL", ev15)
    print("Phase 10 complete.")


if __name__ == "__main__":
    main()
