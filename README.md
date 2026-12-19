# SENTRA — Privacy-First Intelligent Entryway Security System

> **Blind relay, end-to-end encrypted** entryway security for Samsung Innovation Campus IoT Hackathon (Problem 1): multi-sensor wake, local ONNX vision, on-device privacy masking, tamper-evident hash-chained vault, and browser-side WebCrypto decryption.

![CI](https://img.shields.io/badge/CI-placeholder--github--actions-emerald) **Tests:** `80 passing tests: 50 edge, 17 backend, 13 dashboard` · **License:** [MIT](LICENSE)

---

## Run It in 3 Commands

*(Clean checkout note: ONNX models are gitignored — run `python edge/models/get_models.py` once before running vision locally.)*

```bash
# 1. Start the blind-relay backend (serves the built React dashboard at "/")
docker compose up --build

# 2. Run the edge node in simulate mode (use Python directly on Windows)
make sim SCENARIO=delivery
# Windows PowerShell equivalent:
# edge\.venv\Scripts\python.exe -m sentra.main --simulate --camera sim --scenario delivery --demo-person --once

# 3. Generate a pairing master key (paste into the dashboard key bar at http://localhost:3000)
edge/.venv/Scripts/python.exe edge/tools/pair_qr.py
```

Or run the full 10-step automated end-to-end security & integration demo with zero manual steps:

```bash
edge/.venv/Scripts/python.exe scripts/demo_all.py
```

---

## Features: Implemented vs. Roadmap

| Feature | Status | Details |
|---------|--------|---------|
| Contracts, JSON schemas & cross-language crypto | **Implemented** | `envelope`, `payload`, `command` schemas + deterministic `test_vectors.json` verified in Python, Node, and TypeScript WebCrypto |
| Multi-sensor fusion (`pir+radar`, `door`, `ultrasonic`) | **Implemented** | Coincidence window, instant door bypass, median-of-10 ultrasonic drop + persistence, cooldown, JSONL raw edge log |
| Camera backends, ring buffer & session recorder | **Implemented** | `PiCamera`/`OpenCV`/`VideoFile`/`Simulated` sources, thread-safe JPEG ring buffer, `mp4v` session writer, `psutil` idle stats |
| Local ONNX vision & rule engine | **Implemented** | Dynamic `yolov8n.onnx` (`CPUExecutionProvider`), pure-NumPy decode/NMS (COCO class 0 only), polygon zones, 3 priority rules |
| Privacy masking & independent face audit | **Implemented** | `person_box` + `face_plus_head` fail-safe, static corridor masks, low-conf `[0.25, 0.50)` withholding, UltraFace `audit_faces.py` |
| Encrypted vault, hash chain & external anchors | **Implemented** | AES-256-GCM clips at rest, zero-overwrite delete, SQLite `events_log` + `anchor_queue`, `verify_chain.py`, `tamper_demo.py` |
| Transport, SQLite outbox & Socket.io commands | **Implemented** | Idempotent outbox with exponential backoff, 10s heartbeat, `/device` listener with 5-step command verification |
| Threaded FSM orchestrator, scenarios & pairing QR | **Implemented** | `EdgeFSM`, `main.py` CLI, structured JSON stage logs, 6 YAML scenarios, `pair_qr.py` ASCII QR |
| Blind-relay backend (Express / Socket.io / SQLite) | **Implemented** | Key-free startup guard, `better-sqlite3` 5 tables, JWT/device auth, Ajv schemas, offline monitor |
| Resident dashboard (React / TS strict / Tailwind) | **Implemented** | Login, `sessionStorage` key bar, live timeline, “What the Server Sees” toggle, chain check, signed actuators, KPI summary |
| End-to-end 10-step demo & KPI benchmark suite | **Implemented** | `scripts/demo_all.py`, `bench/run_kpis.py`, `bench/plots.py`, `docs/kpi_results.json`, 300 DPI charts |
| CI workflow & contract-drift gate | **Implemented** | 4 GitHub Actions jobs (`edge-tests`, `backend-tests`, `dashboard-tests`, `contract-drift`) |
| X25519 ephemeral key pairing / key rotation | **Roadmap** | Replace pre-shared master key MVP with asymmetric QR handshake |
| Custom fine-tuned parcel / doorstep object model | **Roadmap** | Augment COCO class-0 `person` + ultrasonic fusion with trained parcel class |
| Early-alert streaming before post-roll completes | **Roadmap** | Emit initial alert packet on first confirmed detection before clip finalisation |
| Full Raspberry Pi 4/5 hardware benchmark re-run | **Roadmap** | Re-run `bench/run_kpis.py` on physical Pi hardware with real clips |
| Presentation deck builder (`deck/build_deck.py`) | **Implemented** | Automated 11-slide `deck/SENTRA_R2.pptx` generated from `docs/kpi_results.json` & `docs/figs/` |

---

## KPI Results (`docs/kpi_results.json`)

> **Honest measurement notice:** All figures below come verbatim from [docs/kpi_results.json](docs/kpi_results.json), measured with `mode: "simulated_laptop"` (`Windows-11-10.0.26300-SP0`, `Intel64 Family 6 Model 170 Stepping 4, GenuineIntel`, Python `3.12.10`, ONNX `320x320`). Detection precision/recall used `dataset: "scripted_synthetic"` (60 cases). *Causality note:* inside the encrypted payload, `timings_ms.encrypt` and `timings_ms.send` are `0.0` (exact post-send timings are emitted in structured stdout JSON logs).

| KPI | Measured Value |
|-----|----------------|
| **Edge Latency — `infer`** (20 runs) | mean `19.417` ms · p50 `16.655` ms · p95 `38.606` ms · max `44.277` ms |
| **Edge Latency — `mask`** (20 runs) | mean `33.073` ms · p50 `32.527` ms · p95 `39.064` ms · max `45.934` ms |
| **Edge Latency — `store`** (20 runs) | mean `11.492` ms · p50 `9.027` ms · p95 `18.63` ms · max `42.839` ms |
| **Edge Latency — `encrypt`** (20 runs) | mean `0.231` ms · p50 `0.222` ms · p95 `0.272` ms · max `0.282` ms |
| **Edge Latency — `send`** (20 runs) | mean `14.082` ms · p50 `9.231` ms · p95 `34.835` ms · max `36.153` ms |
| **Edge Latency — `processing_total`** (20 runs) | mean `81.756` ms · p50 `72.744` ms · p95 `126.038` ms · max `126.705` ms |
| **Privacy — Independent Face Audit** (UltraFace RFB-320) | `0/20` residual faces (`compliant: true`) |
| **Privacy — Low-Conf `[0.25, 0.50)` Withholding** | `10/10` (`100.0%`) |
| **Privacy — Relay DB & HTTP Leaks** | `0` JPEG `FFD8FF` leaks · `0` plaintext category leaks |
| **Rules — `package_delivery`** (`scripted_synthetic`) | Precision `1.0` · Recall `1.0` · F1 `1.0` (TP `10`, FP `0`, TN `10`, FN `0`) |
| **Rules — `night_presence`** (`scripted_synthetic`) | Precision `1.0` · Recall `1.0` · F1 `1.0` (TP `10`, FP `0`, TN `10`, FN `0`) |
| **Rules — `doorstep_loitering`** (`scripted_synthetic`) | Precision `1.0` · Recall `1.0` · F1 `1.0` (TP `10`, FP `0`, TN `10`, FN `0`) |
| **Bandwidth — Mean Encrypted Envelope** | `12.66` KB (`12962.5` B) |
| **Bandwidth — vs Raw 20s 640×480 BGR Clip Equiv** | `140.62` MB → **`99.9912%`** reduction |
| **Bandwidth — vs 1080p 2 Mbps Stream (20s, assumption)** | `4.77` MB → **`99.7407%`** reduction |
| **Idle Cost — Standby Ring Buffer (15s)** | CPU mean `2.92%` (max `7.8%`) · RSS mean `97.79` MB (max `97.85` MB) |
| **Idle Cost — Always-On 5 FPS Detector (15s)** | CPU mean `1032.04%` (max `1084.4%`, multi-core sum) · RSS mean `126.42` MB (max `126.46` MB) |
| **False-Alarm Suppression** (100 single-sensor noise events) | `10` false triggers emitted → **`90.0%`** suppression (`fused_pir_plus_radar_triggered: true`) |
| **Tamper Verify Latency** (`edit-row` / `delete-last-rows` / `edit-clip` / `recompute-chain`) | `1.98` ms / `1.975` ms / `1.244` ms / `2.37` ms |
| **Crypto Overhead (100 runs)** | AES-GCM enc `0.031` ms / dec `0.027` ms · HMAC sign `0.007` ms / verify `0.005` ms |

### Charts

![Latency Breakdown](docs/figs/latency_breakdown.png)
![Bandwidth Comparison](docs/figs/bandwidth_comparison.png)
![Idle vs Always-On](docs/figs/idle_vs_always_on.png)
![Privacy Mask Example](docs/figs/mask_example.png)

---

## Security Model (10 Lines)

1. SENTRA uses a **blind relay, end-to-end encrypted** architecture — raw video never leaves the edge node.
2. The relay backend **cannot see event categories, detections, or snapshots**; it stores only `v`, `event_id`, `device_id`, `created_at`, `seq`, `iv`, `ct`, `size_bytes`, and hash-chain anchors.
3. Startup self-check in `backend/src/server.js` immediately throws if `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` is present in `process.env`.
4. Separate symmetric keys are derived from a 32-byte master key via HKDF-SHA256 (`salt="sentra-v1"`, `info="enc"` for AES-256-GCM envelopes, `info="cmd"` for HMAC-SHA256 commands).
5. Every envelope uses a fresh random 96-bit IV and binds `{v}|{event_id}|{device_id}|{created_at}|{seq}` as AES-256-GCM AAD.
6. The dashboard stores `SENTRA_MASTER_KEY_B64` in `sessionStorage` only and performs all decryption and command signing inside the browser via WebCrypto.
7. Edge command validation strictly enforces `bad_sig`, `stale` (±30 s), `replay` (LRU-1000 nonce cache), `not_allowed` allowlist, and `rate_limited` (≥2 s), clamping buzzer duration to ≤10 s.
8. Stored raw MP4 clips are encrypted at rest with a separate edge-only key (`SENTRA_VAULT_KEY_B64`) and the plaintext temp file is zero-overwritten before deletion.
9. A SHA-256 hash chain links every vault row and encrypted clip digest; external anchors on the relay detect full chain recomputation (`ANCHOR MISMATCH at seq N`).
10. MVP uses a pre-shared master key provisioned via `pair_qr.py`; X25519 asymmetric pairing and key rotation are on the Roadmap.

---

## Hardware BOM & GPIO Wiring Summary

Full diagram and pin notes are in [docs/WIRING.md](docs/WIRING.md).

| Component | BCM Pin | Notes |
|-----------|---------|-------|
| PIR motion sensor (`OUT`) | `GPIO17` | Digital input |
| RCWL-0516 microwave radar (`OUT`) | `GPIO27` | Add **100 µF + 0.1 µF** decoupling caps across VCC/GND |
| MC-38 magnetic reed switch | `GPIO22` | Internal pull-up (`pull_up=True`); open = HIGH |
| HC-SR04 ultrasonic (`TRIG`) | `GPIO23` | 3.3 V trigger output |
| HC-SR04 ultrasonic (`ECHO`) | `GPIO24` | **1 kΩ / 2 kΩ voltage divider** (5 V → 3.3 V) |
| Active buzzer | `GPIO18` | Software-clamped to ≤10 s per command |
| Status / deterrent LED | `GPIO25` | Current-limiting resistor in series |

---

## Known Limitations

- **RCWL-0516 through-wall sensitivity:** Microwave radar can detect movement behind thin walls/doors; mitigated by PIR coincidence fusion (`3.0 s` window) and bottom-centre zone polygon gating.
- **Pre-shared key MVP:** Master key provisioning relies on manual copy/QR (`pair_qr.py`) stored in `sessionStorage`; X25519 pairing and rotation are Roadmap.
- **NTP clock sync required:** The `±30 s` replay/freshness window on signed commands requires reasonably synced system clocks between browser and edge.
- **Synthetic/small evaluation dataset:** Latency and idle benchmarks were run on `simulated_laptop`, and rule precision/recall used `60` scripted synthetic cases (`bench/labels.csv`); Raspberry Pi hardware measurements and real entryway video datasets are Roadmap.

---

## Repository Map

- `contracts/` — JSON schemas (`envelope`, `payload`, `command`), `test_vectors.json`, `API.md`
- `edge/` — Python 3.12 edge node (`sentra/`, `hw/`, `vision/`, `tools/`, `scenarios/`, `models/`, `tests/`)
- `backend/` — Node 20 ESM blind-relay server (`src/`, `routes/`, `tests/`, `Dockerfile`)
- `dashboard/` — React + Vite + TypeScript strict + Tailwind + WebCrypto dashboard (`src/`, `tests/`)
- `bench/` — `run_kpis.py`, `idle_cpu.py`, `audit_faces.py`, `plots.py`, `labels.csv`
- `scripts/` — `demo_all.py`, `demo_all.sh`
- `docs/` — [ARCHITECTURE.md](docs/ARCHITECTURE.md), [THREAT_MODEL.md](docs/THREAT_MODEL.md), [WIRING.md](docs/WIRING.md), [KPI.md](docs/KPI.md), [STATUS.md](docs/STATUS.md), [DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md), [PRIVACY_PROOF.md](docs/PRIVACY_PROOF.md), [JUDGE_QA.md](docs/JUDGE_QA.md)

## License

Released under the [MIT License](LICENSE).
