/**
 * Periodic offline monitor marking devices offline after missed heartbeats.
 */

export function startOfflineMonitor({
  db,
  sockets,
  intervalMs = 5000,
  offlineTimeoutMs = 30000,
}) {
  function checkOnce(nowMs = Date.now()) {
    const online = db.listOnlineDevices();
    const marked = [];
    for (const device of online) {
      if (nowMs - Number(device.last_seen) > offlineTimeoutMs) {
        db.markDeviceOffline(device.device_id);
        const updated = { ...device, status: "offline" };
        const alert = db.insertAlert({
          ts: nowMs,
          type: "offline",
          detail: `Device ${device.device_id} missed heartbeat for >${Math.round(offlineTimeoutMs / 1000)}s`,
        });
        sockets.emitDeviceStatus(updated);
        sockets.emitAlertNew(alert);
        marked.push(updated);
      }
    }
    return marked;
  }

  const timer = setInterval(() => checkOnce(), intervalMs);
  if (typeof timer.unref === "function") {
    timer.unref();
  }

  return {
    checkOnce,
    stop() {
      clearInterval(timer);
    },
  };
}
