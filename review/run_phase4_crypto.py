"""Phase 4 (Cross-Language Crypto & Contracts C-1..C-11) independent test runner."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "edge"))
from record import ROOT, append_row, run_and_log, write_log  # noqa: E402
from sentra.crypto import decrypt_payload, derive_keys, encrypt_payload, sign_command, verify_command  # noqa: E402

PY_VENV = str(ROOT / "edge" / ".venv" / "Scripts" / "python.exe")


def _node_eval(js_code: str, cwd: Path | None = None) -> tuple[int, str]:
    res = subprocess.run(
        ["node", "--input-type=module", "-e", js_code],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    return res.returncode, res.stdout + (("\n--- STDERR ---\n" + res.stderr) if res.stderr else "")


def _flip_bit_b64(b64_s: str, byte_index: int = 0) -> str:
    raw = bytearray(base64.b64decode(b64_s))
    raw[byte_index] ^= 0x01
    return base64.b64encode(bytes(raw)).decode("ascii")


def main() -> None:
    master_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
    enc_key, cmd_key = derive_keys(master_b64)
    sample_payload = {
        "category": "package_delivery",
        "confidence": 0.93,
        "trigger_source": "ultrasonic",
        "rule_detail": "parcel dropped — unicode ✓📦",
        "detections": [{"cls": "person", "conf": 0.93, "bbox": [10, 20, 100, 200]}],
        "masked": {"mode": "person_box", "persons": 1, "faces_found": 0},
        "snapshot_jpeg_b64": None,
        "snapshot_withheld": False,
        "clip": {"sha256": "a" * 64, "stored_bytes": 4096, "seconds": 20.0, "raw_bytes_equiv": 147456000},
        "chain": {"seq": 1, "row_hash": "b" * 64},
        "timings_ms": {
            "freeze_to_infer": 1.0, "infer": 10.0, "mask": 5.0, "store": 4.0,
            "encrypt": 0.2, "send": 3.0, "processing_total": 23.2, "time_to_alert": 24.2,
        },
    }
    env = encrypt_payload(
        enc_key, sample_payload,
        event_id="12345678-1234-4123-8123-123456789abc",
        device_id="sentra-qa-01",
        created_at="2026-12-19T08:00:00Z",
        seq=42,
    )

    # C-1: Python encrypts -> Node webcrypto decrypts
    js_c1 = f"""
import {{ deriveKeys, decryptEnvelope }} from './backend/src/crypto.js';
const {{ encKey }} = await deriveKeys({json.dumps(master_b64)});
const out = await decryptEnvelope(encKey, {json.dumps(env)});
console.log(JSON.stringify(out));
"""
    rc, out = _node_eval(js_c1)
    ok_c1 = rc == 0 and json.loads(out.splitlines()[0]) == sample_payload
    ev = write_log("C-1", "Python encrypt -> Node decrypt", rc, out)
    append_row("C-1", "C", "Python encrypts fresh payload, Node webcrypto decrypts", "node backend/src/crypto.js", "identical plaintext", "identical" if ok_c1 else out[:120], "PASS" if ok_c1 else "FAIL", ev)

    # C-2: Python encrypts -> Dashboard TS crypto decrypts (Node 26 native TS strip)
    js_c2 = f"""
import {{ importMaster, deriveKeys, decryptEnvelope }} from './dashboard/src/lib/crypto.ts';
const mk = await importMaster({json.dumps(master_b64)});
const {{ encKey }} = await deriveKeys(mk);
const out = await decryptEnvelope(encKey, {json.dumps(env)});
console.log(JSON.stringify(out));
"""
    rc, out = _node_eval(js_c2)
    try:
        ok_c2 = rc == 0 and json.loads(out.splitlines()[0]) == sample_payload
    except Exception:
        ok_c2 = False
    ev = write_log("C-2", "Python encrypt -> Dashboard crypto.ts decrypt", rc, out)
    append_row("C-2", "C", "Python encrypts, dashboard crypto.ts decrypts", "node dashboard/src/lib/crypto.ts", "identical plaintext", "identical" if ok_c2 else f"rc={rc} {out[:100]}", "PASS" if ok_c2 else "FAIL", ev)

    # C-3: Dashboard signs command -> Python verify_command accepts
    cmd = {"cmd": "BUZZER_ON", "arg": 5, "ts": 1797665000000, "nonce": os.urandom(16).hex()}
    js_c3 = f"""
import {{ importMaster, deriveKeys, signCommand }} from './dashboard/src/lib/crypto.ts';
const mk = await importMaster({json.dumps(master_b64)});
const {{ cmdKey }} = await deriveKeys(mk);
console.log(await signCommand(cmdKey, {json.dumps(cmd)}));
"""
    rc, out = _node_eval(js_c3)
    dash_sig = out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
    py_ok = verify_command(cmd_key, {**cmd, "sig": dash_sig}) if dash_sig else False
    ev = write_log("C-3", "Dashboard signCommand -> Python verify_command", rc, f"sig={dash_sig}\nverify_command={py_ok}\n{out}")
    append_row("C-3", "C", "Dashboard signs HMAC command, Python verifies", "signCommand -> verify_command", "accepted", f"verify={py_ok}", "PASS" if py_ok else "FAIL", ev)

    # C-4: Python signs command -> Dashboard crypto produces identical sig
    py_sig = sign_command(cmd_key, cmd)
    ok_c4 = (dash_sig == py_sig) and bool(py_sig)
    ev = write_log("C-4", "Python sign_command -> Dashboard signCommand match", 0 if ok_c4 else 1, f"py_sig={py_sig}\ndash_sig={dash_sig}\nmatch={ok_c4}")
    append_row("C-4", "C", "Python signs HMAC command, dashboard matches", "sign_command vs signCommand", "identical hex sig", f"match={ok_c4}", "PASS" if ok_c4 else "FAIL", ev, "dashboard/src/lib/crypto.ts exposes signCommand, not verifyCommand")

    # C-5: 1-bit flip in ct, iv, tag (last 16 bytes), and all 5 AAD fields x 3 implementations
    ct_raw_len = len(base64.b64decode(env["ct"]))
    variants = [
        ("ct", {**env, "ct": _flip_bit_b64(env["ct"], 0)}),
        ("iv", {**env, "iv": _flip_bit_b64(env["iv"], 0)}),
        ("tag", {**env, "ct": _flip_bit_b64(env["ct"], ct_raw_len - 1)}),
        ("v", {**env, "v": env["v"] ^ 1}),
        ("event_id", {**env, "event_id": ("0" if env["event_id"][0] != "0" else "1") + env["event_id"][1:]}),
        ("device_id", {**env, "device_id": "X" + env["device_id"][1:]}),
        ("created_at", {**env, "created_at": env["created_at"].replace("08:00:00", "08:00:01")}),
        ("seq", {**env, "seq": env["seq"] ^ 1}),
    ]
    c5_log = []
    c5_fail = 0
    for name, mutated in variants:
        try:
            decrypt_payload(enc_key, mutated)
            py_res = "UNEXPECTED_OK"
            c5_fail += 1
        except Exception as exc:
            py_res = f"REJECTED({type(exc).__name__})"
        rc_n, out_n = _node_eval(f"import {{deriveKeys,decryptEnvelope}} from './backend/src/crypto.js'; const {{encKey}}=await deriveKeys({json.dumps(master_b64)}); try {{ await decryptEnvelope(encKey,{json.dumps(mutated)}); console.log('UNEXPECTED_OK'); }} catch(e) {{ console.log('REJECTED('+e.name+')'); }}")
        node_res = out_n.strip().splitlines()[0]
        if "REJECTED" not in node_res:
            c5_fail += 1
        rc_d, out_d = _node_eval(f"import {{importMaster,deriveKeys,decryptEnvelope}} from './dashboard/src/lib/crypto.ts'; const mk=await importMaster({json.dumps(master_b64)}); const {{encKey}}=await deriveKeys(mk); try {{ await decryptEnvelope(encKey,{json.dumps(mutated)}); console.log('UNEXPECTED_OK'); }} catch(e) {{ console.log('REJECTED('+e.name+')'); }}")
        dash_res = out_d.strip().splitlines()[0]
        if "REJECTED" not in dash_res:
            c5_fail += 1
        c5_log.append(f"{name:11s} | py={py_res} | node={node_res} | dash={dash_res}")
    ev = write_log("C-5", "8 bit-flip variants x 3 implementations (24 checks)", 0 if c5_fail == 0 else 1, "\n".join(c5_log))
    append_row("C-5", "C", "Bit-flip ct, iv, tag, and 5 AAD fields x 3 impls", "24 tamper decrypt checks", "all 24 fail cleanly", f"failures={c5_fail}/24", "PASS" if c5_fail == 0 else "FAIL", ev)

    # C-6: decrypt with wrong key
    wrong_enc, _ = derive_keys(base64.b64encode(os.urandom(32)).decode("ascii"))
    try:
        decrypt_payload(wrong_enc, env)
        ok_c6 = False
        msg_c6 = "UNEXPECTED_OK"
    except Exception as exc:
        ok_c6 = True
        msg_c6 = f"REJECTED({type(exc).__name__})"
    ev = write_log("C-6", "decrypt with wrong key", 0 if ok_c6 else 1, msg_c6)
    append_row("C-6", "C", "Decrypt with wrong key fails cleanly", "decrypt_payload(wrong_enc, env)", "clean failure", msg_c6, "PASS" if ok_c6 else "FAIL", ev)

    # C-7: enc_key != cmd_key separation
    keys_differ = enc_key != cmd_key
    wrong_cmd_sig = sign_command(enc_key, cmd)
    cmd_with_enc_rejected = not verify_command(cmd_key, {**cmd, "sig": wrong_cmd_sig})
    try:
        decrypt_payload(cmd_key, env)
        enc_with_cmd_rejected = False
    except Exception:
        enc_with_cmd_rejected = True
    ok_c7 = keys_differ and cmd_with_enc_rejected and enc_with_cmd_rejected
    ev = write_log("C-7", "HKDF key separation", 0 if ok_c7 else 1, f"keys_differ={keys_differ}\ncmd_with_enc_rejected={cmd_with_enc_rejected}\nenc_with_cmd_rejected={enc_with_cmd_rejected}")
    append_row("C-7", "C", "enc_key != cmd_key cross-use rejected", "key separation check", "all hold", f"ok={ok_c7}", "PASS" if ok_c7 else "FAIL", ev)

    # C-8: 10,000 envelopes unique 12-byte IVs
    ivs = set()
    bad_len = 0
    for i in range(10_000):
        e = encrypt_payload(enc_key, {"i": i}, event_id=f"00000000-0000-4000-8000-{i:012d}", device_id="d", created_at="2026-12-19T08:00:00Z", seq=i)
        raw_iv = base64.b64decode(e["iv"])
        if len(raw_iv) != 12:
            bad_len += 1
        ivs.add(e["iv"])
    collisions = 10_000 - len(ivs)
    ev = write_log("C-8", "10,000 envelopes IV uniqueness", 0 if (collisions == 0 and bad_len == 0) else 1, f"total=10000, unique={len(ivs)}, collisions={collisions}, bad_len={bad_len}")
    append_row("C-8", "C", "10,000 envelopes unique 12-byte IVs", "10k encrypt_payload loop", "0 collisions", f"collisions={collisions}, bad_len={bad_len}", "PASS" if (collisions == 0 and bad_len == 0) else "FAIL", ev)

    # C-9: Payload edge cases across all 3 impls
    edge_cases = [
        ("empty_obj", {}),
        ("1mb_payload", {"blob": "A" * 1_048_576}),
        ("unicode_emoji", {"msg": "नमस्ते 🔒📦🏠 éàü"}),
        ("null_snapshot", {"snapshot_jpeg_b64": None, "snapshot_withheld": False}),
        ("withheld_true", {"snapshot_jpeg_b64": None, "snapshot_withheld": True}),
    ]
    c9_lines = []
    c9_ok = True
    for name, pl in edge_cases:
        e = encrypt_payload(enc_key, pl, event_id="12345678-1234-4123-8123-123456789abc", device_id="d", created_at="2026-12-19T08:00:00Z", seq=1)
        py_match = decrypt_payload(enc_key, e) == pl
        # Write envelope to temp file so 1MB payload doesn't overflow Windows argv limit!
        tf = Path(tempfile.mktemp(suffix=".json"))
        tf.write_text(json.dumps(e), encoding="utf-8")
        try:
            rc_n, out_n = _node_eval(f"import fs from 'node:fs'; import {{deriveKeys,decryptEnvelope}} from './backend/src/crypto.js'; const e=JSON.parse(fs.readFileSync({json.dumps(str(tf))},'utf8')); const {{encKey}}=await deriveKeys({json.dumps(master_b64)}); const d=await decryptEnvelope(encKey,e); console.log(JSON.stringify(d).length);")
            rc_d, out_d = _node_eval(f"import fs from 'node:fs'; import {{importMaster,deriveKeys,decryptEnvelope}} from './dashboard/src/lib/crypto.ts'; const e=JSON.parse(fs.readFileSync({json.dumps(str(tf))},'utf8')); const mk=await importMaster({json.dumps(master_b64)}); const {{encKey}}=await deriveKeys(mk); const d=await decryptEnvelope(encKey,e); console.log(JSON.stringify(d).length);")
        finally:
            tf.unlink(missing_ok=True)
        expected_len = len(json.dumps(pl, separators=(",", ":")))
        n_ok = rc_n == 0 and int(out_n.strip().splitlines()[0]) == expected_len
        d_ok = rc_d == 0 and int(out_d.strip().splitlines()[0]) == expected_len
        if not (py_match and n_ok and d_ok):
            c9_ok = False
        c9_lines.append(f"{name:15s} | py={py_match} | node={n_ok} | dash={d_ok}")
    ev = write_log("C-9", "payload edge cases x 3 impls", 0 if c9_ok else 1, "\n".join(c9_lines))
    append_row("C-9", "C", "Empty, 1MB, unicode/emoji, null/withheld round-trip", "5 edge payloads x 3 impls", "all OK", f"all_ok={c9_ok}", "PASS" if c9_ok else "FAIL", ev)

    # C-10: Schema validation via backend Ajv (valid + 3 broken samples)
    js_c10 = f"""
import {{ validateEnvelope, validateCommand }} from './backend/src/validators.js';
import fs from 'node:fs';
const vec = JSON.parse(fs.readFileSync('./contracts/test_vectors.json','utf8'));
const results = {{
  valid_env: validateEnvelope(vec.envelope),
  valid_cmd: validateCommand(vec.command),
  missing_iv: !validateEnvelope((() => {{ const c = {{...vec.envelope}}; delete c.iv; return c; }})()),
  extra_field: !validateEnvelope({{...vec.envelope, extra: 123}}),
  wrong_v: !validateEnvelope({{...vec.envelope, v: 2}}),
}};
console.log(JSON.stringify(results));
"""
    rc, out = _node_eval(js_c10)
    res_j = json.loads(out.splitlines()[0]) if rc == 0 else {}
    ok_c10 = rc == 0 and all(res_j.values())
    ev = write_log("C-10", "Ajv schema validation (valid + broken)", rc, out)
    append_row("C-10", "C", "Validate envelopes/commands & reject broken samples", "backend Ajv validators", "valid pass, broken reject", json.dumps(res_j), "PASS" if ok_c10 else "FAIL", ev, "jsonschema not installed in edge/.venv; tested via backend Ajv")

    # C-11: Constant-time HMAC & CSPRNG source inspection
    py_crypto = (ROOT / "edge" / "sentra" / "crypto.py").read_text(encoding="utf-8")
    js_auth = (ROOT / "backend" / "src" / "auth.js").read_text(encoding="utf-8")
    ts_api = (ROOT / "dashboard" / "src" / "lib" / "api.ts").read_text(encoding="utf-8")
    bad_rng = []
    for p in list((ROOT / "edge" / "sentra").rglob("*.py")) + list((ROOT / "backend" / "src").rglob("*.js")) + list((ROOT / "dashboard" / "src").rglob("*.ts*")):
        t = p.read_text(encoding="utf-8")
        if re.search(r"\bimport random\b|Math\.random\(", t):
            bad_rng.append(str(p.relative_to(ROOT)))
    checks = {
        "py_compare_digest": "hmac.compare_digest" in py_crypto,
        "py_os_urandom": "os.urandom" in py_crypto,
        "js_timingSafeEqual": "timingSafeEqual" in js_auth,
        "ts_getRandomValues": "crypto.getRandomValues" in ts_api,
        "no_insecure_rng": len(bad_rng) == 0,
    }
    ok_c11 = all(checks.values())
    ev = write_log("C-11", "constant-time compare & CSPRNG audit", 0 if ok_c11 else 1, json.dumps({**checks, "bad_rng_files": bad_rng}, indent=2))
    append_row("C-11", "C", "Constant-time HMAC compare & CSPRNG audit", "source inspection", "all yes", json.dumps(checks), "PASS" if ok_c11 else "FAIL", ev)
    print("Phase 4 complete.")


if __name__ == "__main__":
    main()
