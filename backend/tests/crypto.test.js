import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { decryptEnvelope, deriveKeys, verifyCommand } from "../src/crypto.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const vectorsPath = join(__dirname, "../../contracts/test_vectors.json");
const vectors = JSON.parse(readFileSync(vectorsPath, "utf8"));

function flipFirstBitB64(b64) {
  const buf = Buffer.from(b64, "base64");
  buf[0] ^= 0x01;
  return buf.toString("base64");
}

function flipFirstCharBit(value) {
  return String.fromCharCode(value.charCodeAt(0) ^ 0x01) + value.slice(1);
}

test("derived keys match test vectors", async () => {
  const { encKeyHex, cmdKeyHex } = await deriveKeys(vectors.master_key_b64);
  assert.equal(encKeyHex, vectors.enc_key_hex);
  assert.equal(cmdKeyHex, vectors.cmd_key_hex);
});

test("decrypts Python-generated envelope to exact plaintext", async () => {
  const { encKey } = await deriveKeys(vectors.master_key_b64);
  const decrypted = await decryptEnvelope(encKey, vectors.envelope);
  assert.deepEqual(decrypted, vectors.plaintext);
});

test("verifies Python-generated HMAC command signature", async () => {
  const { cmdKey } = await deriveKeys(vectors.master_key_b64);
  assert.equal(await verifyCommand(cmdKey, vectors.command), true);

  const tampered = { ...vectors.command, arg: 4 };
  assert.equal(await verifyCommand(cmdKey, tampered), false);
});

test("1-bit flip in ct fails decryption", async () => {
  const { encKey } = await deriveKeys(vectors.master_key_b64);
  const env = { ...vectors.envelope, ct: flipFirstBitB64(vectors.envelope.ct) };
  await assert.rejects(() => decryptEnvelope(encKey, env));
});

test("1-bit flip in iv fails decryption", async () => {
  const { encKey } = await deriveKeys(vectors.master_key_b64);
  const env = { ...vectors.envelope, iv: flipFirstBitB64(vectors.envelope.iv) };
  await assert.rejects(() => decryptEnvelope(encKey, env));
});

for (const field of ["v", "event_id", "device_id", "created_at", "seq"]) {
  test(`1-bit flip in AAD field '${field}' fails decryption`, async () => {
    const { encKey } = await deriveKeys(vectors.master_key_b64);
    const val = vectors.envelope[field];
    const mutated = typeof val === "number" ? val ^ 1 : flipFirstCharBit(val);
    const env = { ...vectors.envelope, [field]: mutated };
    await assert.rejects(() => decryptEnvelope(encKey, env));
  });
}
