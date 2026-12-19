import type { DecryptedEventItem } from "../lib/types";

interface EventTimelineProps {
  items: DecryptedEventItem[];
  showServerView: boolean;
  onToggleServerView: () => void;
  hasKey: boolean;
}

function truncateCt(ct: string): string {
  if (ct.length <= 72) return ct;
  return `${ct.slice(0, 48)}…${ct.slice(-16)} (${ct.length} chars)`;
}

export function EventTimeline({
  items,
  showServerView,
  onToggleServerView,
  hasKey,
}: EventTimelineProps) {
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-bold text-white">Live Event Timeline</h2>
        <button
          type="button"
          onClick={onToggleServerView}
          className={`rounded-lg border px-4 py-1.5 text-xs font-semibold ${
            showServerView
              ? "border-emerald-500 bg-emerald-600 text-white"
              : "border-slate-700 bg-slate-900 text-slate-200 hover:bg-slate-800"
          }`}
        >
          {showServerView ? "Hide “What the Server Sees”" : "Show “What the Server Sees”"}
        </button>
      </div>

      {items.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-8 text-center text-sm text-slate-400">
          No encrypted events received yet. Waiting for edge node triggers...
        </div>
      ) : (
        <div className="space-y-4">
          {items.map((item) => {
            const { raw, payload, decryptError } = item;
            return (
              <article
                key={raw.event_id}
                className={`grid gap-4 rounded-xl border border-slate-800 bg-slate-900 p-5 ${
                  showServerView ? "lg:grid-cols-2" : "grid-cols-1"
                }`}
              >
                {/* Resident decrypted view */}
                <div className="space-y-3">
                  {payload ? (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="rounded-full bg-emerald-600 px-3 py-1 text-xs font-bold uppercase tracking-wide text-white">
                            {payload.category}
                          </span>
                          <span className="text-sm font-semibold text-slate-200">
                            {(payload.confidence * 100).toFixed(0)}%
                          </span>
                          <span className="rounded border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-xs text-slate-300">
                            {payload.trigger_source}
                          </span>
                        </div>
                        <span className="text-xs text-slate-400">
                          {new Date(raw.created_at).toLocaleString()}
                        </span>
                      </div>

                      <p className="text-sm text-slate-200">{payload.rule_detail}</p>

                      {payload.snapshot_withheld ? (
                        <div className="rounded-lg border border-slate-700 bg-slate-950 px-4 py-6 text-center text-sm font-medium text-slate-300">
                          Snapshot withheld (low confidence)
                        </div>
                      ) : payload.snapshot_jpeg_b64 ? (
                        <img
                          src={`data:image/jpeg;base64,${payload.snapshot_jpeg_b64}`}
                          alt={`Privacy-masked snapshot for ${payload.category}`}
                          className="max-h-72 w-auto rounded-lg border border-slate-800"
                        />
                      ) : (
                        <div className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-3 text-xs text-slate-400">
                          No snapshot attached for this event.
                        </div>
                      )}

                      <div className="flex flex-wrap gap-4 font-mono text-xs text-slate-400">
                        <span>seq #{raw.seq}</span>
                        <span>mask: {payload.masked.mode}</span>
                        <span>persons: {payload.masked.persons}</span>
                        <span>proc: {payload.timings_ms.processing_total.toFixed(1)} ms</span>
                        <span>alert: {payload.timings_ms.time_to_alert.toFixed(1)} ms</span>
                      </div>
                    </>
                  ) : (
                    <div className="rounded-lg border border-red-700 bg-red-950/50 p-4 text-sm text-red-200">
                      <div className="font-bold">
                        {hasKey
                          ? "Cannot decrypt (wrong key or tampered)"
                          : "Encrypted envelope — paste master key above to decrypt"}
                      </div>
                      {decryptError && <div className="mt-1 text-xs text-red-300">{decryptError}</div>}
                    </div>
                  )}
                </div>

                {/* Blind-relay server record view */}
                {showServerView && (
                  <div className="rounded-lg border border-slate-700 bg-slate-950 p-4 font-mono text-xs text-slate-300">
                    <div className="mb-2 font-sans text-xs font-semibold uppercase tracking-wide text-emerald-400">
                      What the Server Sees (Blind Relay SQLite Row)
                    </div>
                    <dl className="space-y-1.5 break-all">
                      <div>
                        <dt className="inline text-slate-500">event_id: </dt>
                        <dd className="inline">{raw.event_id}</dd>
                      </div>
                      <div>
                        <dt className="inline text-slate-500">device_id: </dt>
                        <dd className="inline">{raw.device_id}</dd>
                      </div>
                      <div>
                        <dt className="inline text-slate-500">seq: </dt>
                        <dd className="inline">{raw.seq}</dd>
                      </div>
                      <div>
                        <dt className="inline text-slate-500">size_bytes: </dt>
                        <dd className="inline">{raw.size_bytes}</dd>
                      </div>
                      <div>
                        <dt className="inline text-slate-500">iv: </dt>
                        <dd className="inline">{raw.iv}</dd>
                      </div>
                      <div>
                        <dt className="inline text-slate-500">ct: </dt>
                        <dd className="inline text-slate-400">{truncateCt(raw.ct)}</dd>
                      </div>
                    </dl>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
