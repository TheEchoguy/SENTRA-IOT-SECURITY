# SENTRA Architecture

SENTRA is structured across **4 isolated layers** enforcing a **blind relay, end-to-end encrypted** trust boundary. The relay backend never holds decryption or signing keys and never sees event categories, detections, or snapshots.

## 1. System Architecture (4 Layers)

```mermaid
flowchart LR
  subgraph L1["Layer 1 — Physical / Simulation Sensors"]
    PIR["PIR (GPIO17)"]
    RAD["RCWL-0516 Radar (GPIO27)"]
    DOOR["MC-38 Door Reed (GPIO22)"]
    US["HC-SR04 Ultrasonic (GPIO23/24)"]
    CAM["Camera (Pi / USB / File / Sim)"]
    ACT["Buzzer (GPIO18) & LED (GPIO25)"]
  end

  subgraph L2["Layer 2 — Edge Node (Python 3.12, Trusted)"]
    FUS["SensorFusion\n(pir+radar / door / ultrasonic)"]
    BUF["RingBufferRecorder\n(JPEG deque + MP4 writer)"]
    VIS["PersonDetector\n(YOLOv8n ONNX + Rules + Zones)"]
    PRV["Privacy Masker\n(YuNet + person_box + static masks)"]
    VLT["Encrypted Vault\n(AES-GCM + SHA-256 chain)"]
    CRP["Crypto & Outbox\n(HKDF + AES-GCM + SQLite)"]
  end

  subgraph L3["Layer 3 — Blind-Relay Backend (Node 20, Untrusted)"]
    API["Express REST + Ajv\n(no master/vault keys)"]
    SIO["Socket.io\n(/device & /dash)"]
    DB["SQLite\n(ciphertext envelopes & anchors)"]
    MON["Offline Monitor\n(30s heartbeat timeout)"]
  end

  subgraph L4["Layer 4 — Resident Browser (Trusted)"]
    KEY["sessionStorage\nSENTRA_MASTER_KEY_B64"]
    WCR["WebCrypto\n(HKDF + AES-GCM + HMAC)"]
    UI["React Dashboard\n(timeline, KPIs, controls)"]
  end

  PIR & RAD & DOOR & US --> FUS
  CAM --> BUF
  FUS --> BUF --> VIS --> PRV --> VLT --> CRP
  CRP -->|"POST /api/events\nPOST /api/anchors\nPOST /api/heartbeat"| API
  API --> DB
  SIO -->|"command (signed)"| CRP
  CRP -->|"ack"| SIO
  CRP --> ACT
  DB --> MON --> SIO
  API -->|"ciphertext envelopes"| WCR
  SIO -->|"event:new / device:status / command:ack"| UI
  KEY --> WCR --> UI
```

## 2. Event-Processing Sequence (7 Steps)

```mermaid
sequenceDiagram
  autonumber
  participant S as Sensors / SimHardware
  participant E as EdgeFSM & RingBuffer
  participant V as PersonDetector & Rules
  participant P as Privacy Masker
  participant L as Encrypted Vault
  participant R as Blind-Relay Backend
  participant D as Resident Browser (WebCrypto)

  S->>E: Trigger event (pir+radar | door | ultrasonic)
  E->>E: Freeze pre-roll deque + capture post-roll MP4
  E->>V: Sample frames at INFER_FPS & run YOLOv8n ONNX (class 0)
  V-->>E: Rule match (or None -> discard raw clip & return to IDLE)
  E->>P: Mask person_box + static corridor polygons (or withhold)
  P-->>E: Masked JPEG bytes (<=480px, q=70) or None
  E->>L: Encrypt raw MP4 (vault key), zero-delete temp, append hash chain
  L-->>E: seq, clip_sha256, row_hash (anchor queued)
  E->>R: AES-256-GCM envelope (POST /api/events) + anchor (POST /api/anchors)
  R-->>D: Relay ciphertext envelope (event:new on /dash)
  D->>D: Decrypt in-browser via WebCrypto enc_key & render snapshot
```

## Key Invariants

- **Raw video stays on edge:** Plaintext temporary MP4 clips are either discarded immediately on no-match or encrypted into the local vault and zero-overwritten.
- **No keys on relay:** `backend/src/server.js` aborts startup if `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` is present in `process.env`.
- **Single source of truth:** Message formats and crypto vectors live in `/contracts` and are guarded by the `contract-drift` CI job.
