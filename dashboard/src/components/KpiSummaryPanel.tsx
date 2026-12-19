import type { LiveKpiSummary } from "../lib/kpi";

interface KpiSummaryPanelProps {
  kpis: LiveKpiSummary;
}

function fmt(val: number | null, suffix: string, digits = 1): string {
  return val === null ? "—" : `${val.toFixed(digits)} ${suffix}`;
}

export function KpiSummaryPanel({ kpis }: KpiSummaryPanelProps) {
  const categories = Object.entries(kpis.countsByCategory).sort((a, b) => b[1] - a[1]);

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
        Live KPI Summary (Decrypted Client-Side)
      </h2>

      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
          <div className="text-xs text-slate-400">Median processing_total</div>
          <div className="mt-1 text-xl font-bold text-white">
            {fmt(kpis.medianProcessingTotalMs, "ms", 1)}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
          <div className="text-xs text-slate-400">Median time_to_alert</div>
          <div className="mt-1 text-xl font-bold text-white">
            {fmt(kpis.medianTimeToAlertMs, "ms", 1)}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
          <div className="text-xs text-slate-400">Mean Relay Payload</div>
          <div className="mt-1 text-xl font-bold text-white">
            {fmt(kpis.meanPayloadKb, "KB", 1)}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
          <div className="text-xs text-slate-400">Mean Raw Equivalent</div>
          <div className="mt-1 text-xl font-bold text-white">
            {fmt(kpis.meanRawEquivMb, "MB", 1)}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
          <div className="text-xs text-slate-400">Bandwidth Reduction</div>
          <div className="mt-1 text-xl font-bold text-emerald-400">
            {fmt(kpis.bandwidthReductionPct, "%", 2)}
          </div>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-slate-400">By category:</span>
        {categories.length === 0 ? (
          <span className="text-xs text-slate-500">No decrypted events yet</span>
        ) : (
          categories.map(([cat, count]) => (
            <span
              key={cat}
              className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1 text-xs font-semibold text-slate-200"
            >
              {cat}: {count}
            </span>
          ))
        )}
      </div>
    </section>
  );
}
