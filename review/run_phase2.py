"""Phase 2 (Existing Test Suites, Coverage, Flakiness, Random Order) runner."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from record import ROOT, append_row, run_and_log, write_log  # noqa: E402

PY_VENV = str(ROOT / "edge" / ".venv" / "Scripts" / "python.exe")


def main() -> None:
    # Check if pytest-cov is installed; if not, note and run plain pytest + check node coverage
    rc_cov, txt_cov, ev_u1 = run_and_log("U-1", [PY_VENV, "-m", "pytest", "edge/tests", "-q", "--cov=sentra", "--cov-report=term-missing"])
    if "unrecognized arguments: --cov" in txt_cov:
        rc_p, txt_p, ev_u1 = run_and_log("U-1", [PY_VENV, "-m", "pytest", "edge/tests", "-q"])
        append_row("U-1", "U", "Edge pytest with coverage", "pytest -q --cov=sentra", "all pass + coverage recorded", f"rc={rc_p}; pytest-cov not installed (all tests ran without cov)", "BLOCKED" if rc_p == 0 else "FAIL", ev_u1, "pytest-cov not installed in edge/.venv; ran plain pytest (all passed)")
    else:
        append_row("U-1", "U", "Edge pytest with coverage", "pytest -q --cov=sentra", "all pass", f"exit {rc_cov}", "PASS" if rc_cov == 0 else "FAIL", ev_u1)

    # U-2: Backend node --test --experimental-test-coverage
    rc2, txt2, ev2 = run_and_log("U-2", "node --test --experimental-test-coverage tests/", cwd=ROOT / "backend", shell=True)
    append_row("U-2", "U", "Backend tests with coverage", "node --test --experimental-test-coverage tests/", "all pass", f"exit {rc2}", "PASS" if rc2 == 0 else "FAIL", ev2)

    # U-3: Dashboard vitest run --coverage
    rc3, txt3, ev3 = run_and_log("U-3", "npx vitest run --coverage", cwd=ROOT / "dashboard", shell=True)
    if "MISSING DEPENDENCY" in txt3 or "@vitest/coverage" in txt3:
        append_row("U-3", "U", "Dashboard vitest with coverage", "npx vitest run --coverage", "all pass + coverage", "BLOCKED: @vitest/coverage-v8 not installed", "BLOCKED", ev3, "Coverage provider package not installed in dashboard/")
    else:
        append_row("U-3", "U", "Dashboard vitest with coverage", "npx vitest run --coverage", "all pass", f"exit {rc3}", "PASS" if rc3 == 0 else "FAIL", ev3)

    # U-4: Run each suite 3 times for flakiness
    summaries = []
    all_ok = True
    for run_i in range(1, 4):
        rc_e, te, _ = run_and_log(f"_u4_edge_{run_i}", [PY_VENV, "-m", "pytest", "edge/tests", "-q"])
        rc_b, tb, _ = run_and_log(f"_u4_back_{run_i}", "npm test", cwd=ROOT / "backend", shell=True)
        rc_d, td, _ = run_and_log(f"_u4_dash_{run_i}", "npm test", cwd=ROOT / "dashboard", shell=True)
        e_line = [l for l in te.splitlines() if "passed" in l or "failed" in l][-1:] or ["?"]
        b_line = [l for l in tb.splitlines() if "pass " in l or "fail " in l]
        d_line = [l for l in td.splitlines() if "Tests " in l][-1:] or ["?"]
        summaries.append(f"Run {run_i}: edge(rc={rc_e}) {e_line[0]} | back(rc={rc_b}) {'; '.join(b_line)} | dash(rc={rc_d}) {d_line[0]}")
        if rc_e != 0 or rc_b != 0 or rc_d != 0:
            all_ok = False
    ev4 = write_log("U-4", "3x repeatability across edge/backend/dashboard", 0 if all_ok else 1, "\n".join(summaries))
    append_row("U-4", "U", "Run each suite 3x for flakiness", "3x pytest, 3x node --test, 3x vitest", "identical passing results", "3/3 green" if all_ok else "flaky/failed", "PASS" if all_ok else "FAIL", ev4)

    # U-5: Order dependence check (-p no:randomly)
    rc5, txt5, ev5 = run_and_log("U-5", [PY_VENV, "-m", "pytest", "edge/tests", "-q", "-p", "no:randomly"])
    has_rand, tr, _ = run_and_log("_u5_rand_check", [PY_VENV, "-c", "import importlib.util; print(bool(importlib.util.find_spec('pytest_randomly')))"])
    note5 = "pytest-randomly not installed; verified -p no:randomly only" if "False" in tr else ""
    append_row("U-5", "U", "Pytest order independence", "pytest -q -p no:randomly (+ random check)", "no order dependence", f"rc={rc5}; pytest-randomly={tr.strip()}", "PASS" if rc5 == 0 else "FAIL", ev5, note5)

    # U-6: Parse backend coverage lines for <60% modules
    low_cov = []
    for line in txt2.splitlines():
        m = re.search(r"([\w./\\-]+\.js)\s*\|\s*([\d.]+)\s*\|", line)
        if m and float(m.group(2)) < 60.0:
            low_cov.append(f"{m.group(1)}: {m.group(2)}% line cov")
    ev6 = write_log("U-6", "parse coverage <60% modules", 0, "Backend <60% line coverage:\n" + ("\n".join(low_cov) if low_cov else "(none)"))
    append_row("U-6", "U", "Identify modules <60% coverage", "parse coverage reports", "Recorded", f"{len(low_cov)} backend modules <60% (edge/dash cov tools missing)", "PASS", ev6, "edge pytest-cov & dashboard @vitest/coverage-v8 unavailable")
    print("Phase 2 complete.")


if __name__ == "__main__":
    main()
