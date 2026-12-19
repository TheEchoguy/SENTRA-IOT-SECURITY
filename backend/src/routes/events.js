/**
 * Encrypted event envelope relay routes.
 * Never decrypts, inspects, or logs plaintext event payloads.
 */

import { Router } from "express";
import { requireDeviceToken, requireJwt } from "../auth.js";
import { validateEnvelope } from "../validators.js";

export function createEventsRouter({ db, sockets, jwtSecret, deviceApiKey }) {
  const router = Router();

  router.post("/", requireDeviceToken(deviceApiKey), (req, res) => {
    const envelope = req.body;
    if (!validateEnvelope(envelope)) {
      return res.status(400).json({
        error: "invalid_envelope",
        details: validateEnvelope.errors,
      });
    }

    const sizeBytes = Buffer.byteLength(JSON.stringify(envelope), "utf8");
    const result = db.insertEvent(envelope, sizeBytes);

    if (result.inserted) {
      sockets.emitEventNew({
        ...envelope,
        size_bytes: result.size_bytes,
        received_at: result.received_at,
      });
      return res.status(201).json({
        event_id: envelope.event_id,
        duplicate: false,
        size_bytes: result.size_bytes,
        received_at: result.received_at,
      });
    }

    return res.status(200).json({
      event_id: envelope.event_id,
      duplicate: true,
    });
  });

  router.get("/", requireJwt(jwtSecret), (req, res) => {
    const limit = req.query.limit ? Number(req.query.limit) : 100;
    const since = req.query.since ? String(req.query.since) : null;
    const events = db.listEvents({ limit, since });
    return res.status(200).json({ events });
  });

  return router;
}
