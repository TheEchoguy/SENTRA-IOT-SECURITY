/**
 * SENTRA blind-relay HTTP & Socket.io server entry point (Node 20 ESM).
 *
 * SECURITY INVARIANT: The relay MUST hold NO encryption or command-signing keys.
 * Startup immediately fails if SENTRA_MASTER_KEY_B64 or SENTRA_VAULT_KEY_B64 is set.
 */

import cors from "cors";
import "dotenv/config";
import express from "express";
import helmet from "helmet";
import { existsSync } from "node:fs";
import { createServer } from "node:http";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

import { openDb } from "./db.js";
import { startOfflineMonitor } from "./monitor.js";
import { createAnchorsRouter } from "./routes/anchors.js";
import { createAuthRouter } from "./routes/auth.js";
import { createCommandsRouter } from "./routes/commands.js";
import { createDevicesRouter } from "./routes/devices.js";
import { createEventsRouter } from "./routes/events.js";
import { attachSockets } from "./sockets.js";

const FORBIDDEN_ENV_KEYS = ["SENTRA_MASTER_KEY_B64", "SENTRA_VAULT_KEY_B64"];

/**
 * Blind-relay startup self-check.
 * Throws immediately if any edge/dashboard secret key exists in the environment.
 */
export function assertBlindRelayEnv(env = process.env) {
  for (const key of FORBIDDEN_ENV_KEYS) {
    if (env[key] !== undefined && String(env[key]).trim() !== "") {
      throw new Error(
        `Blind-relay security violation: forbidden key '${key}' must not be present on the backend.`
      );
    }
  }
}

/**
 * Create a configured SENTRA relay instance (usable directly in tests or production).
 */
export function createRelayServer(options = {}) {
  const env = options.env || process.env;
  assertBlindRelayEnv(env);

  const dbPath = options.dbPath ?? env.DB_PATH ?? "./data/sentra.db";
  const jwtSecret = options.jwtSecret ?? env.JWT_SECRET ?? "dev-jwt-secret-change-me";
  const deviceApiKey = options.deviceApiKey ?? env.DEVICE_API_KEY ?? "dev-device-key-change-me";
  const adminUser = options.adminUser ?? env.ADMIN_USER ?? "admin";
  const adminPass = options.adminPass ?? env.ADMIN_PASS ?? "sentra-dev";
  const corsOrigin = options.corsOrigin ?? env.CORS_ORIGIN ?? "*";
  const staticDir = options.staticDir ?? env.STATIC_DIR ?? "../dashboard/dist";
  const monitorIntervalMs =
    options.monitorIntervalMs ?? (env.MONITOR_INTERVAL_MS ? Number(env.MONITOR_INTERVAL_MS) : 5000);
  const offlineTimeoutMs =
    options.offlineTimeoutMs ?? (env.OFFLINE_TIMEOUT_MS ? Number(env.OFFLINE_TIMEOUT_MS) : 30000);

  const db = openDb(dbPath);
  const app = express();
  const httpServer = createServer(app);
  const sockets = attachSockets(httpServer, { db, jwtSecret, deviceApiKey, corsOrigin });
  const monitor = startOfflineMonitor({
    db,
    sockets,
    intervalMs: monitorIntervalMs,
    offlineTimeoutMs,
  });

  app.use(helmet({ contentSecurityPolicy: false }));
  app.use(cors({ origin: corsOrigin }));
  app.use(express.json({ limit: "2mb" }));

  app.get("/api/health", (_req, res) => res.status(200).json({ ok: true }));
  app.use("/api/auth", createAuthRouter({ adminUser, adminPass, jwtSecret }));
  app.use("/api/events", createEventsRouter({ db, sockets, jwtSecret, deviceApiKey }));
  app.use("/api/anchors", createAnchorsRouter({ db, sockets, jwtSecret, deviceApiKey }));
  app.use("/api", createDevicesRouter({ db, sockets, jwtSecret, deviceApiKey }));
  app.use("/api/commands", createCommandsRouter({ db, sockets, jwtSecret }));

  const resolvedStatic = resolve(staticDir);
  if (existsSync(resolvedStatic)) {
    app.use(express.static(resolvedStatic));
    app.get("*", (req, res, next) => {
      if (req.path.startsWith("/api/") || req.path.startsWith("/socket.io")) {
        return next();
      }
      return res.sendFile(join(resolvedStatic, "index.html"));
    });
  }

  // Final error handler: clean JSON responses, zero stack traces leaked.
  app.use((err, _req, res, _next) => {
    if (err?.type === "entity.too.large" || err?.status === 413) {
      return res.status(413).json({ error: "payload_too_large" });
    }
    if (err instanceof SyntaxError && (err.status === 400 || "body" in err)) {
      return res.status(400).json({ error: "malformed_json" });
    }
    return res.status(500).json({ error: "internal_error" });
  });

  return {
    app,
    httpServer,
    db,
    sockets,
    monitor,
    async close() {
      monitor.stop();
      await sockets.close();
      await new Promise((resolveClose) => {
        if (httpServer.listening) {
          httpServer.close(() => resolveClose());
        } else {
          resolveClose();
        }
      });
      db.close();
    },
  };
}

const isMain =
  process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href;

if (isMain) {
  const port = Number(process.env.PORT || 3000);
  const relay = createRelayServer();
  relay.httpServer.listen(port, () => {
    console.log(JSON.stringify({ event: "relay_started", port, blind_relay: true }));
  });
}
