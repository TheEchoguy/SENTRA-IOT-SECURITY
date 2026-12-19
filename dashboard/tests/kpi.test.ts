import { describe, expect, it } from "vitest";
import { computeLiveKpis, median } from "../src/lib/kpi";
import type { DecryptedEventItem, SentraPayload } from "../src/lib/types";

function makeItem(
  seq: number,
  category: SentraPayload["category"],
  processingTotal: number,
  timeToAlert: number,
  sizeBytes: number,
  rawEquiv: number
): DecryptedEventItem {
  return {
    raw: {
      v: 1,
      event_id: `00000000-0000-4000-8000-00000000000${seq}`,
      device_id: "sentra-edge-01",
      created_at: "2026-12-19T08:00:00Z",
      seq,
      iv: "EBESExQVFhcYGRob",
      ct: "AAAA",
      size_bytes: sizeBytes,
      received_at: "2026-12-19T08:00:01Z",
    },
    payload: {
      category,
      confidence: 0.9,
      trigger_source: "pir+radar",
      rule_detail: "test",
      detections: [],
      masked: { mode: "person_box", persons: 1, faces_found: 0 },
      snapshot_jpeg_b64: null,
      snapshot_withheld: false,
      clip: { sha256: "0".repeat(64), stored_bytes: 1000, seconds: 5, raw_bytes_equiv: rawEquiv },
      chain: { seq, row_hash: "a".repeat(64) },
      timings_ms: {
        freeze_to_infer: 1,
        infer: 10,
        mask: 5,
        store: 4,
        encrypt: 1,
        send: 2,
        processing_total: processingTotal,
        time_to_alert: timeToAlert,
      },
    },
    decryptError: null,
  };
}

describe("KPI summary helpers", () => {
  it("computes median for odd and even arrays", () => {
    expect(median([])).toBeNull();
    expect(median([10])).toBe(10);
    expect(median([30, 10, 20])).toBe(20);
    expect(median([10, 20, 30, 40])).toBe(25);
  });

  it("computes live KPI metrics and bandwidth reduction from decrypted items", () => {
    const items = [
      makeItem(1, "package_delivery", 100, 1000, 2048, 10 * 1024 * 1024),
      makeItem(2, "night_presence", 200, 2000, 4096, 10 * 1024 * 1024),
      makeItem(3, "package_delivery", 300, 3000, 6144, 10 * 1024 * 1024),
    ];

    const kpis = computeLiveKpis(items);
    expect(kpis.totalDecrypted).toBe(3);
    expect(kpis.medianProcessingTotalMs).toBe(200);
    expect(kpis.medianTimeToAlertMs).toBe(2000);
    expect(kpis.meanPayloadKb).toBeCloseTo(4.0, 2);
    expect(kpis.meanRawEquivMb).toBeCloseTo(10.0, 2);
    expect(kpis.bandwidthReductionPct).toBeGreaterThan(99.9);
    expect(kpis.countsByCategory).toEqual({
      package_delivery: 2,
      night_presence: 1,
    });
  });
});
