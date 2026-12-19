/**
 * SQLite persistence layer for the SENTRA blind-relay backend (better-sqlite3).
 * Stores ONLY encrypted envelopes, hash-chain anchors, heartbeats, and metadata.
 */

import Database from "better-sqlite3";
import { mkdirSync } from "node:fs";
import { dirname } from "node:path";

/**
 * Open and initialize the relay SQLite database.
 * @param {string} dbPath File path or ":memory:"
 */
export function openDb(dbPath = ":memory:") {
  if (dbPath !== ":memory:") {
    mkdirSync(dirname(dbPath), { recursive: true });
  }
  const db = new Database(dbPath);
  db.pragma("journal_mode = WAL");
  db.pragma("foreign_keys = ON");

  db.exec(`
    CREATE TABLE IF NOT EXISTS events (
      event_id TEXT PRIMARY KEY,
      device_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      seq INTEGER NOT NULL,
      iv TEXT NOT NULL,
      ct TEXT NOT NULL,
      size_bytes INTEGER NOT NULL,
      received_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS anchors (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      device_id TEXT NOT NULL,
      seq INTEGER NOT NULL,
      row_hash TEXT NOT NULL,
      anchored_at TEXT NOT NULL,
      UNIQUE(device_id, seq)
    );

    CREATE TABLE IF NOT EXISTS devices (
      device_id TEXT PRIMARY KEY,
      last_seen INTEGER NOT NULL,
      queue_depth INTEGER NOT NULL DEFAULT 0,
      cpu_pct REAL NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'online'
    );

    CREATE TABLE IF NOT EXISTS commands_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts INTEGER NOT NULL,
      device_id TEXT NOT NULL,
      cmd TEXT NOT NULL,
      status TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS alerts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts INTEGER NOT NULL,
      type TEXT NOT NULL,
      detail TEXT NOT NULL
    );
  `);

  const insertEventStmt = db.prepare(`
    INSERT OR IGNORE INTO events (event_id, device_id, created_at, seq, iv, ct, size_bytes, received_at)
    VALUES (@event_id, @device_id, @created_at, @seq, @iv, @ct, @size_bytes, @received_at)
  `);

  const listEventsStmt = db.prepare(`
    SELECT 1 AS v, event_id, device_id, created_at, seq, iv, ct, size_bytes, received_at
    FROM events
    WHERE (@since IS NULL OR received_at >= @since)
    ORDER BY received_at DESC, seq DESC
    LIMIT @limit
  `);

  const getAnchorStmt = db.prepare(`
    SELECT id, device_id, seq, row_hash, anchored_at
    FROM anchors
    WHERE device_id = ? AND seq = ?
  `);

  const insertAnchorStmt = db.prepare(`
    INSERT INTO anchors (device_id, seq, row_hash, anchored_at)
    VALUES (?, ?, ?, ?)
  `);

  const listAnchorsByDeviceStmt = db.prepare(`
    SELECT device_id, seq, row_hash, anchored_at
    FROM anchors
    WHERE device_id = ?
    ORDER BY seq ASC
  `);

  const listAllAnchorsStmt = db.prepare(`
    SELECT device_id, seq, row_hash, anchored_at
    FROM anchors
    ORDER BY device_id ASC, seq ASC
  `);

  const getDeviceStmt = db.prepare(`
    SELECT device_id, last_seen, queue_depth, cpu_pct, status
    FROM devices
    WHERE device_id = ?
  `);

  const upsertDeviceStmt = db.prepare(`
    INSERT INTO devices (device_id, last_seen, queue_depth, cpu_pct, status)
    VALUES (@device_id, @last_seen, @queue_depth, @cpu_pct, @status)
    ON CONFLICT(device_id) DO UPDATE SET
      last_seen = excluded.last_seen,
      queue_depth = excluded.queue_depth,
      cpu_pct = excluded.cpu_pct,
      status = excluded.status
  `);

  const markOfflineStmt = db.prepare(`
    UPDATE devices SET status = 'offline' WHERE device_id = ?
  `);

  const listOnlineDevicesStmt = db.prepare(`
    SELECT device_id, last_seen, queue_depth, cpu_pct, status
    FROM devices
    WHERE status = 'online'
  `);

  const listDevicesStmt = db.prepare(`
    SELECT device_id, last_seen, queue_depth, cpu_pct, status
    FROM devices
    ORDER BY device_id ASC
  `);

  const insertCommandLogStmt = db.prepare(`
    INSERT INTO commands_log (ts, device_id, cmd, status)
    VALUES (?, ?, ?, ?)
  `);

  const insertAlertStmt = db.prepare(`
    INSERT INTO alerts (ts, type, detail)
    VALUES (?, ?, ?)
  `);

  const listAlertsStmt = db.prepare(`
    SELECT id, ts, type, detail
    FROM alerts
    ORDER BY id DESC
    LIMIT ?
  `);

  return {
    raw: db,

    insertEvent(envelope, sizeBytes, receivedAt = new Date().toISOString()) {
      const info = insertEventStmt.run({
        event_id: envelope.event_id,
        device_id: envelope.device_id,
        created_at: envelope.created_at,
        seq: envelope.seq,
        iv: envelope.iv,
        ct: envelope.ct,
        size_bytes: sizeBytes,
        received_at: receivedAt,
      });
      return { inserted: info.changes === 1, received_at: receivedAt, size_bytes: sizeBytes };
    },

    listEvents({ limit = 100, since = null } = {}) {
      const clamped = Math.max(1, Math.min(500, Number(limit) || 100));
      return listEventsStmt.all({ since: since || null, limit: clamped });
    },

    recordAnchor({ device_id, seq, row_hash, anchored_at = new Date().toISOString() }) {
      const existing = getAnchorStmt.get(device_id, seq);
      if (existing) {
        if (existing.row_hash === row_hash) {
          return { status: "duplicate", anchor: existing };
        }
        return { status: "conflict", existing };
      }
      insertAnchorStmt.run(device_id, seq, row_hash, anchored_at);
      return {
        status: "inserted",
        anchor: { device_id, seq, row_hash, anchored_at },
      };
    },

    listAnchors(deviceId = null) {
      return deviceId ? listAnchorsByDeviceStmt.all(deviceId) : listAllAnchorsStmt.all();
    },

    upsertHeartbeat({ device_id, ts, queue_depth = 0, cpu_pct = 0 }) {
      const prev = getDeviceStmt.get(device_id);
      const lastSeen = Number.isFinite(Number(ts)) ? Number(ts) : Date.now();
      const row = {
        device_id,
        last_seen: lastSeen,
        queue_depth: Number(queue_depth) || 0,
        cpu_pct: Number(cpu_pct) || 0,
        status: "online",
      };
      upsertDeviceStmt.run(row);
      return { device: row, statusChanged: !prev || prev.status !== "online" };
    },

    markDeviceOffline(deviceId) {
      markOfflineStmt.run(deviceId);
    },

    listOnlineDevices() {
      return listOnlineDevicesStmt.all();
    },

    listDevices() {
      return listDevicesStmt.all();
    },

    logCommand({ ts = Date.now(), device_id, cmd, status }) {
      insertCommandLogStmt.run(ts, device_id, cmd, status);
    },

    insertAlert({ ts = Date.now(), type, detail }) {
      const info = insertAlertStmt.run(ts, type, detail);
      return { id: Number(info.lastInsertRowid), ts, type, detail };
    },

    listAlerts(limit = 50) {
      return listAlertsStmt.all(Math.max(1, Math.min(200, Number(limit) || 50)));
    },

    close() {
      db.close();
    },
  };
}
