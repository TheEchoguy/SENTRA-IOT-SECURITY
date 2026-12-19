import { useCallback, useEffect, useMemo, useState } from "react";
import { ActuatorControls } from "./components/ActuatorControls";
import { DeviceHealthPanel } from "./components/DeviceHealthPanel";
import { EventTimeline } from "./components/EventTimeline";
import { KeySetupBar } from "./components/KeySetupBar";
import { KpiSummaryPanel } from "./components/KpiSummaryPanel";
import {
  connectDashSocket,
  fetchDevices,
  fetchEvents,
  randomNonceHex,
  sendSignedCommand,
} from "./lib/api";
import {
  decryptEnvelope,
  deriveKeys,
  importMaster,
  signCommand,
  type DerivedKeys,
  type SentraCommand,
} from "./lib/crypto";
import { computeLiveKpis } from "./lib/kpi";
import type {
  AlertInfo,
  CommandAck,
  DecryptedEventItem,
  DeviceInfo,
  SentraPayload,
  StoredEnvelope,
} from "./lib/types";
import { LoginPage } from "./pages/LoginPage";

const TOKEN_STORAGE_KEY = "sentra_jwt";
const MASTER_STORAGE_KEY = "sentra_master_key_b64";

export function App() {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem(TOKEN_STORAGE_KEY));
  const [keys, setKeys] = useState<DerivedKeys | null>(null);
  const [keyError, setKeyError] = useState<string | null>(null);

  const [rawEvents, setRawEvents] = useState<StoredEnvelope[]>([]);
  const [decryptedItems, setDecryptedItems] = useState<DecryptedEventItem[]>([]);
  const [showServerView, setShowServerView] = useState(false);

  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  const [alerts, setAlerts] = useState<AlertInfo[]>([]);
  const [lastAck, setLastAck] = useState<CommandAck | null>(null);
  const [busyCmd, setBusyCmd] = useState<string | null>(null);
  const [cmdError, setCmdError] = useState<string | null>(null);
  const [chainBusy, setChainBusy] = useState(false);
  const [chainVerdict, setChainVerdict] = useState<string | null>(null);

  const loadMasterKey = useCallback(async (masterB64: string) => {
    setKeyError(null);
    try {
      const master = await importMaster(masterB64);
      const derived = await deriveKeys(master);
      sessionStorage.setItem(MASTER_STORAGE_KEY, masterB64);
      setKeys(derived);
    } catch (err) {
      setKeys(null);
      setKeyError(
        err instanceof Error ? `Invalid key: ${err.message}` : "Wrong key / cannot decrypt"
      );
    }
  }, []);

  const clearMasterKey = useCallback(() => {
    sessionStorage.removeItem(MASTER_STORAGE_KEY);
    setKeys(null);
    setKeyError(null);
  }, []);

  // Restore saved master key from sessionStorage on mount.
  useEffect(() => {
    const saved = sessionStorage.getItem(MASTER_STORAGE_KEY);
    if (saved) {
      void loadMasterKey(saved);
    }
  }, [loadMasterKey]);

  // Fetch initial state and subscribe to Socket.io /dash once logged in.
  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    void fetchEvents(token)
      .then((list) => {
        if (!cancelled) setRawEvents(list);
      })
      .catch(() => {
        /* Handled cleanly by empty state */
      });

    void fetchDevices(token)
      .then((data) => {
        if (!cancelled) {
          setDevices(data.devices);
          setAlerts(data.alerts);
        }
      })
      .catch(() => {
        /* Handled cleanly by empty state */
      });

    const socket = connectDashSocket(token);
    socket.on("event:new", (evt: StoredEnvelope) => {
      setRawEvents((prev) =>
        prev.some((p) => p.event_id === evt.event_id) ? prev : [evt, ...prev]
      );
    });
    socket.on("device:status", (dev: DeviceInfo) => {
      setDevices((prev) => {
        const rest = prev.filter((d) => d.device_id !== dev.device_id);
        return [dev, ...rest].sort((a, b) => a.device_id.localeCompare(b.device_id));
      });
    });
    socket.on("alert:new", (alert: AlertInfo) => {
      setAlerts((prev) => [alert, ...prev].slice(0, 50));
    });
    socket.on("command:ack", (ack: CommandAck) => {
      setLastAck(ack);
    });

    return () => {
      cancelled = true;
      socket.disconnect();
    };
  }, [token]);

  // Decrypt all stored envelopes in-browser whenever rawEvents or derived keys change.
  useEffect(() => {
    let active = true;
    async function runDecrypt() {
      const results: DecryptedEventItem[] = [];
      let latestVerdict: string | null = null;
      for (const raw of rawEvents) {
        if (!keys) {
          results.push({ raw, payload: null, decryptError: null });
          continue;
        }
        try {
          const payload = await decryptEnvelope<SentraPayload>(keys.encKey, raw);
          results.push({ raw, payload, decryptError: null });
          if (payload.category === "chain_check" && latestVerdict === null) {
            latestVerdict = payload.rule_detail;
          }
        } catch {
          results.push({ raw, payload: null, decryptError: "AES-256-GCM authentication failed" });
        }
      }
      if (active) {
        setDecryptedItems(results);
        if (latestVerdict !== null) {
          setChainVerdict(latestVerdict);
          setChainBusy(false);
        }
      }
    }
    void runDecrypt();
    return () => {
      active = false;
    };
  }, [rawEvents, keys]);

  const kpis = useMemo(() => computeLiveKpis(decryptedItems), [decryptedItems]);
  const decryptFailed = Boolean(keys && decryptedItems.some((d) => d.decryptError !== null));
  const targetDeviceId = devices[0]?.device_id ?? rawEvents[0]?.device_id ?? "sentra-edge-01";

  const dispatchCommand = useCallback(
    async (cmd: SentraCommand["cmd"], arg: number | null) => {
      if (!token || !keys) return;
      setCmdError(null);
      if (cmd === "VERIFY_CHAIN") {
        setChainBusy(true);
      } else {
        setBusyCmd(cmd);
      }
      try {
        const unsigned: SentraCommand = {
          cmd,
          arg,
          ts: Date.now(),
          nonce: randomNonceHex(),
        };
        const sig = await signCommand(keys.cmdKey, unsigned);
        await sendSignedCommand(token, targetDeviceId, { ...unsigned, sig });
      } catch (err) {
        setCmdError(err instanceof Error ? err.message : "Command failed");
        if (cmd === "VERIFY_CHAIN") setChainBusy(false);
      } finally {
        if (cmd !== "VERIFY_CHAIN") setBusyCmd(null);
      }
    },
    [token, keys, targetDeviceId]
  );

  function handleLogin(newToken: string) {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, newToken);
    setToken(newToken);
  }

  function handleLogout() {
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setRawEvents([]);
    setDecryptedItems([]);
    setDevices([]);
    setAlerts([]);
    setLastAck(null);
  }

  if (!token) {
    return <LoginPage onLogin={handleLogin} />;
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white">SENTRA</h1>
            <p className="text-xs text-slate-400">
              End-to-End Encrypted Resident Dashboard · Blind Relay
            </p>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-800"
          >
            Logout
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6">
        <KeySetupBar
          hasKey={Boolean(keys)}
          keyError={keyError}
          decryptFailed={decryptFailed}
          onSaveKey={loadMasterKey}
          onClearKey={clearMasterKey}
        />

        <KpiSummaryPanel kpis={kpis} />

        <div className="grid gap-6 lg:grid-cols-2">
          <DeviceHealthPanel
            devices={devices}
            alerts={alerts}
            canSign={Boolean(keys)}
            chainBusy={chainBusy}
            chainVerdict={chainVerdict}
            onRunChainCheck={() => dispatchCommand("VERIFY_CHAIN", null)}
          />

          <ActuatorControls
            deviceId={targetDeviceId}
            canSign={Boolean(keys)}
            busyCmd={busyCmd}
            lastAck={lastAck}
            error={cmdError}
            onSendCommand={(cmd, arg) => dispatchCommand(cmd, arg)}
          />
        </div>

        <EventTimeline
          items={decryptedItems}
          showServerView={showServerView}
          onToggleServerView={() => setShowServerView((v) => !v)}
          hasKey={Boolean(keys)}
        />
      </main>
    </div>
  );
}

export default App;
