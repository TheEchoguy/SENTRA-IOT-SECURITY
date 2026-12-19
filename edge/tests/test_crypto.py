"""Cross-language crypto tests consuming contracts/test_vectors.json."""

from __future__ import annotations

import base64
import copy
import json
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from sentra.crypto import decrypt_payload, derive_keys, encrypt_payload, sign_command, verify_command

VECTORS_PATH = Path(__file__).resolve().parent.parent.parent / "contracts" / "test_vectors.json"


def _load_vectors() -> dict:
    return json.loads(VECTORS_PATH.read_text(encoding="utf-8"))


def _flip_first_bit_b64(b64_value: str) -> str:
    raw = bytearray(base64.b64decode(b64_value))
    raw[0] ^= 0x01
    return base64.b64encode(bytes(raw)).decode("ascii")


def _flip_last_char_bit(value: str) -> str:
    chars = list(value)
    chars[0] = chr(ord(chars[0]) ^ 0x01)
    return "".join(chars)


def test_derived_keys_match_vectors() -> None:
    vectors = _load_vectors()
    enc_key, cmd_key = derive_keys(vectors["master_key_b64"])
    assert enc_key.hex() == vectors["enc_key_hex"]
    assert cmd_key.hex() == vectors["cmd_key_hex"]


def test_decrypt_vector_envelope() -> None:
    vectors = _load_vectors()
    enc_key, _ = derive_keys(vectors["master_key_b64"])
    decrypted = decrypt_payload(enc_key, vectors["envelope"])
    assert decrypted == vectors["plaintext"]


def test_roundtrip_fresh_iv() -> None:
    vectors = _load_vectors()
    enc_key, _ = derive_keys(vectors["master_key_b64"])
    env1 = encrypt_payload(
        enc_key,
        vectors["plaintext"],
        event_id="11111111-2222-4333-8444-555555555555",
        device_id="sentra-edge-02",
        created_at="2026-12-19T08:00:00Z",
        seq=7,
    )
    env2 = encrypt_payload(
        enc_key,
        vectors["plaintext"],
        event_id="11111111-2222-4333-8444-555555555555",
        device_id="sentra-edge-02",
        created_at="2026-12-19T08:00:00Z",
        seq=7,
    )
    assert env1["iv"] != env2["iv"]  # Kills M-1 fixed-IV mutation
    assert decrypt_payload(enc_key, env1) == vectors["plaintext"]
    assert decrypt_payload(enc_key, env2) == vectors["plaintext"]


def test_verify_command_vector() -> None:
    vectors = _load_vectors()
    _, cmd_key = derive_keys(vectors["master_key_b64"])
    assert sign_command(cmd_key, vectors["command"]) == vectors["command"]["sig"]
    assert verify_command(cmd_key, vectors["command"]) is True

    tampered = copy.deepcopy(vectors["command"])
    tampered["arg"] = 4
    assert verify_command(cmd_key, tampered) is False


def test_flip_bit_in_ct_fails() -> None:
    vectors = _load_vectors()
    enc_key, _ = derive_keys(vectors["master_key_b64"])
    env = copy.deepcopy(vectors["envelope"])
    env["ct"] = _flip_first_bit_b64(env["ct"])
    with pytest.raises(InvalidTag):
        decrypt_payload(enc_key, env)


def test_flip_bit_in_iv_fails() -> None:
    vectors = _load_vectors()
    enc_key, _ = derive_keys(vectors["master_key_b64"])
    env = copy.deepcopy(vectors["envelope"])
    env["iv"] = _flip_first_bit_b64(env["iv"])
    with pytest.raises(InvalidTag):
        decrypt_payload(enc_key, env)


@pytest.mark.parametrize("field", ["v", "event_id", "device_id", "created_at", "seq"])
def test_flip_bit_in_aad_field_fails(field: str) -> None:
    vectors = _load_vectors()
    enc_key, _ = derive_keys(vectors["master_key_b64"])
    env = copy.deepcopy(vectors["envelope"])
    val = env[field]
    env[field] = val ^ 1 if isinstance(val, int) else _flip_last_char_bit(val)
    with pytest.raises(InvalidTag):
        decrypt_payload(enc_key, env)
