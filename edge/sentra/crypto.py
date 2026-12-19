"""AES-256-GCM envelope encryption, HKDF key derivation, and HMAC-SHA256 command signing."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

HKDF_SALT = b"sentra-v1"
HKDF_INFO_ENC = b"enc"
HKDF_INFO_CMD = b"cmd"
KEY_LEN = 32
IV_LEN = 12


def _normalize_master(master: bytes | str) -> bytes:
    """Decode a base64 master key string or validate raw 32-byte key material."""
    raw = base64.b64decode(master) if isinstance(master, str) else master
    if len(raw) != KEY_LEN:
        raise ValueError(f"Master key must be {KEY_LEN} bytes, got {len(raw)}")
    return raw


def derive_keys(master: bytes | str) -> tuple[bytes, bytes]:
    """Derive ``(enc_key, cmd_key)`` from the 32-byte master key via HKDF-SHA256."""
    master_bytes = _normalize_master(master)
    enc_key = HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_LEN,
        salt=HKDF_SALT,
        info=HKDF_INFO_ENC,
    ).derive(master_bytes)
    cmd_key = HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_LEN,
        salt=HKDF_SALT,
        info=HKDF_INFO_CMD,
    ).derive(master_bytes)
    return enc_key, cmd_key


def _build_aad(envelope: dict[str, Any]) -> bytes:
    """Build the UTF-8 AAD string bound to envelope routing metadata."""
    aad_str = (
        f"{envelope['v']}|{envelope['event_id']}|"
        f"{envelope['device_id']}|{envelope['created_at']}|{envelope['seq']}"
    )
    return aad_str.encode("utf-8")


def _build_command_message(command: dict[str, Any]) -> bytes:
    """Build the canonical UTF-8 message string for command HMAC signing."""
    arg = command.get("arg")
    arg_str = "" if arg is None else str(arg)
    msg = f"{command['cmd']}|{arg_str}|{command['ts']}|{command['nonce']}"
    return msg.encode("utf-8")


def encrypt_payload(
    enc_key: bytes,
    payload: dict[str, Any],
    *,
    event_id: str,
    device_id: str,
    created_at: str,
    seq: int,
    v: int = 1,
    iv: bytes | None = None,
) -> dict[str, Any]:
    """Encrypt a payload dict into a SENTRA envelope using AES-256-GCM."""
    nonce = os.urandom(IV_LEN) if iv is None else iv
    if len(nonce) != IV_LEN:
        raise ValueError(f"IV must be {IV_LEN} bytes, got {len(nonce)}")

    envelope_header: dict[str, Any] = {
        "v": v,
        "event_id": event_id,
        "device_id": device_id,
        "created_at": created_at,
        "seq": seq,
    }
    aad = _build_aad(envelope_header)
    plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ct_and_tag = AESGCM(enc_key).encrypt(nonce, plaintext, aad)

    return {
        **envelope_header,
        "iv": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ct_and_tag).decode("ascii"),
    }


def decrypt_payload(enc_key: bytes, envelope: dict[str, Any]) -> dict[str, Any]:
    """Decrypt and authenticate a SENTRA envelope, returning the parsed payload dict."""
    iv = base64.b64decode(envelope["iv"], validate=True)
    if len(iv) != IV_LEN:
        raise ValueError(f"IV must be {IV_LEN} bytes, got {len(iv)}")
    ct_and_tag = base64.b64decode(envelope["ct"], validate=True)
    aad = _build_aad(envelope)
    plaintext = AESGCM(enc_key).decrypt(iv, ct_and_tag, aad)
    return json.loads(plaintext.decode("utf-8"))


def sign_command(cmd_key: bytes, command: dict[str, Any]) -> str:
    """Compute lowercase hex HMAC-SHA256 signature for an actuator command."""
    message = _build_command_message(command)
    return hmac.new(cmd_key, message, hashlib.sha256).hexdigest()


def verify_command(cmd_key: bytes, command: dict[str, Any]) -> bool:
    """Constant-time verification of a command's HMAC-SHA256 signature."""
    provided = command.get("sig")
    if not isinstance(provided, str):
        return False
    expected = sign_command(cmd_key, command)
    return hmac.compare_digest(expected, provided.lower())
