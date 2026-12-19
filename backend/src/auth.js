/**
 * Authentication helpers for resident JWT sessions and edge device API tokens.
 */

import jwt from "jsonwebtoken";
import { timingSafeEqual } from "node:crypto";

function safeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  const ba = Buffer.from(a, "utf8");
  const bb = Buffer.from(b, "utf8");
  if (ba.length !== bb.length) return false;
  return timingSafeEqual(ba, bb);
}

export function signJwt(payload, jwtSecret, expiresIn = "12h") {
  return jwt.sign(payload, jwtSecret, { expiresIn });
}

export function verifyJwtToken(token, jwtSecret) {
  if (!token || typeof token !== "string") return null;
  try {
    return jwt.verify(token, jwtSecret);
  } catch {
    return null;
  }
}

export function extractBearer(req) {
  const header = req.headers?.authorization || "";
  if (header.startsWith("Bearer ")) {
    return header.slice(7).trim();
  }
  return null;
}

export function requireJwt(jwtSecret) {
  return (req, res, next) => {
    const token = extractBearer(req);
    const decoded = verifyJwtToken(token, jwtSecret);
    if (!decoded) {
      return res.status(401).json({ error: "unauthorized" });
    }
    req.user = decoded;
    return next();
  };
}

export function requireDeviceToken(deviceApiKey) {
  return (req, res, next) => {
    const token = req.headers?.["x-device-token"];
    if (!safeEqual(token, deviceApiKey)) {
      return res.status(401).json({ error: "invalid_device_token" });
    }
    return next();
  };
}

export function requireJwtOrDeviceToken({ jwtSecret, deviceApiKey }) {
  return (req, res, next) => {
    const devToken = req.headers?.["x-device-token"];
    if (safeEqual(devToken, deviceApiKey)) {
      req.authKind = "device";
      return next();
    }
    const jwtToken = extractBearer(req);
    const decoded = verifyJwtToken(jwtToken, jwtSecret);
    if (decoded) {
      req.user = decoded;
      req.authKind = "jwt";
      return next();
    }
    return res.status(401).json({ error: "unauthorized" });
  };
}

export function isValidDeviceToken(token, deviceApiKey) {
  return safeEqual(token, deviceApiKey);
}
