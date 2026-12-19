"""Generate or print SENTRA_MASTER_KEY_B64 plus an ASCII QR code for dashboard pairing."""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _read_env_key(env_path: Path, key: str = "SENTRA_MASTER_KEY_B64") -> str | None:
    if not env_path.exists():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        if k.strip() == key:
            val = v.strip().strip('"').strip("'")
            if val and "replace-with" not in val:
                return val
    return None


def main() -> int:
    key_b64 = os.environ.get("SENTRA_MASTER_KEY_B64") or _read_env_key(REPO_ROOT / ".env")
    generated = False
    if not key_b64:
        key_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
        generated = True

    print("SENTRA Dashboard Pairing Key (do NOT commit):")
    print(f"SENTRA_MASTER_KEY_B64={key_b64}")
    if generated:
        print("(Generated fresh 32-byte key because .env had no SENTRA_MASTER_KEY_B64.)")
    print()

    try:
        import qrcode  # type: ignore[import-not-found]

        qr = qrcode.QRCode(border=1)
        qr.add_data(key_b64)
        qr.make(fit=True)
        qr.print_ascii(invert=True)
    except ImportError:
        print("(Install 'qrcode' to render an ASCII QR code.)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
