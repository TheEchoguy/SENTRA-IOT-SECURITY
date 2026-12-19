/**
 * Web Crypto helpers for backend verification tests (Node 20 ESM).
 * Mirrors edge/sentra/crypto.py and dashboard/src/lib/crypto.ts.
 */

import { webcrypto } from "node:crypto";

const subtle = webcrypto.subtle;
const encoder = new TextEncoder();
const decoder = new TextDecoder();

const HKDF_SALT = encoder.encode("sentra-v1");
const HKDF_INFO_ENC = encoder.encode("enc");
const HKDF_INFO_CMD = encoder.encode("cmd");
const KEY_BITS = 256;
const IV_LEN = 12;

function base64ToBytes(b64) {
  return new Uint8Array(Buffer.from(b64, "base64"));
}

function bytesToHex(bytes) {
  return Buffer.from(bytes).toString("hex");
}

function hexToBytes(hex) {
  if (typeof hex !== "string" || hex.length % 2 !== 0 || !/^[0-9a-fA-F]*$/.test(hex)) {
    throw new Error("Invalid hex string");
  }
  return new Uint8Array(Buffer.from(hex, "hex"));
}

function buildAad(envelope) {
  return encoder.encode(
    `${envelope.v}|${envelope.event_id}|${envelope.device_id}|${envelope.created_at}|${envelope.seq}`
  );
}

function buildCommandMessage(command) {
  const argStr = command.arg === null || command.arg === undefined ? "" : String(command.arg);
  return encoder.encode(`${command.cmd}|${argStr}|${command.ts}|${command.nonce}`);
}

/**
 * Derive AES-256-GCM encryption key and HMAC-SHA256 command key from a base64 master key.
 * @param {string | Uint8Array} master
 * @returns {Promise<{ encKey: CryptoKey, cmdKey: CryptoKey, encKeyHex: string, cmdKeyHex: string }>}
 */
export async function deriveKeys(master) {
  const rawMaster = typeof master === "string" ? base64ToBytes(master) : master;
  if (rawMaster.byteLength !== 32) {
    throw new Error(`Master key must be 32 bytes, got ${rawMaster.byteLength}`);
  }

  const hkdfKey = await subtle.importKey("raw", rawMaster, "HKDF", false, ["deriveBits"]);

  const encBits = await subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO_ENC },
    hkdfKey,
    KEY_BITS
  );
  const cmdBits = await subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO_CMD },
    hkdfKey,
    KEY_BITS
  );

  const encBytes = new Uint8Array(encBits);
  const cmdBytes = new Uint8Array(cmdBits);

  const encKey = await subtle.importKey("raw", encBytes, { name: "AES-GCM" }, false, [
    "encrypt",
    "decrypt",
  ]);
  const cmdKey = await subtle.importKey(
    "raw",
    cmdBytes,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"]
  );

  return {
    encKey,
    cmdKey,
    encKeyHex: bytesToHex(encBytes),
    cmdKeyHex: bytesToHex(cmdBytes),
  };
}

/**
 * Decrypt and authenticate a SENTRA envelope using AES-256-GCM.
 * @param {CryptoKey} encKey
 * @param {object} envelope
 * @returns {Promise<object>}
 */
export async function decryptEnvelope(encKey, envelope) {
  const iv = base64ToBytes(envelope.iv);
  if (iv.byteLength !== IV_LEN) {
    throw new Error(`IV must be ${IV_LEN} bytes, got ${iv.byteLength}`);
  }
  const ct = base64ToBytes(envelope.ct);
  const aad = buildAad(envelope);
  const plaintextBuf = await subtle.decrypt({ name: "AES-GCM", iv, additionalData: aad }, encKey, ct);
  return JSON.parse(decoder.decode(plaintextBuf));
}

/**
 * Verify a command's lowercase hex HMAC-SHA256 signature.
 * @param {CryptoKey} cmdKey
 * @param {object} command
 * @returns {Promise<boolean>}
 */
export async function verifyCommand(cmdKey, command) {
  if (typeof command?.sig !== "string") {
    return false;
  }
  let sigBytes;
  try {
    sigBytes = hexToBytes(command.sig);
  } catch {
    return false;
  }
  const message = buildCommandMessage(command);
  return subtle.verify("HMAC", cmdKey, sigBytes, message);
}
