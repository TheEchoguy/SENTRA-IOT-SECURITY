/**
 * Web Crypto API helpers for client-side HKDF key derivation, AES-256-GCM
 * envelope decryption, and HMAC-SHA256 actuator command signing.
 */

const encoder = new TextEncoder();
const decoder = new TextDecoder();

const HKDF_SALT = encoder.encode("sentra-v1");
const HKDF_INFO_ENC = encoder.encode("enc");
const HKDF_INFO_CMD = encoder.encode("cmd");
const KEY_BITS = 256;
const IV_LEN = 12;

export interface SentraEnvelope {
  v: number;
  event_id: string;
  device_id: string;
  created_at: string;
  seq: number;
  iv: string;
  ct: string;
}

export interface SentraCommand {
  cmd: "BUZZER_ON" | "LED_ON" | "LED_OFF" | "VERIFY_CHAIN";
  arg: number | null;
  ts: number;
  nonce: string;
  sig?: string;
}

export interface DerivedKeys {
  encKey: CryptoKey;
  cmdKey: CryptoKey;
  encKeyHex: string;
  cmdKeyHex: string;
}

function base64ToBytes(b64: string): Uint8Array {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

function buildAad(envelope: SentraEnvelope): ArrayBuffer {
  const aad = `${envelope.v}|${envelope.event_id}|${envelope.device_id}|${envelope.created_at}|${envelope.seq}`;
  return toArrayBuffer(encoder.encode(aad));
}

function buildCommandMessage(command: SentraCommand): ArrayBuffer {
  const argStr = command.arg === null || command.arg === undefined ? "" : String(command.arg);
  return toArrayBuffer(encoder.encode(`${command.cmd}|${argStr}|${command.ts}|${command.nonce}`));
}

/**
 * Import a 32-byte base64-encoded master key as a non-extractable HKDF base key.
 */
export async function importMaster(masterB64: string): Promise<CryptoKey> {
  const raw = base64ToBytes(masterB64);
  if (raw.byteLength !== 32) {
    throw new Error(`Master key must be 32 bytes, got ${raw.byteLength}`);
  }
  return crypto.subtle.importKey("raw", toArrayBuffer(raw), "HKDF", false, ["deriveBits"]);
}

/**
 * Derive AES-256-GCM encryption key and HMAC-SHA256 command key via HKDF-SHA256.
 */
export async function deriveKeys(masterKey: CryptoKey): Promise<DerivedKeys> {
  const encBits = await crypto.subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO_ENC },
    masterKey,
    KEY_BITS
  );
  const cmdBits = await crypto.subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO_CMD },
    masterKey,
    KEY_BITS
  );

  const encBytes = new Uint8Array(encBits);
  const cmdBytes = new Uint8Array(cmdBits);

  const encKey = await crypto.subtle.importKey("raw", encBits, { name: "AES-GCM" }, false, [
    "encrypt",
    "decrypt",
  ]);
  const cmdKey = await crypto.subtle.importKey(
    "raw",
    cmdBits,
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
 */
export async function decryptEnvelope<T = Record<string, unknown>>(
  encKey: CryptoKey,
  envelope: SentraEnvelope
): Promise<T> {
  const iv = base64ToBytes(envelope.iv);
  if (iv.byteLength !== IV_LEN) {
    throw new Error(`IV must be ${IV_LEN} bytes, got ${iv.byteLength}`);
  }
  const ct = base64ToBytes(envelope.ct);
  const plaintextBuf = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: toArrayBuffer(iv), additionalData: buildAad(envelope) },
    encKey,
    toArrayBuffer(ct)
  );
  return JSON.parse(decoder.decode(plaintextBuf)) as T;
}

/**
 * Sign an actuator command with HMAC-SHA256, returning lowercase hex.
 */
export async function signCommand(cmdKey: CryptoKey, command: SentraCommand): Promise<string> {
  const sigBuf = await crypto.subtle.sign("HMAC", cmdKey, buildCommandMessage(command));
  return bytesToHex(new Uint8Array(sigBuf));
}
