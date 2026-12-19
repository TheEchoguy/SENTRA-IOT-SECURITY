/**
 * Device heartbeat and status/alert listing routes.
 */

import { Router } from "express";
import { requireDeviceToken, requireJwt } from "../auth.js";

export function createDevicesRouter({ db, sockets, jwtSecret, deviceApiKey }) {
  const router = Router();

  router.post("/heartbeat", requireDeviceToken(deviceApiKey), (req, res) => {
    const { device_id, ts, uptime_s, queue_depth, cpu_pct } = req.body || {};
    if (typeof device_id !== "string" || !device_id) {
      return res.status(400).json({ error: "invalid_heartbeat" });
    }

    const { device, statusChanged } = db.upsertHeartbeat({
      device_id,
      ts: ts ?? Date.now(),
      queue_depth: queue_depth ?? 0,
      cpu_pct: cpu_pct ?? 0,
    });

    if (statusChanged) {
      sockets.emitDeviceStatus({ ...device, uptime_s: Number(uptime_s) || 0 });
    }

    return res.status(200).json({ ok: true, device });
  });

  router.get("/devices", requireJwt(jwtSecret), (_req, res) => {
    return res.status(200).json({
      devices: db.listDevices(),
      alerts: db.listAlerts(50),
    });
  });

  return router;
}
