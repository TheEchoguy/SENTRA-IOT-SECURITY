import type { SentraEnvelope } from "./crypto";

export interface StoredEnvelope extends SentraEnvelope {
  size_bytes: number;
  received_at: string;
}

export interface SentraPayload {
  category:
    | "package_delivery"
    | "night_presence"
    | "doorstep_loitering"
    | "chain_check"
    | "system";
  confidence: number;
  trigger_source: "pir+radar" | "door" | "ultrasonic";
  rule_detail: string;
  detections: Array<Record<string, unknown>>;
  masked: {
    mode: string;
    persons: number;
    faces_found: number;
  };
  snapshot_jpeg_b64: string | null;
  snapshot_withheld: boolean;
  clip: {
    sha256: string;
    stored_bytes: number;
    seconds: number;
    raw_bytes_equiv: number;
  };
  chain: {
    seq: number;
    row_hash: string;
  };
  timings_ms: {
    freeze_to_infer: number;
    infer: number;
    mask: number;
    store: number;
    encrypt: number;
    send: number;
    processing_total: number;
    time_to_alert: number;
  };
}

export interface DecryptedEventItem {
  raw: StoredEnvelope;
  payload: SentraPayload | null;
  decryptError: string | null;
}

export interface DeviceInfo {
  device_id: string;
  last_seen: number;
  queue_depth: number;
  cpu_pct: number;
  status: "online" | "offline" | string;
}

export interface AlertInfo {
  id: number;
  ts: number;
  type: string;
  detail: string;
}

export interface CommandAck {
  device_id?: string;
  nonce: string | null;
  cmd: string | null;
  accepted: boolean;
  reason: string | null;
}
