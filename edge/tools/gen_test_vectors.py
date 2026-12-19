"""Generate cross-language crypto test vectors into contracts/test_vectors.json."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
EDGE_ROOT = REPO_ROOT / "edge"
if str(EDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(EDGE_ROOT))

from sentra.crypto import derive_keys, encrypt_payload, sign_command  # noqa: E402


def main() -> None:
    # Deterministic master key so regenerating yields reproducible vectors.
    master_bytes = bytes(range(32))
    master_key_b64 = base64.b64encode(master_bytes).decode("ascii")
    enc_key, cmd_key = derive_keys(master_bytes)

    # Deterministic 96-bit IV for the shared test vector.
    iv_bytes = bytes(range(0x10, 0x1C))

    plaintext = {
        "category": "package_delivery",
        "confidence": 0.91,
        "trigger_source": "pir+radar",
        "rule_detail": "parcel detected at doorstep zone",
        "detections": [{"label": "parcel", "confidence": 0.91, "bbox": [120, 220, 260, 340]}],
        "masked": {"mode": "face_blur", "persons": 1, "faces_found": 1},
        "snapshot_jpeg_b64": None,
        "snapshot_withheld": False,
        "clip": {
            "sha256": "0" * 64,
            "stored_bytes": 123456,
            "seconds": 5.0,
            "raw_bytes_equiv": 1500000,
        },
        "chain": {"seq": 1, "row_hash": "a" * 64},
        "timings_ms": {
            "freeze_to_infer": 12.5,
            "infer": 85.2,
            "mask": 14.1,
            "store": 6.4,
            "encrypt": 1.3,
            "send": 28.0,
            "processing_total": 119.5,
            "time_to_alert": 147.5,
        },
    }

    envelope = encrypt_payload(
        enc_key,
        plaintext,
        event_id="550e8400-e29b-41d4-a716-446655440000",
        device_id="sentra-edge-01",
        created_at="2026-12-19T07:15:00Z",
        seq=1,
        v=1,
        iv=iv_bytes,
    )

    command = {
        "cmd": "BUZZER_ON",
        "arg": 3,
        "ts": 1797664500000,
        "nonce": "0123456789abcdef0123456789abcdef",
    }
    command["sig"] = sign_command(cmd_key, command)

    vectors = {
        "master_key_b64": master_key_b64,
        "enc_key_hex": enc_key.hex(),
        "cmd_key_hex": cmd_key.hex(),
        "envelope": envelope,
        "plaintext": plaintext,
        "command": command,
    }

    out_path = REPO_ROOT / "contracts" / "test_vectors.json"
    out_path.write_text(json.dumps(vectors, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote test vectors to {out_path}")


if __name__ == "__main__":
    main()
