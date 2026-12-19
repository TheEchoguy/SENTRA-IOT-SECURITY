import { type FormEvent, useState } from "react";

interface KeySetupBarProps {
  hasKey: boolean;
  keyError: string | null;
  decryptFailed: boolean;
  onSaveKey: (masterB64: string) => Promise<void>;
  onClearKey: () => void;
}

export function KeySetupBar({
  hasKey,
  keyError,
  decryptFailed,
  onSaveKey,
  onClearKey,
}: KeySetupBarProps) {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed) return;
    setBusy(true);
    try {
      await onSaveKey(trimmed);
      setInput("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
            Browser Decryption Key (sessionStorage only)
          </h2>
          <p className="text-xs text-slate-400">
            Paste <code>SENTRA_MASTER_KEY_B64</code>. Derived via WebCrypto HKDF-SHA256 — never
            sent to the server.
          </p>
        </div>

        {hasKey && (
          <div className="flex items-center gap-3">
            <span
              className={`rounded-full px-3 py-1 text-xs font-semibold ${
                decryptFailed
                  ? "bg-red-900/70 text-red-200 border border-red-700"
                  : "bg-emerald-900/70 text-emerald-200 border border-emerald-700"
              }`}
            >
              {decryptFailed ? "Wrong key / cannot decrypt" : "Key loaded in browser"}
            </span>
            <button
              type="button"
              onClick={onClearKey}
              className="rounded-lg border border-slate-700 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              Clear Key
            </button>
          </div>
        )}
      </div>

      <form onSubmit={handleSubmit} className="mt-3 flex flex-wrap gap-2">
        <input
          type="password"
          placeholder="Paste base64 32-byte SENTRA_MASTER_KEY_B64..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          className="flex-1 min-w-[260px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-white focus:border-emerald-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          {busy ? "Deriving..." : hasKey ? "Replace Key" : "Load Key"}
        </button>
      </form>

      {keyError && (
        <p className="mt-2 text-sm font-medium text-red-300">{keyError}</p>
      )}
    </section>
  );
}
