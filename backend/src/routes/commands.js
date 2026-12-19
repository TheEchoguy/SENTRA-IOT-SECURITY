/**
 * Signed actuator command relay route (rate-limited).
 * The relay validates schema only and never holds command-signing keys.
 */

import { Router } from "express";
import { rateLimit } from "express-rate-limit";
import { requireJwt } from "../auth.js";
import { validateCommand } from "../validators.js";

export function createCommandsRouter({ db, sockets, jwtSecret }) {
  const router = Router();

  const limiter = rateLimit({
    windowMs: 10_000,
    max: 15,
    standardHeaders: true,
    legacyHeaders: false,
    message: { error: "rate_limited" },
  });

  router.post("/", requireJwt(jwtSecret), limiter, (req, res) => {
    const { device_id, command } = req.body || {};
    if (typeof device_id !== "string" || !device_id || !validateCommand(command)) {
      return res.status(400).json({
        error: "invalid_command",
        details: validateCommand.errors,
      });
    }

    const relayed = sockets.relayCommandToDevice(device_id, command);
    const status = relayed ? "relayed" : "device_offline";
    db.logCommand({
      ts: Date.now(),
      device_id,
      cmd: command.cmd,
      status,
    });

    if (!relayed) {
      return res.status(503).json({ error: "device_offline", status });
    }
    return res.status(202).json({ ok: true, status, nonce: command.nonce });
  });

  return router;
}
