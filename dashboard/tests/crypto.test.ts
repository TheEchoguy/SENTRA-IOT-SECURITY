import { describe, expect, it } from "vitest";
import vectors from "../../contracts/test_vectors.json";
import {
  decryptEnvelope,
  deriveKeys,
  importMaster,
  signCommand,
  type SentraCommand,
  type SentraEnvelope,
} from "../src/lib/crypto";

function flipFirstBitB64(b64: string): string {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  bytes[0] ^= 0x01;
  let out = "";
  for (const b of bytes) {
    out += String.fromCharCode(b);
  }
  return btoa(out);
}

function flipFirstCharBit(value: string): string {
  return String.fromCharCode(value.charCodeAt(0) ^ 0x01) + value.slice(1);
}

describe("cross-language crypto", () => {
  it("derives enc_key and cmd_key matching test vectors", async () => {
    const masterKey = await importMaster(vectors.master_key_b64);
    const { encKeyHex, cmdKeyHex } = await deriveKeys(masterKey);
    expect(encKeyHex).toBe(vectors.enc_key_hex);
    expect(cmdKeyHex).toBe(vectors.cmd_key_hex);
  });

  it("decrypts the Python-made envelope to exact plaintext", async () => {
    const masterKey = await importMaster(vectors.master_key_b64);
    const { encKey } = await deriveKeys(masterKey);
    const decrypted = await decryptEnvelope(encKey, vectors.envelope as SentraEnvelope);
    expect(decrypted).toEqual(vectors.plaintext);
  });

  it("produces the exact HMAC signature for the Python-made command", async () => {
    const masterKey = await importMaster(vectors.master_key_b64);
    const { cmdKey } = await deriveKeys(masterKey);
    const sig = await signCommand(cmdKey, vectors.command as SentraCommand);
    expect(sig).toBe(vectors.command.sig);
  });

  it("rejects a 1-bit flip in ct", async () => {
    const masterKey = await importMaster(vectors.master_key_b64);
    const { encKey } = await deriveKeys(masterKey);
    const env: SentraEnvelope = {
      ...vectors.envelope,
      ct: flipFirstBitB64(vectors.envelope.ct),
    };
    await expect(decryptEnvelope(encKey, env)).rejects.toThrow();
  });

  it("rejects a 1-bit flip in iv", async () => {
    const masterKey = await importMaster(vectors.master_key_b64);
    const { encKey } = await deriveKeys(masterKey);
    const env: SentraEnvelope = {
      ...vectors.envelope,
      iv: flipFirstBitB64(vectors.envelope.iv),
    };
    await expect(decryptEnvelope(encKey, env)).rejects.toThrow();
  });

  const aadFields: Array<keyof SentraEnvelope> = [
    "v",
    "event_id",
    "device_id",
    "created_at",
    "seq",
  ];

  for (const field of aadFields) {
    it(`rejects a 1-bit flip in AAD field '${field}'`, async () => {
      const masterKey = await importMaster(vectors.master_key_b64);
      const { encKey } = await deriveKeys(masterKey);
      const val = vectors.envelope[field];
      const mutated = typeof val === "number" ? val ^ 1 : flipFirstCharBit(val);
      const env = { ...vectors.envelope, [field]: mutated } as SentraEnvelope;
      await expect(decryptEnvelope(encKey, env)).rejects.toThrow();
    });
  }
});
