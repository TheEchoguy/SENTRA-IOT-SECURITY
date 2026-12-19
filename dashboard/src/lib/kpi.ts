/**
 * Pure KPI summary calculations computed in-browser from decrypted payloads.
 */

import type { DecryptedEventItem } from "./types";

export interface LiveKpiSummary {
  totalDecrypted: number;
  medianProcessingTotalMs: number | null;
  medianTimeToAlertMs: number | null;
  meanPayloadKb: number | null;
  meanRawEquivMb: number | null;
  bandwidthReductionPct: number | null;
  countsByCategory: Record<string, number>;
}

export function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) {
    return sorted[mid];
  }
  return (sorted[mid - 1] + sorted[mid]) / 2;
}

export function computeLiveKpis(items: DecryptedEventItem[]): LiveKpiSummary {
  const decrypted = items.filter((item) => item.payload !== null);
  const countsByCategory: Record<string, number> = {};

  const processingTotals: number[] = [];
  const timeToAlerts: number[] = [];
  let sumPayloadBytes = 0;
  let sumRawBytes = 0;

  for (const item of decrypted) {
    const p = item.payload!;
    countsByCategory[p.category] = (countsByCategory[p.category] || 0) + 1;
    if (p.category !== "chain_check" && p.category !== "system") {
      processingTotals.push(p.timings_ms.processing_total);
      timeToAlerts.push(p.timings_ms.time_to_alert);
    }
    sumPayloadBytes += item.raw.size_bytes;
    sumRawBytes += p.clip.raw_bytes_equiv;
  }

  const n = decrypted.length;
  const meanPayloadKb = n > 0 ? sumPayloadBytes / n / 1024 : null;
  const meanRawEquivMb = n > 0 ? sumRawBytes / n / (1024 * 1024) : null;
  const bandwidthReductionPct =
    sumRawBytes > 0 ? Math.max(0, (1 - sumPayloadBytes / sumRawBytes) * 100) : null;

  return {
    totalDecrypted: n,
    medianProcessingTotalMs: median(processingTotals),
    medianTimeToAlertMs: median(timeToAlerts),
    meanPayloadKb,
    meanRawEquivMb,
    bandwidthReductionPct,
    countsByCategory,
  };
}
