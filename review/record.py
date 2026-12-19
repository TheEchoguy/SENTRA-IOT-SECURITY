"""Helper utility for the independent QA review campaign (writes ONLY under review/)."""

from __future__ import annotations

import csv
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVIEW = ROOT / "review"
LOGS = REVIEW / "logs"
EVIDENCE = REVIEW / "evidence"
MATRIX = REVIEW / "results_matrix.csv"

HEADERS = [
    "test_id",
    "phase",
    "description",
    "command",
    "expected",
    "actual",
    "result",
    "evidence_path",
    "notes",
]


def ensure_dirs() -> None:
    for d in (LOGS, EVIDENCE, REVIEW / "e2e", REVIEW / "mutation"):
        d.mkdir(parents=True, exist_ok=True)
    if not MATRIX.exists() or MATRIX.stat().st_size == 0:
        with MATRIX.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(HEADERS)


def append_row(
    test_id: str,
    phase: str,
    description: str,
    command: str,
    expected: str,
    actual: str,
    result: str,
    evidence_path: str,
    notes: str = "",
) -> None:
    assert result in {"PASS", "FAIL", "BLOCKED", "SKIP"}, f"Invalid result: {result}"
    ensure_dirs()
    with MATRIX.open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(
            [test_id, phase, description, command, expected, actual, result, evidence_path, notes]
        )


def write_log(test_id: str, command: str, exit_code: int, output: str) -> str:
    ensure_dirs()
    log_path = LOGS / f"{test_id}.log"
    content = (
        f"COMMAND: {command}\n"
        f"EXIT_CODE: {exit_code}\n"
        f"TIMESTAMP: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
        f"{'=' * 60}\n"
        f"{output}\n"
    )
    log_path.write_text(content, encoding="utf-8", errors="replace")
    return f"review/logs/{test_id}.log"


def run_and_log(
    test_id: str,
    cmd: str | list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 120,
    shell: bool = False,
) -> tuple[int, str, str]:
    cmd_str = cmd if isinstance(cmd, str) else " ".join(str(x) for x in cmd)
    try:
        res = subprocess.run(
            cmd,
            cwd=str(cwd or ROOT),
            shell=shell,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = res.stdout + ("\n--- STDERR ---\n" + res.stderr if res.stderr else "")
        ev = write_log(test_id, cmd_str, res.returncode, out)
        return res.returncode, out, ev
    except subprocess.TimeoutExpired as exc:
        out = f"TIMEOUT after {timeout}s\n{exc.stdout or ''}\n{exc.stderr or ''}"
        ev = write_log(test_id, cmd_str, -999, out)
        return -999, out, ev
    except Exception as exc:
        ev = write_log(test_id, cmd_str, -1, f"EXCEPTION: {exc!r}")
        return -1, repr(exc), ev


if __name__ == "__main__":
    ensure_dirs()
    print("review helper ready")
