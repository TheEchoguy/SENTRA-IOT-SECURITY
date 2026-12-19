# SENTRA Demo Runbook

## Option A — Automated 10-Step Demo (Recommended)

Runs a real blind-relay Node.js backend (serving built `dashboard/dist`), a real Python edge node in `--simulate` mode, all scenarios, command signing/replay defense, offline alert + zero-duplicate drain, and `recompute-chain` anchor-mismatch detection end-to-end:

```powershell
# Windows (PowerShell)
edge\.venv\Scripts\python.exe scripts\demo_all.py
```

```bash
# Linux / macOS
./scripts/demo_all.sh
```

## Option B — Manual Live Demo

1. **Build dashboard** (once):
   ```bash
   cd dashboard && npm run build
   ```
2. **Generate pairing master key** (and vault key for edge only):
   ```bash
   edge/.venv/Scripts/python.exe edge/tools/pair_qr.py
   ```
3. **Start blind-relay backend** (do **NOT** set `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64`):
   ```bash
   cd backend
   PORT=3000 STATIC_DIR=../dashboard/dist DEVICE_API_KEY=demo-key JWT_SECRET=demo-jwt npm start
   ```
4. **Open resident dashboard** at `http://localhost:3000`, sign in, and paste `SENTRA_MASTER_KEY_B64` into the Browser Decryption Key bar (`sessionStorage` only).
5. **Start simulated edge node**:
   ```bash
   SENTRA_BACKEND_URL=http://localhost:3000 \
   SENTRA_DEVICE_TOKEN=demo-key \
   SENTRA_MASTER_KEY_B64=<master> \
   SENTRA_VAULT_KEY_B64=<vault> \
   edge/.venv/Scripts/python.exe -m sentra.main --simulate --camera sim
   ```
6. **Toggle "What the Server Sees"** in the dashboard to prove the relay stores only ciphertext.
7. **Test actuators**: click **Buzzer (5s)**, **LED On**, **LED Off** and confirm `command:ack: accepted`.
8. **Run Chain Check**: click **Run Chain Check** (`VERIFY_CHAIN`) to confirm `OK`, then run `edge/tools/tamper_demo.py recompute-chain --db <vault.db>` and click **Run Chain Check** again to confirm `ANCHOR MISMATCH at seq 1`.
