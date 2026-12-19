import type { AlertInfo, DeviceInfo } from "../lib/types";

interface DeviceHealthPanelProps {
  devices: DeviceInfo[];
  alerts: AlertInfo[];
  canSign: boolean;
  chainBusy: boolean;
  chainVerdict: string | null;
  onRunChainCheck: () => Promise<void>;
}

export function DeviceHealthPanel({
  devices,
  alerts,
  canSign,
  chainBusy,
  chainVerdict,
  onRunChainCheck,
}: DeviceHealthPanelProps) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
          Device Health & Integrity
        </h2>
        <button
          type="button"
          disabled={!canSign || chainBusy}
          onClick={onRunChainCheck}
          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
        >
          {chainBusy ? "Checking..." : "Run Chain Check"}
        </button>
      </div>

      {chainVerdict && (
        <div
          className={`mt-3 rounded-lg border px-3 py-2 font-mono text-sm font-semibold ${
            chainVerdict === "OK"
              ? "border-emerald-700 bg-emerald-950/50 text-emerald-300"
              : "border-red-700 bg-red-950/50 text-red-200"
          }`}
        >
          Chain verdict: {chainVerdict}
        </div>
      )}

      <div className="mt-4 space-y-2">
        {devices.length === 0 ? (
          <p className="text-xs text-slate-400">No devices have reported a heartbeat yet.</p>
        ) : (
          devices.map((dev) => {
            const isOnline = dev.status === "online";
            return (
              <div
                key={dev.device_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950 p-3 text-sm"
              >
                <div className="flex items-center gap-3">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-bold uppercase ${
                      isOnline
                        ? "bg-emerald-900/70 text-emerald-200"
                        : "bg-red-900/70 text-red-200"
                    }`}
                  >
                    {dev.status}
                  </span>
                  <span className="font-mono text-white">{dev.device_id}</span>
                </div>
                <div className="flex flex-wrap gap-4 text-xs text-slate-300">
                  <span>Last beat: {new Date(dev.last_seen).toLocaleTimeString()}</span>
                  <span>Queue: {dev.queue_depth}</span>
                  <span>CPU: {dev.cpu_pct.toFixed(1)}%</span>
                </div>
              </div>
            );
          })
        )}
      </div>

      <div className="mt-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
          Alert History
        </h3>
        {alerts.length === 0 ? (
          <p className="mt-1 text-xs text-slate-500">No offline or anchor-conflict alerts.</p>
        ) : (
          <ul className="mt-2 max-h-40 space-y-1.5 overflow-y-auto">
            {alerts.map((a) => (
              <li
                key={a.id}
                className="rounded border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-300"
              >
                <span className="font-semibold text-red-300">[{a.type}]</span>{" "}
                <span className="text-slate-500">{new Date(a.ts).toLocaleTimeString()}</span> —{" "}
                {a.detail}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
