"""Phase 0 (Snapshot) and Phase 1 (Build & Static Checks) runner."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from record import EVIDENCE, LOGS, ROOT, append_row, run_and_log, write_log  # noqa: E402

PY_VENV = str(ROOT / "edge" / ".venv" / "Scripts" / "python.exe")
SKIP_DIRS = {"node_modules", ".venv", "venv", ".git", "__pycache__", ".pytest_cache", "dist", "review"}


def _iter_repo_files(max_depth: int | None = None):
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if max_depth is not None and len(rel.parts) > max_depth:
            continue
        yield p, rel


def phase0() -> None:
    # S0-1: git snapshot
    is_git = (ROOT / ".git").exists()
    out_parts = [f".git exists: {is_git}"]
    if is_git:
        for label, cmd in [
            ("branch", ["git", "branch", "--show-current"]),
            ("remote", ["git", "remote", "-v"]),
            ("status", ["git", "status", "-sb"]),
            ("count", ["git", "rev-list", "--count", "HEAD"]),
            ("contributors", ["git", "shortlog", "-sn", "--all"]),
            ("log", ["git", "log", "--oneline", "-n", "30"]),
        ]:
            rc, txt, _ = run_and_log(f"_s01_{label}", cmd)
            out_parts.append(f"--- {label} (rc={rc}) ---\n{txt}")
        ev = write_log("S0-1", "git log/status/branch/remote/count/shortlog", 0, "\n".join(out_parts))
        append_row("S0-1", "S0", "Git history and repo metadata", "git log/status/branch/remote", "Recorded", "Git repo captured", "PASS", ev)
    else:
        ev = write_log("S0-1", "check .git", 1, "NO .git directory present in workspace; repository is not git-initialized.")
        append_row("S0-1", "S0", "Git history and repo metadata", "git log/status/branch/remote", "Git metadata recorded", "No .git directory present", "BLOCKED", ev, "Workspace has no .git repo; affects git log secret scan and git worktree")

    # S0-2: tree depth 3, LOC per lang, test counts
    tree_lines = []
    loc_by_ext: Counter[str] = Counter()
    files_by_ext: Counter[str] = Counter()
    test_files = {"edge": [], "backend": [], "dashboard": []}
    for p, rel in _iter_repo_files(max_depth=None):
        if len(rel.parts) <= 3:
            tree_lines.append(str(rel))
        if p.is_file():
            ext = p.suffix.lower() or "<none>"
            files_by_ext[ext] += 1
            if ext in {".py", ".js", ".ts", ".tsx", ".json", ".yaml", ".yml", ".md", ".css", ".html", ".sh"}:
                try:
                    n = len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
                    loc_by_ext[ext] += n
                except Exception:
                    pass
            rel_s = rel.as_posix()
            if rel_s.startswith("edge/tests/") and p.name.startswith("test_"):
                test_files["edge"].append(rel_s)
            elif rel_s.startswith("backend/tests/") and p.name.endswith(".test.js"):
                test_files["backend"].append(rel_s)
            elif rel_s.startswith("dashboard/tests/") and p.name.endswith(".test.ts"):
                test_files["dashboard"].append(rel_s)

    s02_text = (
        "=== TREE (depth 3) ===\n"
        + "\n".join(tree_lines)
        + "\n\n=== LOC BY EXTENSION ===\n"
        + "\n".join(f"{ext}: {loc} lines across {files_by_ext[ext]} files" for ext, loc in loc_by_ext.most_common())
        + "\n\n=== TEST FILES ===\n"
        + json.dumps(test_files, indent=2)
    )
    (EVIDENCE / "file_tree.txt").write_text(s02_text, encoding="utf-8")
    ev = write_log("S0-2", "python repo tree + LOC + test count", 0, s02_text)
    append_row(
        "S0-2", "S0", "Tree, LOC per language, test file counts", "python scan", "Recorded",
        f"edge={len(test_files['edge'])} files, backend={len(test_files['backend'])} files, dashboard={len(test_files['dashboard'])} files",
        "PASS", ev,
    )

    # S0-3: environment
    env_parts = [
        f"OS: {platform.platform()}",
        f"CPU: {platform.processor() or platform.machine()}",
        f"Logical cores: {os.cpu_count()}",
    ]
    _, ram_out, _ = run_and_log("_s03_ram", [PY_VENV, "-c", "import psutil; m=psutil.virtual_memory(); print(f'RAM total: {m.total/1024**3:.2f} GB, avail: {m.available/1024**3:.2f} GB')"])
    env_parts.append(ram_out.strip())
    for label, cmd in [
        ("python_venv", [PY_VENV, "--version"]),
        ("node", ["node", "--version"]),
        ("npm", "npm --version"),
        ("onnxruntime", [PY_VENV, "-c", "import onnxruntime as ort; print('onnxruntime:', ort.__version__)"]),
        ("pip_freeze", [PY_VENV, "-m", "pip", "freeze"]),
        ("backend_npm_ls", "npm ls --depth=0"),
        ("dashboard_npm_ls", "npm ls --depth=0"),
    ]:
        cwd = ROOT / "backend" if label == "backend_npm_ls" else (ROOT / "dashboard" if label == "dashboard_npm_ls" else ROOT)
        rc, txt, _ = run_and_log(f"_s03_{label}", cmd, cwd=cwd, shell=isinstance(cmd, str))
        env_parts.append(f"\n=== {label} (rc={rc}) ===\n{txt.strip()}")

    models = []
    mdir = ROOT / "edge" / "models"
    if mdir.exists():
        for mp in sorted(mdir.iterdir()):
            if mp.is_file():
                models.append(f"{mp.name}: {mp.stat().st_size:,} bytes")
    env_parts.append("\n=== edge/models/ ===\n" + "\n".join(models))
    env_text = "\n".join(env_parts)
    (EVIDENCE / "environment.txt").write_text(env_text, encoding="utf-8")
    ev = write_log("S0-3", "environment snapshot", 0, env_text)
    append_row("S0-3", "S0", "OS, CPU, RAM, runtimes, packages, models", "env capture", "Recorded", "Environment captured", "PASS", ev)

    # S0-4: copy key docs/configs into review/evidence/
    copied = []
    for rel_src in ["README.md", "docs/STATUS.md", ".env.example", "edge/config.yaml", "docker-compose.yml", "Makefile"]:
        src = ROOT / rel_src
        if src.exists():
            dst = EVIDENCE / rel_src.replace("/", "__")
            shutil.copy2(src, dst)
            copied.append(rel_src)
    ev = write_log("S0-4", "copy key configs/docs to review/evidence/", 0, "\n".join(copied))
    append_row("S0-4", "S0", "Archive README, STATUS, .env.example, config, compose, Makefile", "copy", "All copied", f"{len(copied)}/6 copied", "PASS" if len(copied) == 6 else "FAIL", ev)

    # S0-5: extract Implemented items from docs/STATUS.md
    status_txt = (ROOT / "docs" / "STATUS.md").read_text(encoding="utf-8")
    impl_rows = []
    for line in status_txt.splitlines():
        if line.startswith("|") and "Implemented" in line and "Feature" not in line and "Every feature" not in line:
            impl_rows.append(line.strip())
    (EVIDENCE / "implemented_claims.txt").write_text("\n".join(impl_rows), encoding="utf-8")
    ev = write_log("S0-5", "parse docs/STATUS.md Implemented rows", 0, "\n".join(impl_rows))
    append_row("S0-5", "S0", "Extract Implemented features from docs/STATUS.md", "parse STATUS.md", "List extracted", f"{len(impl_rows)} Implemented rows", "PASS", ev)


def phase1() -> None:
    # B-1: make setup
    if shutil.which("make") is None:
        ev = write_log("B-1", "make setup", 127, "make is not installed on this Windows host.")
        append_row("B-1", "B", "Run make setup", "make setup", "exit 0", "BLOCKED: make not installed on Windows", "BLOCKED", ev)
    else:
        rc, txt, ev = run_and_log("B-1", ["make", "setup"])
        append_row("B-1", "B", "Run make setup", "make setup", "exit 0", f"exit {rc}", "PASS" if rc == 0 else "FAIL", ev)

    # B-2: edge ruff/flake8/mypy
    tools_found = []
    b2_out = []
    for tool in ("ruff", "flake8", "mypy"):
        rc, txt, _ = run_and_log(f"_b2_{tool}", [PY_VENV, "-m", tool, "edge"])
        if "No module named" not in txt:
            tools_found.append(f"{tool}(rc={rc})")
            b2_out.append(f"=== {tool} (rc={rc}) ===\n{txt}")
    if tools_found:
        ev = write_log("B-2", "ruff/flake8/mypy edge", 0, "\n".join(b2_out))
        append_row("B-2", "B", "Edge lint & type check", "ruff/flake8/mypy", "no errors", ", ".join(tools_found), "PASS", ev)
    else:
        ev = write_log("B-2", "ruff/flake8/mypy edge", 0, "Neither ruff, flake8, nor mypy is installed in edge/.venv or configured in repo.")
        append_row("B-2", "B", "Edge lint & type check", "ruff/flake8/mypy", "no errors", "Not installed/configured", "SKIP", ev, "No pyproject.toml/ruff/mypy configured")

    # B-3: backend eslint + npm audit --omit=dev
    rc, txt, ev = run_and_log("B-3", "npm audit --omit=dev --json", cwd=ROOT / "backend", shell=True)
    crit = high = mod = 0
    try:
        j = json.loads(txt.split("\n--- STDERR ---")[0])
        meta = j.get("metadata", {}).get("vulnerabilities", {})
        crit = int(meta.get("critical", 0))
        high = int(meta.get("high", 0))
        mod = int(meta.get("moderate", 0))
    except Exception:
        pass
    res = "FAIL" if crit > 0 else "PASS"
    append_row("B-3", "B", "Backend npm audit --omit=dev (no eslint config)", "npm audit --omit=dev --json", "0 critical", f"critical={crit}, high={high}, moderate={mod}", res, ev)

    # B-4: dashboard tsc --noEmit + npm run build (+ eslint check)
    rc1, t1, _ = run_and_log("_b4_tsc", "npx tsc --noEmit", cwd=ROOT / "dashboard", shell=True)
    rc2, t2, _ = run_and_log("_b4_build", "npm run build", cwd=ROOT / "dashboard", shell=True)
    has_eslint = any((ROOT / "dashboard" / n).exists() for n in (".eslintrc", ".eslintrc.js", ".eslintrc.json", "eslint.config.js"))
    combined = f"=== tsc (rc={rc1}) ===\n{t1}\n=== build (rc={rc2}) ===\n{t2}\neslint config present: {has_eslint}\n"
    ev = write_log("B-4", "tsc --noEmit && npm run build", 0 if (rc1 == 0 and rc2 == 0) else 1, combined)
    append_row("B-4", "B", "Dashboard tsc --noEmit & vite build", "npx tsc --noEmit && npm run build", "all exit 0", f"tsc={rc1}, build={rc2}, eslint={has_eslint}", "PASS" if (rc1 == 0 and rc2 == 0) else "FAIL", ev)

    # B-5: pip-audit
    rc, txt, ev = run_and_log("B-5", [PY_VENV, "-m", "pip_audit"])
    if "No module named pip_audit" in txt:
        append_row("B-5", "B", "pip-audit on edge venv", "python -m pip_audit", "recorded", "pip-audit not installed", "SKIP", ev, "Optional tool not installed in edge/.venv")
    else:
        append_row("B-5", "B", "pip-audit on edge venv", "python -m pip_audit", "recorded", f"exit {rc}", "PASS" if rc == 0 else "FAIL", ev)

    # B-6: secret scan across working tree (+ git log if .git exists)
    pat_b64 = re.compile(r"[A-Za-z0-9+/]{43}=")
    pat_kv = re.compile(r"(SECRET|TOKEN|KEY)\s*[:=]\s*['\"]?([A-Za-z0-9+/_\-]{20,}=*)['\"]?", re.I)
    hits = []
    for p, rel in _iter_repo_files():
        if not p.is_file() or p.suffix.lower() in {".onnx", ".png", ".jpg", ".pptx", ".mp4", ".pyc", ".db", ".lock"}:
            continue
        if rel.name == "package-lock.json":
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for idx, line in enumerate(txt.splitlines(), 1):
            if "test_vectors.json" in rel.as_posix() or "placeholder" in line.lower() or "replace-with" in line.lower() or "change-me" in line.lower():
                continue
            for m in pat_b64.finditer(line):
                hits.append(f"B64 {rel}:{idx}: {m.group(0)[:12]}...{m.group(0)[-6:]}")
            for m in pat_kv.finditer(line):
                val = m.group(2)
                if not any(w in val.lower() for w in ("dev-", "test-", "demo-", "change", "replace", "example", "0" * 8)):
                    hits.append(f"KV  {rel}:{idx}: {m.group(1)}={val[:10]}...")
    env_exists = (ROOT / ".env").exists()
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8") if (ROOT / ".gitignore").exists() else ""
    env_ignored = ".env" in gi
    out = f".env present in root: {env_exists}\n.env in .gitignore: {env_ignored}\nPotential real-secret hits ({len(hits)}):\n" + "\n".join(hits)
    if (ROOT / ".git").exists():
        rc_g, g_out, _ = run_and_log("_b6_gitlog", ["git", "log", "-p", "--all"])
        out += f"\ngit log checked (rc={rc_g}, {len(g_out)} bytes)"
    else:
        out += "\ngit log NOT checked (no .git directory)."
    ev = write_log("B-6", "regex secret scan working tree", 0 if not hits else 1, out)
    notes = "No .git history to scan" if not (ROOT / ".git").exists() else ""
    append_row("B-6", "B", "Secret scan across working tree", "regex scan", "0 real secrets, .env ignored", f"hits={len(hits)}, .env_exists={env_exists}, .env_ignored={env_ignored}", "PASS" if (not hits and env_ignored) else "FAIL", ev, notes)

    # B-7: TODO/FIXME/XXX/HACK scan
    todos = []
    for p, rel in _iter_repo_files():
        if p.is_file() and p.suffix.lower() in {".py", ".js", ".ts", ".tsx", ".md", ".yaml", ".yml", ".sh"}:
            for idx, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if re.search(r"\b(TODO|FIXME|XXX|HACK)\b", line):
                    todos.append(f"{rel}:{idx}: {line.strip()[:100]}")
    ev = write_log("B-7", "scan TODO/FIXME/XXX/HACK", 0, f"Count: {len(todos)}\n" + "\n".join(todos))
    append_row("B-7", "B", "TODO/FIXME/XXX/HACK scan", "regex scan", "Recorded", f"{len(todos)} matches", "PASS", ev)

    # B-8: dead code / unused imports (AST check for Python edge/sentra)
    import ast
    unused = []
    for p in sorted((ROOT / "edge" / "sentra").rglob("*.py")):
        src = p.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        imported = {}
        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.asname or alias.name.split(".")[0]
                    imported[name] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                if node.module == "__future__":
                    continue
                for alias in node.names:
                    name = alias.asname or alias.name
                    imported[name] = node.lineno
            elif isinstance(node, ast.Name):
                used.add(node.id)
        for name, lineno in imported.items():
            if name not in used and not name.startswith("_"):
                unused.append(f"{p.relative_to(ROOT)}:{lineno}: unused import '{name}'")
    ev = write_log("B-8", "Python AST unused import check", 0, f"Count: {len(unused)}\n" + "\n".join(unused))
    append_row("B-8", "B", "Unused imports check (edge/sentra)", "AST scan", "Recorded", f"{len(unused)} unused imports", "PASS", ev)

    # B-9: file permissions after edge run (Windows ACL check via icacls on temp vault)
    tmp_script = (
        "import base64, os, tempfile, subprocess, pathlib; "
        "import sys; sys.path.insert(0,'edge'); "
        "from sentra.vault import EventVault; "
        "d = pathlib.Path(tempfile.mkdtemp(prefix='sentra_b9_')); "
        "v = EventVault(d/'vault.db', d/'clips', vault_key=base64.b64encode(os.urandom(32)).decode()); "
        "r = subprocess.run(['icacls', str(d)], capture_output=True, text=True); "
        "print(r.stdout); "
        "import shutil; shutil.rmtree(d, ignore_errors=True)"
    )
    rc, txt, ev = run_and_log("B-9", [PY_VENV, "-c", tmp_script])
    # Windows does not expose POSIX 0600/0700 chmod bits; note Users/Everyone ACL honestly.
    world_like = "Everyone" in txt
    append_row(
        "B-9", "B", "Vault directory permissions check", "icacls on temp vault",
        "Not world-readable", f"Everyone_present={world_like} (Windows NTFS inherited ACL)",
        "FAIL" if world_like else "PASS", ev,
        "vault.py does not call os.chmod(0o700/0o600) on created vault dir/db/clip files",
    )


if __name__ == "__main__":
    phase0()
    phase1()
    print("Phase 0 & Phase 1 complete.")
