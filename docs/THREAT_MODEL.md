# SENTRA Threat Model

SENTRA is designed as a **blind relay, end-to-end encrypted** system: the relay backend is treated as untrusted for confidentiality and must never see event categories, detections, or snapshots.

## 1. Protected Assets

- Raw entryway video and unmasked resident/visitor faces.
- Event metadata (category, confidence, timestamps, trigger source, rule details).
- Masked JPEG snapshots transmitted to the resident dashboard.
- Integrity and ordering of the local edge audit log (`events_log` + encrypted clips).
- Actuator control channel (`BUZZER_ON`, `LED_ON`, `LED_OFF`, `VERIFY_CHAIN`).

## 2. Adversaries & Mitigations

| Adversary | Attack Vector | Mitigation in SENTRA |
|-----------|--------------|----------------------|
| **Compromised Relay Server** | Read SQLite DB, inspect logs, alter stored events, forge commands | Relay holds no master/vault keys (enforced by startup self-check in `backend/src/server.js`). Stores only AES-256-GCM ciphertext (`iv`, `ct`) and routing AAD. Cannot decrypt snapshots/categories or forge HMAC-signed commands. AAD binds `{v}|{event_id}|{device_id}|{created_at}|{seq}` so metadata swapping fails GCM auth. |
| **Network Eavesdropper (MITM)** | Sniff HTTP/WebSocket traffic | End-to-end AES-256-GCM envelope encryption + HMAC-SHA256 signed commands (recommend TLS/HTTPS terminator in production). Zero JPEG magic bytes (`FFD8FF`) cross the wire. |
| **Replay / Flood Attacker** | Re-send captured valid commands or spam actuator | Edge enforces strict 5-step verification: `bad_sig` (HMAC-SHA256), `stale` (`±30 s`), `replay` (LRU-1000 nonce cache), `not_allowed` allowlist, and `rate_limited` (`>= 2.0 s`). Buzzer duration is clamped to `<= 10 s`. |
| **Physical SD-Card Tamperer** | Edit SQLite rows, flip encrypted clip bytes, delete trailing rows, or recompute entire hash chain | Raw clips are encrypted at rest with edge-only `SENTRA_VAULT_KEY_B64` and temp plaintext MP4s are zero-overwritten. `verify_chain.py` catches row/clip edits (`BROKEN at seq N`), tail truncation (`MISSING rows`), and full chain recomputation via external backend anchors (`ANCHOR MISMATCH at seq N`). Relay returns `409` + emits `anchor_conflict` alert if an already-anchored `(device_id, seq)` receives a conflicting hash. |

## 3. Residual Risks

- **Pre-shared key distribution (MVP):** `SENTRA_MASTER_KEY_B64` is manually pasted/scanned into browser `sessionStorage`. Compromise of the browser tab or clipboard exposes the session key.
- **Clock skew:** Command freshness (`±30 s`) requires NTP synchronization between client and edge.
- **Metadata traffic analysis:** Because routing headers (`device_id`, `created_at`, `seq`, `size_bytes`) are visible to the relay, an attacker observing the relay can infer *when* an event occurred and approximate envelope size (e.g., snapshot withheld vs. present).
- **Physical destruction / power loss:** Destroying both the device and network prevents event emission; offline monitor detects missed heartbeats (`> 30 s` default) and raises an `offline` alert.

## 4. Explicit Non-Goals

- Protection against a fully compromised Raspberry Pi OS / root shell while the device is running (edge keys reside in memory/env on the Pi).
- Hardware secure element / TPM attestation or HSM-backed key storage.
- Anonymizing IP addresses or hiding event timing/frequency from the relay (outside the scope of a hackathon blind relay).
- Automated defense against a malicious relay dropping *all* traffic indefinitely (addressed via offline alerts and local outbox retention).
