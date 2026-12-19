# SENTRA Independent QA & Security Review Summary

## Environment & Run Window
- **OS:** `Windows-11-10.0.26300-SP0`
- **CPU:** `Intel64 Family 6 Model 170 Stepping 4, GenuineIntel` (18 logical cores)
- **Python / Node:** See `review/evidence/environment.txt` (latency numbers are **NOT** Raspberry Pi numbers)
- **Start / End:** `2026-12-19T13:48:33.9691901+05:30` → `2026-12-19T08:27:25Z`
- **Total tests recorded:** `166`

## Totals
- **PASS:** 125 | **FAIL:** 16 | **BLOCKED:** 18 | **SKIP:** 7

| Phase | PASS | FAIL | BLOCKED | SKIP |
|-------|------|------|---------|------|
| S0 | 4 | 0 | 1 | 0 |
| B | 5 | 1 | 1 | 2 |
| U | 4 | 0 | 2 | 0 |
| M | 10 | 3 | 0 | 0 |
| C | 10 | 1 | 0 | 0 |
| E | 17 | 0 | 0 | 0 |
| X | 21 | 2 | 0 | 0 |
| T | 10 | 1 | 0 | 0 |
| R | 6 | 3 | 0 | 4 |
| P | 11 | 0 | 0 | 0 |
| D | 4 | 0 | 12 | 0 |
| K | 8 | 1 | 0 | 1 |
| J | 3 | 2 | 2 | 0 |
| A | 2 | 2 | 0 | 0 |
| Q | 10 | 0 | 0 | 0 |

## Every FAIL Item

| ID | Description | Actual | Evidence |
|----|-------------|--------|----------|
| B-6 | Secret scan across working tree | hits=1, .env_exists=False, .env_ignored=True | `review/logs/B-6.log` |
| M-1 | Crypto: fixed constant IV | SURVIVED (all tests passed!) | `review/logs/M-1.log` |
| M-7 | Hash chain: omit prev_hash from row_hash | SURVIVED (all tests passed!) | `review/logs/M-7.log` |
| C-9 | Empty, 1MB, unicode/emoji, null/withheld round-trip | all_ok=False | `review/logs/C-9.log` |
| M-12 | Backend: store plaintext category on POST /api/events | SURVIVED (all tests passed!) | `review/logs/M-12.log` |
| X-14 | Login brute force (50 bad passwords) | 429_count=0, unique_codes=[401] | `review/logs/X-14.log` |
| X-15 | Malformed JSON, missing fields, 6MB body | bad_json=400, missing=400, 6mb=413, stack_leak=True | `review/logs/X-15.log` |
| T-8 | Relay unreachable during verification | anchors=None -> 'OK'; unreachable -> EXCEPTION(ConnectionError): HTTPConnectionPool(host='127.0.0.1', port=1): Max retri | `review/logs/T-8.log` |
| R-9 | Exception inside analysis worker recovers FSM to IDLE | has_try_except=False | `review/logs/R-9.log` |
| R-10 | Graceful SIGTERM handler | KeyboardInterrupt only; SIGTERM_handler=False | `review/logs/R-10.log` |
| R-11 | Retention cleanup (80 clips -> keep 50) vs verify_chain | removed=30, verify_after_cleanup=BROKEN at seq 1 | `review/logs/R-11.log` |
| K-2 | Payload timings_ms vs edge logs (<10% mismatch) | MISMATCH: encrypt_ms & send_ms are 0.0 inside encrypted payload | `review/logs/K-2.log` |
| J-2 | Docker compose build path inspection | compose_rc=0, backend_df=True, edge_df=True, edge_df_fetches_model=False | `review/logs/J-2.log` |
| J-5 | Bundled samples & models exist in clean clone (<100 MB) | samples=[], models_gitignored=True, local_onnx_mb=13.68 | `review/logs/J-5.log` |
| A-2 | Verify 12 core security/privacy claims | SUPPORTED=9, PARTIAL=4, CONTRADICTED=2 | `review/logs/A-2.log` |
| A-4 | Architecture docs vs actual code path divergences | 6 divergences found | `review/logs/A-4.log` |

## Every BLOCKED Item

| ID | Reason | Evidence |
|----|--------|----------|
| S0-1 | No .git directory present | `review/logs/S0-1.log` |
| B-1 | BLOCKED: make not installed on Windows | `review/logs/B-1.log` |
| U-1 | rc=0; pytest-cov not installed (all tests ran without cov) | `review/logs/U-1.log` |
| U-3 | BLOCKED: @vitest/coverage-v8 not installed | `review/logs/U-3.log` |
| J-1 | BLOCKED: workspace has no .git directory to clone from | `review/logs/J-1.log` |
| J-6 | BLOCKED: make not installed on Windows | `review/logs/J-6.log` |
| D-1 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-1.log` |
| D-2 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-2.log` |
| D-3 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-3.log` |
| D-4 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-4.log` |
| D-5 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-5.log` |
| D-6 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-6.log` |
| D-7 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-7.log` |
| D-8 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-8.log` |
| D-9 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-9.log` |
| D-10 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-10.log` |
| D-14 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-14.log` |
| D-16 | BLOCKED: Playwright / Chromium not pre-installed in this environment | `review/logs/D-16.log` |

## Mutation Survivors (Phase 3)

- **M-1**: Crypto: fixed constant IV (`review/logs/M-1.log`)
- **M-7**: Hash chain: omit prev_hash from row_hash (`review/logs/M-7.log`)
- **M-12**: Backend: store plaintext category on POST /api/events (`review/logs/M-12.log`)

## Claims Audit Highlights (Phase 13)
- See `review/evidence/claims_audit.md` for full table.
- **CONTRADICTED:** Retention cleanup (`edge/sentra/vault.py:280`) unlinks `.enc` clips causing `verify_chain()` to fail with `BROKEN at seq 1` (R-11); `edge/sentra/fsm.py:249-260` writes `encrypt_ms=0.0` / `send_ms=0.0` inside the encrypted payload (K-2).

## Top 10 Risks Observed (Ranked)
1. `edge/sentra/vault.py:280` — `cleanup_old_clips()` deletes `.enc` files referenced by `events_log`, breaking `verify_chain()` (R-11).
2. `backend/src/routes/auth.js:18` — `POST /api/auth/login` has no rate limiter against brute force (X-14).
3. `edge/sentra/main.py:216` — Hardcodes `pre_s=1.0` instead of the documented `5 s` RAM pre-roll (A-4).
4. `edge/Dockerfile:1-9` — Does not fetch/bundle ONNX models while `edge/models/*.onnx` is gitignored (J-2, J-5).
5. `edge/tools/verify_chain.py:66-135` — Returns bare `OK` when `anchors=None` and crashes on unreachable `backend_url` (T-8).
6. `edge/sentra/fsm.py:249-260` — Payload `timings_ms.encrypt`/`send` are `0.0` placeholders vs real stdout logs (K-2).
7. `edge/sentra/transport.py:278` — Logs raw `nonce` verbatim (1 MB nonce causes 1 MB log line DoS) (X-9).
8. `edge/sentra/fsm.py:130-260` — No `try/except` in `process_trigger()`; unhandled worker error stalls FSM outside `IDLE` (R-9).
9. `edge/sentra/main.py:240-255` — Catches `KeyboardInterrupt` only; no `signal.SIGTERM` handler (R-10).
10. `bench/audit_faces.py` & `samples/` — No real human photos in repo; unmasked synthetic cartoon scored `0` faces (P-6).

## Surprising / Suspicious Items
- `edge/sentra/main.py:184` `--demo-person` bypasses real YOLOv8n inference for synthetic demos.
- `edge/sentra/main.py:42` missing `--config` silently returns `{}` and exits `0` (R-8).
- `backend/src/server.js:65` disables Helmet CSP and defaults `CORS_ORIGIN` to `*` (X-20).
- `edge/sentra/vault.py:135` does not set restrictive ACL/chmod on created vault files (B-9).

## What Was NOT Tested & Why
- Live Playwright browser E2E (`D-1..D-10`, `D-14`, `D-16`): Playwright/Chromium not pre-installed.
- POSIX `SIGKILL` / `SIGSTOP` / `tmpfs` (`R-2..R-4`, `R-13`): Windows host.
- `git log` / `git worktree` (`S0-1`, `J-1`): Workspace has no `.git` directory.
- `make setup` / `make test` (`B-1`, `J-6`): `make` not installed on Windows.
- Edge `pytest-cov`, dashboard `@vitest/coverage-v8`, `pip-audit`, `ruff`/`mypy`: not installed.
- 10-min soak (`K-5`): skipped for turn wall-clock budget (120s bounded RSS checked in K-4).

