/**
 * Socket.io namespaces for SENTRA:
 *   /device — edge nodes (auth.token == DEVICE_API_KEY)
 *   /dash   — resident dashboards (auth.token == JWT)
 */

import { Server } from "socket.io";
import { isValidDeviceToken, verifyJwtToken } from "./auth.js";

/**
 * Configure /device and /dash namespaces on the given HTTP server.
 */
export function attachSockets(httpServer, { db, jwtSecret, deviceApiKey, corsOrigin = "*" }) {
  const io = new Server(httpServer, {
    cors: { origin: corsOrigin, methods: ["GET", "POST"] },
  });

  /** @type {Map<string, import("socket.io").Socket>} */
  const deviceSockets = new Map();

  const deviceNs = io.of("/device");
  const dashNs = io.of("/dash");

  deviceNs.use((socket, next) => {
    const token = socket.handshake.auth?.token;
    if (!isValidDeviceToken(token, deviceApiKey)) {
      return next(new Error("unauthorized_device"));
    }
    return next();
  });

  deviceNs.on("connection", (socket) => {
    const deviceId = String(socket.handshake.auth?.device_id || "unknown");
    socket.data.deviceId = deviceId;
    deviceSockets.set(deviceId, socket);

    socket.on("ack", (ack) => {
      db.logCommand({
        ts: Date.now(),
        device_id: deviceId,
        cmd: String(ack?.cmd || "UNKNOWN"),
        status: ack?.accepted ? "accepted" : `rejected:${ack?.reason || "unknown"}`,
      });
      dashNs.emit("command:ack", { device_id: deviceId, ...ack });
    });

    socket.on("disconnect", () => {
      if (deviceSockets.get(deviceId)?.id === socket.id) {
        deviceSockets.delete(deviceId);
      }
    });
  });

  dashNs.use((socket, next) => {
    const authToken = socket.handshake.auth?.token;
    const header = socket.handshake.headers?.authorization || "";
    const bearer = header.startsWith("Bearer ") ? header.slice(7).trim() : null;
    const decoded = verifyJwtToken(authToken || bearer, jwtSecret);
    if (!decoded) {
      return next(new Error("unauthorized_dashboard"));
    }
    socket.data.user = decoded;
    return next();
  });

  return {
    io,
    deviceNs,
    dashNs,

    emitEventNew(envelopeRecord) {
      dashNs.emit("event:new", envelopeRecord);
    },

    emitDeviceStatus(device) {
      dashNs.emit("device:status", device);
    },

    emitAlertNew(alert) {
      dashNs.emit("alert:new", alert);
    },

    relayCommandToDevice(deviceId, command) {
      const sock = deviceSockets.get(deviceId);
      if (!sock || !sock.connected) {
        return false;
      }
      sock.emit("command", command);
      return true;
    },

    close() {
      return new Promise((resolve) => io.close(() => resolve()));
    },
  };
}
