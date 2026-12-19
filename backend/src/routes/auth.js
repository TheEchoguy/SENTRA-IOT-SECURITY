/**
 * Resident authentication routes.
 */

import { Router } from "express";
import { rateLimit } from "express-rate-limit";
import { timingSafeEqual } from "node:crypto";
import { signJwt } from "../auth.js";

function safeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  const ba = Buffer.from(a, "utf8");
  const bb = Buffer.from(b, "utf8");
  if (ba.length !== bb.length) return false;
  return timingSafeEqual(ba, bb);
}

export function createAuthRouter({ adminUser, adminPass, jwtSecret }) {
  const router = Router();
  const loginLimiter = rateLimit({
    windowMs: 60_000,
    max: 15,
    standardHeaders: true,
    legacyHeaders: false,
    message: { error: "rate_limited" },
  });

  router.post("/login", loginLimiter, (req, res) => {
    const { username, password } = req.body || {};
    if (!safeEqual(String(username ?? ""), adminUser) || !safeEqual(String(password ?? ""), adminPass)) {
      return res.status(401).json({ error: "invalid_credentials" });
    }
    const token = signJwt({ sub: adminUser, role: "resident" }, jwtSecret);
    return res.status(200).json({ token });
  });

  return router;
}
