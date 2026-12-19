/**
 * Tamper-evident hash-chain anchor routes.
 */

import { Router } from "express";
import { requireDeviceToken, requireJwtOrDeviceToken } from "../auth.js";

export function createAnchorsRouter({ db, sockets, jwtSecret, deviceApiKey }) {
  const router = Router();

  router.post("/", requireDeviceToken(deviceApiKey), (req, res) => {
    const { device_id, seq, row_hash, ts } = req.body || {};
    if (
      typeof device_id !== "string" ||
      !device_id ||
      !Number.isInteger(seq) ||
      seq < 1 ||
      typeof row_hash !== "string" ||
      !/^[0-9a-f]{64}$/.test(row_hash)
    ) {
      return res.status(400).json({ error: "invalid_anchor" });
    }

    const anchoredAt = ts ? new Date(Number(ts)).toISOString() : new Date().toISOString();
    const result = db.recordAnchor({ device_id, seq, row_hash, anchored_at: anchoredAt });

    if (result.status === "inserted") {
      return res.status(201).json({ status: "anchored", anchor: result.anchor });
    }
    if (result.status === "duplicate") {
      return res.status(200).json({ status: "duplicate", anchor: result.anchor });
    }

    // Different hash for the same (device_id, seq) -> critical tamper alert.
    const alert = db.insertAlert({
      ts: Date.now(),
      type: "anchor_conflict",
      detail: `Anchor conflict for ${device_id} seq ${seq}: expected ${result.existing.row_hash}, got ${row_hash}`,
    });
    sockets.emitAlertNew(alert);
    return res.status(409).json({
      error: "anchor_conflict",
      expected_hash: result.existing.row_hash,
      received_hash: row_hash,
    });
  });

  router.get("/", requireJwtOrDeviceToken({ jwtSecret, deviceApiKey }), (req, res) => {
    const deviceId = req.query.device_id ? String(req.query.device_id) : null;
    const anchors = db.listAnchors(deviceId);
    return res.status(200).json({ anchors });
  });

  return router;
}
