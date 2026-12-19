# SENTRA Status Tracker

Every feature is labeled **Implemented** or **Roadmap**.

| Feature | Status | Notes |
|---------|--------|-------|
| Contract schemas & deterministic test vectors (P1) | Implemented | `envelope`, `payload`, `command` JSON schemas + `contracts/test_vectors.json` + `contracts/API.md` |
| Cross-language crypto (Python / Node / WebCrypto) (P1) | Implemented | HKDF-SHA256, AES-256-GCM + AAD, HMAC-SHA256 verified identically across all 3 stacks |
| Edge multi-sensor fusion, GPIO/Sim HAL & simpanel (P2) | Implemented | `SensorFusion`, lazy `gpiozero` `GpioHardware`, `SimHardware`, Flask `simpanel` on `:7070` |
| Edge camera backends, ring buffer & session recorder (P3) | Implemented | `PiCamera`/`OpenCV`/`VideoFile`/`Simulated` sources, `RingBufferRecorder`, MP4 writer, `psutil` idle stats |
| Edge local vision, zones & rule engine (P4) | Implemented | Dynamic `yolov8n.onnx` via `onnxruntime` CPU, pure-NumPy decode/NMS (class 0 only), polygon zones, 3 priority rules |
| Edge privacy masking & independent face audit (P5) | Implemented | YuNet (`cv2.FaceDetectorYN`), `person_box` + `face_plus_head` fallback, static masks, low-conf withholding, UltraFace `bench/audit_faces.py` |
| Edge encrypted vault, hash chain, anchors & verifier (P6) | Implemented | AES-256-GCM clip vault, zero-overwrite delete, SQLite `events_log` + `anchor_queue`, `verify_chain.py`, `tamper_demo.py` |
| Edge transport, outbox, heartbeat & command listener (P7) | Implemented | SQLite outbox + exponential backoff, anchor shipper, 10s heartbeat, Socket.io `/device` + 5-step command checks |
| Edge orchestrator FSM, scenarios, metrics & pairing QR (P8) | Implemented | Threaded `EdgeFSM`, `main.py` CLI, `metrics.py` JSON logger, 6 YAML scenarios, `pair_qr.py` ASCII QR |
| Blind-relay backend (Express/Socket.io/SQLite) (P9) | Implemented | Key-free startup guard, `better-sqlite3` 5 tables, JWT/device auth, Ajv schemas, `/device` & `/dash` sockets, offline monitor |
| Resident dashboard (React/TS/Tailwind/Web Crypto) (P10) | Implemented | Login, `sessionStorage` master key, live timeline, “What the Server Sees” toggle, health/chain check, signed actuators, KPI summary |
| End-to-end 10-step integration & security demo (P11) | Implemented | `scripts/demo_all.py`, `scripts/demo_all.sh`, `docs/DEMO_RUNBOOK.md`, `docs/PRIVACY_PROOF.md` |
| KPI benchmark suite & charts (P12) | Implemented | `bench/{run_kpis,idle_cpu,plots}.py`, 60-case `bench/labels.csv`, `docs/kpi_results.json`, `docs/KPI.md`, 3× 300 DPI charts |
| CI workflow & contract-drift gate (P13) | Implemented | 4 GitHub Actions jobs: `edge-tests` (50 passed), `backend-tests` (17 passed), `dashboard-tests` (13 passed + build), `contract-drift` |
| README & technical documentation (P14) | Implemented | `README.md`, `docs/{ARCHITECTURE,THREAT_MODEL,WIRING,STATUS}.md` aligned with `docs/kpi_results.json` |
| X25519 asymmetric pairing & key rotation | Roadmap | Upgrade from pre-shared master key MVP |
| Custom fine-tuned parcel detection model | Roadmap | Complement COCO class-0 `person` + ultrasonic drop trigger |
| Early-alert streaming before post-roll completes | Roadmap | Emit initial metadata before final MP4 clip seals |
| Physical Raspberry Pi benchmark re-run | Roadmap | Re-run `bench/run_kpis.py` on Pi hardware with real video clips |
| Presentation deck builder (`deck/build_deck.py`) (P15) | Implemented | Generates 11-slide widescreen `deck/SENTRA_R2.pptx` dynamically from `docs/kpi_results.json` & `docs/figs/` |
| Demo script & Judge Q&A sheet (P16–P17) | Implemented | 3-min + 60s `docs/DEMO_SCRIPT.md` and 25-item `docs/JUDGE_QA.md` backed by `docs/kpi_results.json` |
| Final red-team audit & fixes (P18) | Implemented | `docs/AUDIT.md` (0 critical, 4 high + 2 medium fixed, 4 low/info documented) |
