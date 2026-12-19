# SENTRA Final Red-Team Security & Readiness Audit (P18)

Conducted from the perspective of a hostile hackathon judge with IoT security experience against the full repository after P0–P17.

## Summary

| Severity | Found | Fixed in P18 | Remaining |
|----------|-------|--------------|-----------|
| **Critical** | 0 | 0 | 0 |
| **High** | 4 | 4 | 0 |
| **Medium** | 2 | 2 | 0 |
| **Low / Info** | 4 | 0 | 4 (documented below) |

---

## 1. Unbacked Claims
- **Checked:** `README.md`, `deck/SENTRA_R2.pptx`, `docs/KPI.md`, `docs/DEMO_SCRIPT.md`, `docs/JUDGE_QA.md` against `docs/kpi_results.json`.
- **Result:** **PASS.** All 30 cross-checked figures in `README.md` match `docs/kpi_results.json` verbatim. Deck reads all KPI numbers dynamically via Python. `mode: "simulated_laptop"`, `dataset: "scripted_synthetic"`, and 2 Mbps 1080p stream `"assumption": true` are explicitly labeled everywhere. Zero occurrences of `"zero-knowledge"` exist across repo Markdown, code, or deck.

## 2. Implemented vs. Demoable
- **Finding [HIGH — FIXED]:** `edge/models/*.onnx` is gitignored, so a fresh clone would fail to run `PersonDetector` without discovering `edge/models/get_models.py`.
  - **Fix:** Added a prominent clean-checkout note in `README.md` Quickstart and a `make models` target in `Makefile`.
- **Check:** All other features marked `Implemented` in `docs/STATUS.md` are runnable via `scripts/demo_all.py` (10/10 steps passing) or the test suites (80 passing tests).

## 3. Secret / Plaintext / Image Leaks
- **Checked:** All backend `src/*.js` files, edge `crypto.py` / `vault.py` / `transport.py` / `fsm.py`, dashboard `src/`, `.env.example`, and `.gitignore`.
- **Result:**
  - Zero `localStorage` usage in `dashboard/src/` (`sessionStorage` only).
  - Zero backend logging/echoing of `req.body`, `process.env`, master keys, or vault keys.
  - Raw temp clips are deleted on rule discard (`fsm.py`) and zero-overwritten before unlink after vault encryption (`vault.py`).
  - Relay DB & HTTP scans confirm `0` JPEG `FFD8FF` bytes and `0` plaintext categories.
- **Finding [MEDIUM — FIXED]:** Stray Office lock file `deck/~$SENTRA_R2.pptx` present while deck was open, and `.gitignore` lacked `~$*`.
  - **Fix:** Added `~$*` to `.gitignore`.
- **Finding [HIGH — FIXED]:** `.env.example` omitted `SENTRA_VAULT_KEY_B64` and lacked a clear warning that loading edge keys into the backend triggers the blind-relay startup guard.
  - **Fix:** Added `SENTRA_VAULT_KEY_B64` and a prominent security warning header in `.env.example`.

## 4. Crypto Misuse
- **Checked:** `edge/sentra/crypto.py`, `backend/src/crypto.js`, `dashboard/src/lib/crypto.ts`.
- **Result:** **PASS.**
  - Fresh 96-bit IV via `os.urandom(12)` on every `encrypt_payload` and `encrypt_clip_file`.
  - Exact AAD binding: UTF-8 `"{v}|{event_id}|{device_id}|{created_at}|{seq}"` verified by 1-bit flip tests on `ct`, `iv`, and all 5 AAD fields across all three languages.
  - HKDF-SHA256 separation: `salt="sentra-v1"`, `info="enc"` (`enc_key`) vs `info="cmd"` (`cmd_key`).
  - `backend/src/server.js` aborts startup if `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` is present.
  - Shared `contracts/test_vectors.json` guarded by CI `contract-drift` job.

## 5. Command Replay / Forgery
- **Checked:** `edge/sentra/transport.py`, `backend/src/routes/commands.js`, `backend/src/sockets.js`.
- **Result:** **PASS.**
  - Relay never holds `cmd_key`; validates JSON schema only (`Ajv`) and rate-limits `POST /api/commands`.
  - Edge enforces `bad_sig` → `stale` (`±30 s`) → `replay` (LRU-1000 nonce cache) → `not_allowed` allowlist → `rate_limited` (`≥ 2.0 s`), and clamps `BUZZER_ON` duration to `≤ 10 s`.
- **Residual [LOW]:** If the relay backend is completely unreachable during `VERIFY_CHAIN`, `transport.py` falls back to local `self.vault.get_anchors()` so unit tests work offline. In production, offline fallback cannot catch a full local `recompute-chain`; operators should treat online anchor checks as authoritative.

## 6. Dead Code & TODOs
- **Scanned:** All source, config, workflow, and Markdown files (excluding vendor/build dirs).
- **Result:** `0` `TODO` / `FIXME` / `HACK` / `XXX` markers found.
- **Finding [HIGH — FIXED]:** `README.md` contained one local absolute `file:///c:/Users/.../docs/kpi_results.json` link that would break on GitHub.
  - **Fix:** Converted to relative link `[docs/kpi_results.json](docs/kpi_results.json)`.
- **Finding [HIGH — FIXED]:** `Makefile` had drifted from actual code paths: `VENV` pointed to `edge/venv` instead of `edge/.venv`, `sim` passed `SENTRA_SCENARIO` env var instead of `--scenario $(SCENARIO)`, `verify` omitted the required `db_path` argument, and targets invoked global `python3` instead of `$(VENV_PY)`.
  - **Fix:** Updated `Makefile` with `VENV ?= edge/.venv`, `models` target, `--scenario $(SCENARIO) --demo-person --once`, `$(VENV_PY)`, and `$(DB)` for `verify`.

## 7. Install & Clean-Run Friction
- **Finding [MEDIUM — FIXED]:** `docker-compose.yml` and `.env.example` used `SENTRA_DEVICE_KEY` while `edge/sentra/main.py` reads `SENTRA_DEVICE_TOKEN` (with `DEVICE_API_KEY` fallback).
  - **Fix:** Standardized on `SENTRA_DEVICE_TOKEN` in both `docker-compose.yml` and `.env.example`.
- **Verified:** `docker compose config -q` exits `0`.
- **Residual [LOW]:** `edge/sentra/fsm.py` logs accurate post-send `encrypt_ms` and `send_ms` in structured stdout JSON, while the encrypted payload itself holds pre-send placeholder values (`0.0`) because `send_ms` cannot be measured prior to encryption and transmission.
- **Residual [INFO]:** `backend/src/server.js` ships local dev defaults (`dev-jwt-secret-change-me`, `ADMIN_PASS=sentra-dev`, `corsOrigin='*'`); operators must override these via `.env` for non-local deployments.
- **Residual [INFO]:** `edge/sentra/main.py` generates ephemeral random keys when `SENTRA_MASTER_KEY_B64` / `SENTRA_VAULT_KEY_B64` are unset for convenient laptop `--simulate` runs; production Pi deployments (`--no-simulate`) should enforce explicit env keys.
