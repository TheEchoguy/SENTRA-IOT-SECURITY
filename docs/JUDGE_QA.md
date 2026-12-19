# SENTRA Judge Q&A Sheet (25 Hard Questions)

> All figures match `docs/kpi_results.json` verbatim (`mode: "simulated_laptop"`, `dataset: "scripted_synthetic"`). Terminology: **"blind relay, end-to-end encrypted"**.

1. **How is the camera "low-power" if it buffers 5 seconds of pre-roll continuously?**
   We decouple capture from neural inference. In standby, only a lightweight 8 FPS JPEG ring buffer runs (no ONNX model executing). In our 15 s benchmark (`simulated_laptop`), standby uses `2.92%` CPU (`97.79` MB RSS) vs `1032.04%` CPU (`126.42` MB RSS, multi-core `psutil` sum) when running `PersonDetector` continuously at 5 FPS.

2. **How do you detect package delivery if COCO YOLOv8n has no `package` / `parcel` class?**
   We fuse two signals: YOLOv8n confirms a `person` (COCO class 0 only) while the HC-SR04 ultrasonic sensor measures a floor-zone distance drop of ≥ `15` cm below the median-of-10 baseline persisting ≥ `1.5` s. A custom fine-tuned parcel detection model is explicitly on our **Roadmap**.

3. **Why use a pre-shared master key in the MVP instead of public-key pairing?**
   To ship a fully audited, deterministic cross-language crypto stack (Python, Node, WebCrypto) within hackathon scope. The pre-shared 32-byte key is provisioned locally via `edge/tools/pair_qr.py` and held only in browser `sessionStorage`. X25519 ephemeral QR pairing and key rotation are on the **Roadmap**.

4. **What happens if someone steals the Raspberry Pi itself?**
   Stored raw MP4 clips are encrypted at rest with a separate edge-only key (`SENTRA_VAULT_KEY_B64`), and plaintext temp clips are zero-overwritten before unlink. While a running root compromise is an explicit non-goal in `docs/THREAT_MODEL.md`, stolen SD cards cannot reveal plaintext clips, and tampering is caught by external relay anchors.

5. **Why can't a compromised relay server spy on my alerts or photos?**
   It is a **blind relay, end-to-end encrypted** backend: `backend/src/server.js` aborts startup if `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` is present in `process.env`. SQLite stores only `iv`, `ct`, and routing AAD. Our scan found `0` JPEG `FFD8FF` bytes and `0` plaintext categories in both HTTP payloads and the relay DB.

6. **How do you prevent a compromised relay from spamming the buzzer?**
   Actuator commands are signed inside the browser with a separate HKDF-derived `cmd_key` (`HMAC-SHA256`), which the relay never possesses. The edge enforces 5 checks in order: `bad_sig`, `stale` (`±30 s`), `replay` (LRU-1000 nonce cache), `not_allowed` allowlist, and `rate_limited` (`≥ 2.0 s`), and clamps `BUZZER_ON` duration to `≤ 10` s.

7. **Why separate `enc_key` and `cmd_key` via HKDF?**
   Key separation (`HKDF-SHA256`, `salt="sentra-v1"`, `info="enc"` vs `"cmd"`) follows standard cryptographic hygiene so a compromise or misuse of one primitive (AES-256-GCM encryption vs HMAC-SHA256 command authentication) cannot cross-contaminate the other.

8. **What stops an attacker from editing the SD card's SQLite log *and* recomputing every SHA-256 hash?**
   `tamper_demo.py recompute-chain` proves an isolated local hash chain can indeed be rewritten to look valid internally. That is why every appended row enqueues `(seq, row_hash)` to external backend anchors (`POST /api/anchors`). When `VERIFY_CHAIN` runs, it detects `ANCHOR MISMATCH at seq 1` in `2.37` ms.

9. **What if the attacker deletes the last rows from the SD card to hide a break-in?**
   The external relay anchor tip `seq` will be strictly ahead of the edge vault's tip `seq`. `verify_chain.py` returns `MISSING rows` in `1.975` ms (`delete-last-rows` benchmark).

10. **What if the attacker flips a single byte inside an encrypted clip file on disk?**
    Each row stores `clip_sha256` of the **stored encrypted** `.mp4.enc` file. Re-hashing during verification catches the mismatch immediately and returns `BROKEN at seq 1` in `1.244` ms (`edit-clip` benchmark).

11. **RCWL-0516 microwave radar detects motion through walls — won't it spam false alarms?**
    Yes, alone it can trigger on indoor movement or hallways. We mitigate this three ways: (1) requiring PIR coincidence within `3.0` s (`pir+radar`), (2) bottom-centre polygon zone gating in `zones.py`, and (3) hardware foil shielding + **100 µF + 0.1 µF** decoupling caps on VCC/GND (`docs/WIRING.md`). In our 100-event alternating single-sensor noise test, `90.0%` were suppressed (`10/100` emitted).

12. **Why wait 15 seconds post-trigger if you want fast alerts?**
    The 15 s post-trigger window is a *capture policy* so the vaulted evidence clip shows the complete interaction (5 s approach + 15 s event). The actual edge *processing latency* once the session freezes is only `81.756` ms mean (`p50: 72.744` ms, `p95: 126.038` ms). Streaming an early metadata alert before post-roll completes is explicitly on our **Roadmap**.

13. **What if the face detector misses a side-profile or low-light face?**
    In our default `person_box` mode we do **not** rely on face detection alone — we pixelate and blur the entire YOLO person bounding box (kernel scaled to box size) plus solid-fill static corridor polygons. In `face_plus_head` mode, if YuNet finds zero faces inside a person box, it falls back to blurring the top 30% head region.

14. **How did you independently verify your privacy masking actually removes faces?**
    `edge/sentra/privacy.py` uses **YuNet** (`cv2.FaceDetectorYN`), while `bench/audit_faces.py` runs a completely independent neural architecture (**UltraFace RFB-320** via `onnxruntime`). Across all 20 masked benchmark snapshots, UltraFace reported `0/20` residual faces (`compliant: true`).

15. **What happens when person detection confidence is borderline or uncertain?**
    Any person detection in the ambiguous `[0.25, 0.50)` confidence band triggers our fail-safe: `snapshot_withheld = True` and `snapshot_jpeg_b64 = None` — no image leaves the edge at all. In our 10-case withholding test, `10/10` (`100.0%`) were withheld correctly.

16. **Your rule engine precision/recall is `1.0` — isn't that suspicious?**
    We are completely transparent about it: `docs/kpi_results.json` explicitly tags `"dataset": "scripted_synthetic"` (60 deterministic unit-level rule cases: 10 pos + 10 neg per category). It validates the rule logic (midnight wrap, zone gating, priority order, flicker rejection), **not** real-world outdoor camera accuracy. Collecting a real labeled entryway video dataset is on our **Roadmap**.

17. **Why build SENTRA instead of deploying Frigate NVR + Home Assistant?**
    Frigate + Home Assistant are great local NVR tools, but they are heavy general-purpose platforms that require LAN/VPN exposure, separate reverse proxies, and don't ship a browser-side WebCrypto blind relay, dual-physics wake (PIR+radar+ultrasonic), fail-safe snapshot withholding, or backend-anchored hash chains out of the box.

18. **How much does the hardware BOM cost and what about scaling to multiple doors?**
    The prototype uses commodity off-the-shelf components: Raspberry Pi, camera module, HC-SR501 PIR, RCWL-0516 radar, MC-38 reed switch, HC-SR04 ultrasonic + 1 kΩ/2 kΩ divider, buzzer, and LED. Each door runs as an independent `device_id` pushing to the same blind-relay backend, which tracks devices, heartbeats, anchors, and alerts per `device_id`.

19. **How does SENTRA align with India's DPDP Act (2023) / data-minimisation principles?**
    Purpose limitation and data minimisation are architectural rather than policy promises: neighbour doors are permanently blacked out on-device, raw video never leaves the entryway, only masked ≤480 px snapshots (or `null` when uncertain) are encrypted and relayed, and the relay cannot decrypt user data. *(This is technical alignment, not formal legal certification.)*

20. **What happens if Wi-Fi or the backend goes down during an intrusion?**
    Events are written to a persistent SQLite `outbox` table (`edge/sentra/transport.py`) and anchors to `anchor_queue`. The sender retries with exponential backoff capped at 60 s and marks `sent` on HTTP `200`/`201` (idempotent on `event_id`). Meanwhile, the backend offline monitor marks the device `offline` after 30 s and alerts the dashboard (`Step 09` of `scripts/demo_all.py`).

21. **What if the browser or Pi clock drifts?**
    The `±30 s` freshness window on signed commands requires NTP clock synchronization between client and edge. Without NTP, valid commands could be rejected with `reason: stale` — documented explicitly in `README.md` Known Limitations.

22. **Does encryption add noticeable latency or overhead?**
    No. Across 100 runs (`bonus_kpi8_crypto_ms`), AES-256-GCM averages `0.031` ms encrypt / `0.027` ms decrypt, and HMAC-SHA256 averages `0.007` ms sign / `0.005` ms verify. Total end-to-end `encrypt` stage including JSON serialization averaged `0.231` ms.

23. **How do you prevent contract drift between Python, Node.js, and TypeScript?**
    All three stacks consume the single `contracts/test_vectors.json` generated by `edge/tools/gen_test_vectors.py` and the schemas in `contracts/*.schema.json`. Our GitHub Actions `contract-drift` job regenerates the vectors, asserts zero `git diff`, and runs the crypto tests in all three languages.

24. **How much bandwidth does SENTRA actually save?**
    Our mean encrypted envelope (including base64 masked snapshot) is `12.66` KB (`12962.5` B). Compared against a raw 20 s 640×480 BGR equivalent (`140.62` MB), that is a `99.9912%` reduction; compared against an assumed 2 Mbps continuous 1080p stream (`4.77` MB per 20 s), it is a `99.7407%` reduction.

25. **What is genuinely working today vs. simulated or still on the Roadmap?**
    **Working today (80 passing tests: 50 edge, 17 backend, 13 dashboard):** full Python edge runtime (both lazy `gpiozero` Pi HAL and `--simulate` laptop mode), YOLOv8n ONNX, YuNet masking + UltraFace audit, encrypted vault + hash chain + external anchors, blind-relay backend, React WebCrypto dashboard, `scripts/demo_all.py` (10/10 passing), CI, and `deck/SENTRA_R2.pptx`. **Simulated / Roadmap:** benchmarks ran on `simulated_laptop`, rule eval used `scripted_synthetic` (60 cases), and X25519 pairing, custom parcel model, early-alert streaming, and physical Pi re-benchmarking are Roadmap.
