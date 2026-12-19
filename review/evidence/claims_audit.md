# Phase 13 Claims Audit

| Claim | Code Reference | Test Evidence | Verdict |
|-------|----------------|---------------|---------|
| Raw video never leaves the Pi | `edge/sentra/vault.py:89-121, edge/sentra/fsm.py:167-215` | P-1, P-2, P-3, P-11 | **SUPPORTED** |
| Relay never sees plaintext categories, images or keys | `backend/src/server.js:27-37, backend/src/routes/events.js:12-43` | P-1, P-2, P-10, X-21 | **SUPPORTED** |
| Fresh random 96-bit IV per message | `edge/sentra/crypto.py:72, edge/sentra/vault.py:100` | C-8 (10,000 unique IVs, 0 collisions) | **SUPPORTED** |
| Commands signed in browser & verified on edge (30s + replay) | `dashboard/src/lib/crypto.ts:127-130, edge/sentra/transport.py:349-388` | C-3, C-4, X-1..X-9 | **SUPPORTED** |
| Hash chain covers stored clip & anchored to relay | `edge/sentra/vault.py:181-241, edge/tools/verify_chain.py:52-135` | T-1..T-7, T-11 | **PARTIAL — offline fallback in transport.py:315-319 & verify_chain bare 'OK' without anchors (T-8); retention cleanup breaks verify_chain (R-11)** |
| Pre-trigger buffer provides ~5s before trigger | `edge/sentra/buffer.py:42-56, edge/sentra/main.py:216` | E-15 (5s+15s OK in class), NOTE: main.py defaults pre_s=1.0 | **PARTIAL — RingBufferRecorder supports pre_s=5.0, but main.py hardcodes pre_s=1.0!** |
| AI inference does not run while idle | `edge/sentra/buffer.py:104-116, edge/sentra/fsm.py:113-163` | E-16 (0 calls in 60s), K-4 | **SUPPORTED** |
| Low-confidence snapshots are withheld | `edge/sentra/privacy.py:218-256` | P-7 (0.30/0.45 withheld) | **PARTIAL — PersonDetector conf_threshold=0.35 filters 0.25-0.34 before privacy.py runs** |
| Heartbeat offline detection within ~30s | `backend/src/monitor.js:5-31` | R-5 (real 30s timeout) | **SUPPORTED** |
| Store-and-forward with no duplicates | `edge/sentra/transport.py:47-120, backend/src/routes/events.js:21-42` | R-1, R-12, X-17 | **SUPPORTED** |
| Face masking leaves 0 residual faces | `edge/sentra/privacy.py:149-206, bench/audit_faces.py:49-125` | P-5, P-6 (0/20 synthetic; unmasked cartoon also 0) | **PARTIAL — person_box blurs heavily (Laplacian drop verified), but UltraFace audit ran only on synthetic cartoons, no real human faces** |
| All README/deck numbers trace to docs/kpi_results.json | `deck/build_deck.py:149-158, README.md:59-83` | P14/P15 check | **SUPPORTED** |
| Buzzer/LED commands return live ack & work end-to-end | `edge/sentra/transport.py:280-305, backend/src/sockets.js:35-44` | X-1, X-6, demo_all.py Step 07 | **SUPPORTED** |
| Retention cleanup preserves chain integrity | `edge/sentra/vault.py:280-292` | R-11 | **CONTRADICTED — deleting old .enc clips causes verify_chain() to report BROKEN at seq 1** |
| Encrypted payload carries accurate timings_ms | `edge/sentra/fsm.py:249-260` | K-2 | **CONTRADICTED — encrypt_ms & send_ms are hardcoded 0.0 inside encrypted payload (real timings in stdout logs only)** |
