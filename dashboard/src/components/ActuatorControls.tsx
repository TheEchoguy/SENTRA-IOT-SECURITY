import type { CommandAck } from "../lib/types";

interface ActuatorControlsProps {
  deviceId: string;
  canSign: boolean;
  busyCmd: string | null;
  lastAck: CommandAck | null;
  error: string | null;
  onSendCommand: (cmd: "BUZZER_ON" | "LED_ON" | "LED_OFF", arg: number | null) => Promise<void>;
}

export function ActuatorControls({
  deviceId,
  canSign,
  busyCmd,
  lastAck,
  error,
  onSendCommand,
}: ActuatorControlsProps) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
          Actuator Deterrent Controls
        </h2>
        <span className="font-mono text-xs text-slate-400">{deviceId}</span>
      </div>

      <p className="mt-1 text-xs text-slate-400">
        Signed in browser via WebCrypto HMAC-SHA256 (fresh 16-byte nonce + epoch ms timestamp).
      </p>

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          disabled={!canSign || busyCmd !== null}
          onClick={() => onSendCommand("BUZZER_ON", 5)}
          className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
        >
          {busyCmd === "BUZZER_ON" ? "Sending..." : "Buzzer (5s)"}
        </button>

        <button
          type="button"
          disabled={!canSign || busyCmd !== null}
          onClick={() => onSendCommand("LED_ON", null)}
          className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-40"
        >
          {busyCmd === "LED_ON" ? "Sending..." : "LED On"}
        </button>

        <button
          type="button"
          disabled={!canSign || busyCmd !== null}
          onClick={() => onSendCommand("LED_OFF", null)}
          className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-40"
        >
          {busyCmd === "LED_OFF" ? "Sending..." : "LED Off"}
        </button>
      </div>

      {!canSign && (
        <p className="mt-3 text-xs text-slate-400">Load master key above to enable signed controls.</p>
      )}

      {error && (
        <div className="mt-3 rounded-lg border border-red-700 bg-red-950/60 px-3 py-2 text-xs text-red-200">
          {error}
        </div>
      )}

      {lastAck && (
        <div
          className={`mt-3 rounded-lg border px-3 py-2 text-xs font-medium ${
            lastAck.accepted
              ? "border-emerald-700 bg-emerald-950/50 text-emerald-200"
              : "border-red-700 bg-red-950/50 text-red-200"
          }`}
        >
          Last ACK ({lastAck.cmd ?? "UNKNOWN"}):{" "}
          {lastAck.accepted ? "accepted" : `rejected: ${lastAck.reason ?? "unknown"}`}
        </div>
      )}
    </section>
  );
}
