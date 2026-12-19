# SENTRA Demo Script (3-Minute + 60-Second Cut)

> Terminology check: always describe SENTRA as **"blind relay, end-to-end encrypted"**. Every quoted number comes verbatim from `docs/kpi_results.json` (`mode: "simulated_laptop"`, `dataset: "scripted_synthetic"`).

---

## Pre-Demo Checklist (2 minutes before going on stage)

1. Built dashboard exists at `dashboard/dist/` (`cd dashboard && npm run build`).
2. Blind-relay backend running with **no** `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` in env.
3. Dashboard open at `http://localhost:3000`, logged in, master key pasted into `sessionStorage`.
4. Edge running in `--simulate` mode (or real Pi hardware if connected) with `simpanel` / scenario command ready.
5. Terminal zoomed to projector-readable size for the tamper demo and `scripts/demo_all.py` backup.

---

## 3-Minute Live Demo Script

### `0:00–0:15` — Problem Statement
- **On screen:** Slide 1 → Slide 2 of `deck/SENTRA_R2.pptx`.
- **Voice-over:** "Entryway cameras today force a bad trade-off: stream unmasked corridor and neighbour video to someone else's cloud — burning roughly `4.77` MB per 20-second clip at 2 Mbps — or stay asleep and miss the parcel drop. SENTRA fixes both."

### `0:15–0:35` — 4-Layer Architecture Overview
- **On screen:** Slide 5 (Four-Layer System Architecture).
- **Voice-over:** "SENTRA is four isolated layers. Layers 1 and 2 — sensors, ring buffer, YOLOv8n ONNX vision, privacy masking, and encrypted vault — run locally on the Pi. Layer 3 is a **blind relay, end-to-end encrypted** Node.js server that holds zero decryption keys. Layer 4 decrypts solely inside the resident's browser using WebCrypto."

### `0:35–1:05` — Live `delivery` Event + Masked Snapshot
- **On screen:** Switch to dashboard timeline; trigger `delivery` scenario (`edge/.venv/Scripts/python.exe -m sentra.main --simulate --camera sim --scenario delivery --demo-person --once`).
- **Voice-over:** "A parcel arrives: PIR and radar coincide within 3 seconds and the ultrasonic floor distance drops. SENTRA freezes its 5-second RAM pre-roll so there is zero wake-up blind spot, classifies `package_delivery`, pixelates and blurs the full `person_box` plus the neighbour door mask, encrypts the clip locally, and pushes one `12.66` KB encrypted envelope to the dashboard."

### `1:05–1:25` — "What the Server Sees" Toggle (Blind-Relay Proof)
- **On screen:** Click **Show "What the Server Sees"** next to the `delivery` card.
- **Voice-over:** "On the left is what the resident sees after browser WebCrypto decryption. On the right is the exact SQLite row on the relay: `event_id`, `seq`, `size_bytes`, a random 96-bit `iv`, and base64 ciphertext `ct`. Zero categories, zero JPEG `FFD8FF` bytes — the backend literally crashes on startup if a master or vault key exists in its environment."

### `1:25–1:50` — Browser-Signed Buzzer Command + Replay Rejection
- **On screen:** Click **Buzzer (5s)** in Actuator Deterrent Controls; show `Last ACK (BUZZER_ON): accepted`. Then replay that exact signed command via `curl` or `scripts/demo_all.py`.
- **Voice-over:** "Commands are signed right inside the browser with a separate HKDF-derived `cmd_key`, a fresh 16-byte nonce, and epoch millisecond timestamp. Our edge verifies signature, `±30 s` freshness, nonce uniqueness, allowlist, and a 2-second rate limit — clamping buzzer duration to 10 seconds. The first command returns `accepted: true`; replaying the exact same payload is immediately rejected with `reason: replay`."

### `1:50–2:20` — `recompute-chain` Tamper + "Run Chain Check"
- **On screen:** Run `edge/tools/tamper_demo.py recompute-chain --db <vault.db> --seq 1 --category laundered_event`, then click **Run Chain Check** on the dashboard.
- **Voice-over:** "If an attacker steals the SD card, edits row 1, and even recomputes *every* SHA-256 hash downstream, the local database looks internally valid. Clicking **Run Chain Check** sends a signed `VERIFY_CHAIN` command; the edge compares against external anchors stored on the relay and returns `ANCHOR MISMATCH at seq 1` in `2.37` ms."

### `2:20–2:45` — Measured KPIs (`docs/kpi_results.json`)
- **On screen:** Slide 10 (`latency_breakdown.png` & `bandwidth_comparison.png`).
- **Voice-over:** "Honest numbers from `docs/kpi_results.json` on `simulated_laptop`: edge `processing_total` averages `81.756` ms (p95 `126.038` ms), bandwidth drops `99.9912%` vs raw 20-second clip equivalent (`140.62` MB → `12.66` KB), standby CPU is `2.92%` versus `1032.04%` always-on 5 FPS (multi-core `psutil` sum), UltraFace face audit reports `0/20` residual faces, and `10/10` ambiguous low-confidence frames were withheld."

### `2:45–3:00` — Close + Roadmap
- **On screen:** Slide 11 (Impact, Roadmap & Repository).
- **Voice-over:** "Today all `80` tests pass across Python, Node, and TypeScript with CI contract-drift gating. Next on our Roadmap: X25519 QR key pairing, a custom parcel detector, early-alert streaming, and re-running our benchmark suite on physical Raspberry Pi hardware. Happy to take your questions."

---

## 60-Second Lightning Cut

1. **`0:00–0:10`** — Pitch: "SENTRA is a **blind relay, end-to-end encrypted** entryway camera: raw video never leaves the Pi, and the server cannot see categories or snapshots."
2. **`0:10–0:25`** — Trigger `delivery`, show masked snapshot, click **"What the Server Sees"** (proving only `iv` + `ct` exist on the relay).
3. **`0:25–0:40`** — Click **Buzzer (5s)** (`accepted: true`) and **Run Chain Check** after `recompute-chain` (`ANCHOR MISMATCH at seq 1`).
4. **`0:40–1:00`** — Flash Slide 10: `81.756` ms mean processing, `12.66` KB envelope (`99.9912%` reduction vs raw `140.62` MB), `0/20` residual faces, `2.92%` standby CPU (`simulated_laptop`), `80` passing tests.

---

## Hardware-Failure Fallback Plan

If a GPIO sensor, camera ribbon, or Wi-Fi hotspot fails during judging:

1. **State it transparently** to the judges: *"Our physical rig hit a hardware hiccup — switching explicitly to `--simulate` mode running the exact same FSM, ONNX, masking, vault, crypto, and blind-relay stack."*
2. Launch the fully automated 10-step runner in one command:
   ```powershell
   edge\.venv\Scripts\python.exe scripts\demo_all.py
   ```
   (Verifies backend health, edge heartbeat, `delivery`, `night_visitor`, `loitering`, `pet_false_alarm`, signed `BUZZER_ON`, replay rejection, offline alert + outbox drain, and `recompute-chain` → `ANCHOR MISMATCH`, plus relay DB privacy check in ~25 s.)
3. Walk through the pre-generated `docs/figs/mask_example.png`, `docs/figs/latency_breakdown.png`, and `docs/figs/bandwidth_comparison.png` slides.
