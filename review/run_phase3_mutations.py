"""Phase 3 (Mutation Sanity M-1..M-13) executed in an isolated throwaway copy under TEMP.

Never modifies the real repository tree!
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from record import ROOT, append_row, run_and_log, write_log  # noqa: E402

PY_VENV = str(ROOT / "edge" / ".venv" / "Scripts" / "python.exe")


def _make_throwaway() -> Path:
    dst = Path(tempfile.mkdtemp(prefix="sentra_mut_"))
    for sub in ("contracts", "edge", "backend"):
        src = ROOT / sub
        shutil.copytree(
            src,
            dst / sub,
            ignore=shutil.ignore_patterns(".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"),
        )
    # Reuse installed node_modules via directory junction on Windows so backend tests run fast without copying.
    nm_src = ROOT / "backend" / "node_modules"
    nm_dst = dst / "backend" / "node_modules"
    if nm_src.exists() and not nm_dst.exists():
        subprocess.run(["cmd", "/c", "mklink", "/J", str(nm_dst), str(nm_src)], capture_output=True)
    return dst


def _run_mutation(
    tid: str,
    desc: str,
    work: Path,
    rel_file: str,
    old: str,
    new: str,
    test_cmd: list[str] | str,
    *,
    cwd_sub: str = "",
    shell: bool = False,
) -> None:
    target = work / rel_file
    orig = target.read_text(encoding="utf-8")
    if old not in orig:
        ev = write_log(tid, f"mutate {rel_file}", -1, f"TARGET SNIPPET NOT FOUND in {rel_file}:\n{old}")
        append_row(tid, "M", desc, f"mutate {rel_file} & run tests", "CAUGHT", "BLOCKED: snippet mismatch", "BLOCKED", ev)
        return
    try:
        target.write_text(orig.replace(old, new, 1), encoding="utf-8")
        cwd = (work / cwd_sub) if cwd_sub else work
        rc, out, ev = run_and_log(tid, test_cmd, cwd=cwd, shell=shell, timeout=90)
        caught = rc != 0
        append_row(
            tid,
            "M",
            desc,
            f"mutate {rel_file} -> {test_cmd if isinstance(test_cmd, str) else ' '.join(test_cmd)}",
            "CAUGHT",
            "CAUGHT (test failed)" if caught else "SURVIVED (all tests passed!)",
            "PASS" if caught else "FAIL",
            ev,
            "" if caught else "MUTATION SURVIVOR: test suite failed to detect this defect",
        )
    finally:
        target.write_text(orig, encoding="utf-8")


def main() -> None:
    work = _make_throwaway()
    try:
        # M-1: fixed constant IV
        _run_mutation(
            "M-1", "Crypto: fixed constant IV", work,
            "edge/sentra/crypto.py",
            "nonce = os.urandom(IV_LEN) if iv is None else iv",
            "nonce = b'\\x00' * IV_LEN if iv is None else iv",
            [PY_VENV, "-m", "pytest", "edge/tests/test_crypto.py", "-q"],
        )
        # M-2: drop one field from AAD
        _run_mutation(
            "M-2", "Crypto: omit seq from AAD builder", work,
            "edge/sentra/crypto.py",
            'f"{envelope[\'device_id\']}|{envelope[\'created_at\']}|{envelope[\'seq\']}"',
            'f"{envelope[\'device_id\']}|{envelope[\'created_at\']}"',
            [PY_VENV, "-m", "pytest", "edge/tests/test_crypto.py", "-q"],
        )
        # M-3: skip command signature check
        _run_mutation(
            "M-3", "Command verify: skip HMAC signature check", work,
            "edge/sentra/transport.py",
            "if not verify_command(self.cmd_key, command):",
            "if False and not verify_command(self.cmd_key, command):",
            [PY_VENV, "-m", "pytest", "edge/tests/test_transport.py", "-q"],
        )
        # M-4: remove 30s freshness check
        _run_mutation(
            "M-4", "Command verify: remove 30s freshness check", work,
            "edge/sentra/transport.py",
            "if not isinstance(ts, (int, float)) or abs(self._time_ms() - int(ts)) > STALE_WINDOW_MS:",
            "if False:",
            [PY_VENV, "-m", "pytest", "edge/tests/test_transport.py", "-q"],
        )
        # M-5: remove nonce replay cache
        _run_mutation(
            "M-5", "Command verify: remove nonce replay cache", work,
            "edge/sentra/transport.py",
            "if not nonce or nonce in self._seen_nonces:",
            "if False:",
            [PY_VENV, "-m", "pytest", "edge/tests/test_transport.py", "-q"],
        )
        # M-6: omit clip_sha256 from hash-chain record
        _run_mutation(
            "M-6", "Hash chain: omit clip_sha256 from record", work,
            "edge/sentra/vault.py",
            '"clip_sha256": clip_sha256,',
            "",
            [PY_VENV, "-m", "pytest", "edge/tests/test_vault.py", "-q"],
        )
        # M-7: omit prev_hash from hash-chain formula
        _run_mutation(
            "M-7", "Hash chain: omit prev_hash from row_hash", work,
            "edge/sentra/vault.py",
            'return hashlib.sha256(f"{prev_hash}|{canonical}".encode("utf-8")).hexdigest()',
            'return hashlib.sha256(canonical.encode("utf-8")).hexdigest()',
            [PY_VENV, "-m", "pytest", "edge/tests/test_vault.py", "-q"],
        )
        # M-8: fusion AND -> OR for PIR/radar
        _run_mutation(
            "M-8", "Fusion: change AND to OR for PIR/radar", work,
            "edge/sentra/fusion.py",
            "if self._pending_pir_ts is not None and self._pending_radar_ts is not None:",
            "if self._pending_pir_ts is not None or self._pending_radar_ts is not None:",
            [PY_VENV, "-m", "pytest", "edge/tests/test_fusion.py", "-q"],
        )
        # M-9: fusion coincidence window 3s -> 30s
        _run_mutation(
            "M-9", "Fusion: set coincidence window to 30s", work,
            "edge/sentra/fusion.py",
            "if delta_s <= self.coincidence_s:",
            "if delta_s <= 30.0:",
            [PY_VENV, "-m", "pytest", "edge/tests/test_fusion.py", "-q"],
        )
        # M-10: privacy mask_snapshot no-op
        _run_mutation(
            "M-10", "Privacy: make mask_snapshot a no-op", work,
            "edge/sentra/privacy.py",
            "out = frame.copy()",
            "return frame.copy(), 0",
            [PY_VENV, "-m", "pytest", "edge/tests/test_privacy.py", "-q"],
        )
        # M-11: privacy disable low-conf withhold rule
        _run_mutation(
            "M-11", "Privacy: disable low-confidence withhold rule", work,
            "edge/sentra/privacy.py",
            "if has_low_confidence_person(frame_detections):",
            "if False:",
            [PY_VENV, "-m", "pytest", "edge/tests/test_privacy.py", "-q"],
        )
        # M-12: backend store plaintext category from payload (into ct or extra log)
        _run_mutation(
            "M-12", "Backend: store plaintext category on POST /api/events", work,
            "backend/src/routes/events.js",
            "const result = db.insertEvent(envelope, sizeBytes);",
            "const result = db.insertEvent({ ...envelope, ct: 'PLAINTEXT_CATEGORY:package_delivery' }, sizeBytes);",
            "node --test tests/",
            cwd_sub="backend",
            shell=True,
        )
        # M-13: backend remove device-token check on POST /api/events
        _run_mutation(
            "M-13", "Backend: remove device-token check on POST /api/events", work,
            "backend/src/routes/events.js",
            'router.post("/", requireDeviceToken(deviceApiKey), (req, res) => {',
            'router.post("/", (req, res) => {',
            "node --test tests/",
            cwd_sub="backend",
            shell=True,
        )
    finally:
        # Remove junction before rmtree so real backend/node_modules is NEVER deleted!
        nm_dst = work / "backend" / "node_modules"
        if nm_dst.exists():
            subprocess.run(["cmd", "/c", "rmdir", str(nm_dst)], capture_output=True)
        shutil.rmtree(work, ignore_errors=True)
    print("Phase 3 (mutations) complete.")


if __name__ == "__main__":
    main()
