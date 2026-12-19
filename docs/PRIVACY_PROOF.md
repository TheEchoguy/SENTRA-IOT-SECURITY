# SENTRA Privacy Proof

SENTRA enforces a strict **blind-relay** boundary:

- Raw video never leaves the edge device.
- Masked snapshots are JPEG-encoded in memory, embedded inside JSON payloads, and encrypted on the edge with **AES-256-GCM** before hitting the network.
- The backend refuses to start if `SENTRA_MASTER_KEY_B64` or `SENTRA_VAULT_KEY_B64` is present in `process.env`.

## 1. Relay SQLite Database Inspection

Verify that zero JPEG magic bytes (`FFD8FF`) and zero plaintext categories exist anywhere in `sentra.db`:

```powershell
edge\.venv\Scripts\python.exe -c "
import pathlib, sys
raw = pathlib.Path('backend/data/sentra.db').read_bytes()
assert b'\xff\xd8\xff' not in raw, 'FAIL: JPEG magic bytes found!'
for term in (b'package_delivery', b'night_presence', b'doorstep_loitering', b'ANCHOR MISMATCH'):
    assert term not in raw, f'FAIL: plaintext {term!r} found!'
print('PASS: 0 JPEG magic bytes, 0 plaintext categories in relay DB')
"
```

Expected output:

```text
PASS: 0 JPEG magic bytes, 0 plaintext categories in relay DB
```

## 2. Wire Capture Inspection (`tcpdump` / Wireshark)

Capture traffic on loopback/relay port during a `delivery` scenario:

```bash
# Linux / macOS
sudo tcpdump -i lo -w sentra_capture.pcap port 3000
```

Inspect the `.pcap` in Wireshark (or `tshark`):

```bash
# Search for JPEG magic bytes (FF D8 FF)
tshark -r sentra_capture.pcap -Y 'frame contains ff:d8:ff'

# Search for plaintext category names
tshark -r sentra_capture.pcap -Y 'frame contains "package_delivery" || frame contains "night_presence" || frame contains "doorstep_loitering"'
```

Expected output: **empty (0 matching packets)** for both queries. Only base64 `iv` and `ct` fields are transmitted on `POST /api/events`.

## 3. Face-Audit Compliance

Run the independent UltraFace auditor (`bench/audit_faces.py`) on masked snapshots:

```bash
edge/.venv/Scripts/python.exe bench/audit_faces.py <masked_snapshots_dir>
```

Expected output: `"residual_faces_found": 0`, `"compliant": true`, exit code `0`.
