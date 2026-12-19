# SENTRA Contracts & Blind-Relay API

The backend is a **blind relay**: it stores only ciphertext envelopes and hash-chain anchors.
Startup immediately fails if `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` is present in `process.env`.

## Schemas

- `envelope.schema.json` — Encrypted transport envelope (`v`, `event_id`, `device_id`, `created_at`, `seq`, `iv`, `ct`)
- `payload.schema.json` — Decrypted event payload (edge & dashboard only)
- `command.schema.json` — HMAC-SHA256 signed actuator command (`cmd`, `arg`, `ts`, `nonce`, `sig`)
- `test_vectors.json` — Cross-language HKDF / AES-256-GCM / HMAC-SHA256 vectors

## REST Endpoints (`http://localhost:3000`)

### 1. Health Check (no auth)
```bash
curl -s http://localhost:3000/api/health
```

### 2. Resident Login → JWT
```bash
TOKEN=$(curl -s -X POST http://localhost:3000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"sentra-dev"}' | jq -r '.token')
```

### 3. Ingest Encrypted Event Envelope (`X-Device-Token`)
Returns `201` on new insert, `200` on duplicate `event_id`, `400` on schema violation.
```bash
curl -s -X POST http://localhost:3000/api/events \
  -H "Content-Type: application/json" \
  -H "X-Device-Token: $DEVICE_API_KEY" \
  -d '{
    "v": 1,
    "event_id": "550e8400-e29b-41d4-a716-446655440000",
    "device_id": "sentra-edge-01",
    "created_at": "2026-12-19T07:15:00Z",
    "seq": 1,
    "iv": "EBESExQVFhcYGRob",
    "ct": "<base64 ciphertext||tag>"
  }'
```

### 4. List Stored Envelopes (JWT)
```bash
curl -s "http://localhost:3000/api/events?limit=50&since=2026-12-01T00:00:00Z" \
  -H "Authorization: Bearer $TOKEN"
```

### 5. Append Hash-Chain Anchor (`X-Device-Token`)
Returns `201` on insert, `200` on identical duplicate, `409` on hash conflict (emits `anchor_conflict` alert).
```bash
curl -s -X POST http://localhost:3000/api/anchors \
  -H "Content-Type: application/json" \
  -H "X-Device-Token: $DEVICE_API_KEY" \
  -d '{
    "device_id": "sentra-edge-01",
    "seq": 1,
    "row_hash": "0000000000000000000000000000000000000000000000000000000000000000"
  }'
```

### 6. List Anchors (JWT or `X-Device-Token`)
```bash
curl -s "http://localhost:3000/api/anchors?device_id=sentra-edge-01" \
  -H "Authorization: Bearer $TOKEN"
```

### 7. Device Heartbeat (`X-Device-Token`)
```bash
curl -s -X POST http://localhost:3000/api/heartbeat \
  -H "Content-Type: application/json" \
  -H "X-Device-Token: $DEVICE_API_KEY" \
  -d '{"device_id":"sentra-edge-01","ts":1797664500000,"uptime_s":42,"queue_depth":0,"cpu_pct":1.5}'
```

### 8. List Devices & Alerts (JWT)
```bash
curl -s http://localhost:3000/api/devices \
  -H "Authorization: Bearer $TOKEN"
```

### 9. Relay Signed Actuator Command (JWT, rate-limited)
```bash
curl -s -X POST http://localhost:3000/api/commands \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{
    "device_id": "sentra-edge-01",
    "command": {
      "cmd": "BUZZER_ON",
      "arg": 3,
      "ts": 1797664500000,
      "nonce": "0123456789abcdef0123456789abcdef",
      "sig": "<64-char lowercase hex HMAC-SHA256>"
    }
  }'
```

## Socket.io Namespaces

- **`/device`** (auth: `{ token: DEVICE_API_KEY, device_id }`):
  - Server → Edge: `command`
  - Edge → Server: `ack` (`{ nonce, cmd, accepted, reason }`)
- **`/dash`** (auth: `{ token: JWT }`):
  - Server → Dashboard: `event:new`, `device:status`, `command:ack`, `alert:new`
