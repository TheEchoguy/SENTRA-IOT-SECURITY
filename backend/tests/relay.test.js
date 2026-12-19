import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import request from "supertest";
import { io as ioClient } from "socket.io-client";

import { assertBlindRelayEnv, createRelayServer } from "../src/server.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const vectors = JSON.parse(readFileSync(join(__dirname, "../../contracts/test_vectors.json"), "utf8"));

const TEST_OPTS = {
  dbPath: ":memory:",
  jwtSecret: "test-jwt-secret",
  deviceApiKey: "test-device-key",
  adminUser: "admin",
  adminPass: "secret",
  staticDir: "__nonexistent__",
  monitorIntervalMs: 60_000,
  offlineTimeoutMs: 100,
  env: {},
};

function startRelay(extra = {}) {
  const relay = createRelayServer({ ...TEST_OPTS, ...extra });
  return new Promise((resolve) => {
    relay.httpServer.listen(0, "127.0.0.1", () => {
      const addr = relay.httpServer.address();
      resolve({ relay, url: `http://127.0.0.1:${addr.port}` });
    });
  });
}

async function login(app) {
  const res = await request(app)
    .post("/api/auth/login")
    .send({ username: "admin", password: "secret" })
    .expect(200);
  return res.body.token;
}

test("blind-relay startup self-check rejects master and vault keys in env", () => {
  assert.throws(
    () => assertBlindRelayEnv({ SENTRA_MASTER_KEY_B64: "abc123" }),
    /SENTRA_MASTER_KEY_B64/
  );
  assert.throws(
    () => assertBlindRelayEnv({ SENTRA_VAULT_KEY_B64: "xyz789" }),
    /SENTRA_VAULT_KEY_B64/
  );
  assert.doesNotThrow(() => assertBlindRelayEnv({ PORT: "3000" }));
});

test("auth failures return 401 for missing/bad JWT and device token", async () => {
  const { relay } = await startRelay();
  try {
    await request(relay.app).get("/api/health").expect(200, { ok: true });
    await request(relay.app).get("/api/events").expect(401);
    await request(relay.app).get("/api/events").set("Authorization", "Bearer bad").expect(401);
    await request(relay.app).post("/api/events").send(vectors.envelope).expect(401);
    await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "wrong")
      .send(vectors.envelope)
      .expect(401);
    await request(relay.app).get("/api/devices").expect(401);
    await request(relay.app).post("/api/commands").send({}).expect(401);
  } finally {
    await relay.close();
  }
});

test("idempotent POST /api/events (201 then 200) and schema rejection (400)", async () => {
  const { relay } = await startRelay();
  try {
    const token = await login(relay.app);

    // Invalid envelope rejected with 400
    await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .send({ bad: true })
      .expect(400);

    // First insert -> 201
    const first = await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .send(vectors.envelope)
      .expect(201);
    assert.equal(first.body.duplicate, false);

    // Duplicate -> 200
    const dup = await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .send(vectors.envelope)
      .expect(200);
    assert.equal(dup.body.duplicate, true);

    // Listed via JWT with size_bytes and received_at
    const list = await request(relay.app)
      .get("/api/events?limit=10")
      .set("Authorization", `Bearer ${token}`)
      .expect(200);
    assert.equal(list.body.events.length, 1);
    assert.ok(list.body.events[0].size_bytes > 0);
    assert.ok(list.body.events[0].received_at);
  } finally {
    await relay.close();
  }
});

test("anchor append, duplicate 200, conflict 409 creates alert", async () => {
  const { relay } = await startRelay();
  try {
    const token = await login(relay.app);
    const hashA = "a".repeat(64);
    const hashB = "b".repeat(64);

    await request(relay.app)
      .post("/api/anchors")
      .set("X-Device-Token", "test-device-key")
      .send({ device_id: "sentra-edge-01", seq: 1, row_hash: hashA })
      .expect(201);

    await request(relay.app)
      .post("/api/anchors")
      .set("X-Device-Token", "test-device-key")
      .send({ device_id: "sentra-edge-01", seq: 1, row_hash: hashA })
      .expect(200);

    await request(relay.app)
      .post("/api/anchors")
      .set("X-Device-Token", "test-device-key")
      .send({ device_id: "sentra-edge-01", seq: 1, row_hash: hashB })
      .expect(409);

    const anchorsRes = await request(relay.app)
      .get("/api/anchors?device_id=sentra-edge-01")
      .set("X-Device-Token", "test-device-key")
      .expect(200);
    assert.equal(anchorsRes.body.anchors.length, 1);
    assert.equal(anchorsRes.body.anchors[0].row_hash, hashA);

    const devicesRes = await request(relay.app)
      .get("/api/devices")
      .set("Authorization", `Bearer ${token}`)
      .expect(200);
    assert.ok(devicesRes.body.alerts.some((a) => a.type === "anchor_conflict"));
  } finally {
    await relay.close();
  }
});

test("offline monitor marks device offline after timeout and creates alert", async () => {
  const { relay } = await startRelay({ offlineTimeoutMs: 50 });
  try {
    const token = await login(relay.app);
    const pastTs = Date.now() - 200;

    await request(relay.app)
      .post("/api/heartbeat")
      .set("X-Device-Token", "test-device-key")
      .send({ device_id: "sentra-edge-01", ts: pastTs, uptime_s: 12, queue_depth: 0, cpu_pct: 1.2 })
      .expect(200);

    const marked = relay.monitor.checkOnce(Date.now());
    assert.equal(marked.length, 1);
    assert.equal(marked[0].status, "offline");

    const res = await request(relay.app)
      .get("/api/devices")
      .set("Authorization", `Bearer ${token}`)
      .expect(200);
    assert.equal(res.body.devices[0].status, "offline");
    assert.ok(res.body.alerts.some((a) => a.type === "offline"));
  } finally {
    await relay.close();
  }
});

test("command relay over Socket.io forwards command to /device and command:ack to /dash", async () => {
  const { relay, url } = await startRelay();
  let devSock;
  let dashSock;
  try {
    const token = await login(relay.app);

    devSock = ioClient(`${url}/device`, {
      auth: { token: "test-device-key", device_id: "sentra-edge-01" },
      transports: ["websocket"],
    });
    dashSock = ioClient(`${url}/dash`, {
      auth: { token },
      transports: ["websocket"],
    });

    await Promise.all([
      new Promise((resolve, reject) => {
        devSock.once("connect", resolve);
        devSock.once("connect_error", reject);
      }),
      new Promise((resolve, reject) => {
        dashSock.once("connect", resolve);
        dashSock.once("connect_error", reject);
      }),
    ]);

    const ackPromise = new Promise((resolve) => {
      dashSock.once("command:ack", resolve);
    });

    const receivedCmdPromise = new Promise((resolve) => {
      devSock.once("command", (cmd) => {
        devSock.emit("ack", { nonce: cmd.nonce, cmd: cmd.cmd, accepted: true, reason: null });
        resolve(cmd);
      });
    });

    await request(relay.app)
      .post("/api/commands")
      .set("Authorization", `Bearer ${token}`)
      .send({ device_id: "sentra-edge-01", command: vectors.command })
      .expect(202);

    const relayedCmd = await receivedCmdPromise;
    const forwardedAck = await ackPromise;

    assert.equal(relayedCmd.nonce, vectors.command.nonce);
    assert.equal(forwardedAck.device_id, "sentra-edge-01");
    assert.equal(forwardedAck.accepted, true);
    assert.equal(forwardedAck.cmd, vectors.command.cmd);
  } finally {
    if (devSock) devSock.disconnect();
    if (dashSock) dashSock.disconnect();
    await relay.close();
  }
});

test("POST /api/events rejects plaintext category field and stores ciphertext only", async () => {
  const { relay } = await startRelay();
  try {
    await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .send({ ...vectors.envelope, category: "package_delivery" })
      .expect(400);

    await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .send(vectors.envelope)
      .expect(201);

    const rows = relay.db.raw.prepare("SELECT * FROM events").all();
    assert.equal(rows.length, 1);
    assert.equal(rows[0].ct, vectors.envelope.ct);
    assert.ok(!JSON.stringify(rows[0]).includes("package_delivery"));
  } finally {
    await relay.close();
  }
});

test("login rate limiting returns 429 and oversized JSON returns clean 413 without stack trace", async () => {
  const { relay } = await startRelay();
  try {
    const codes = [];
    for (let i = 0; i < 20; i += 1) {
      const r = await request(relay.app)
        .post("/api/auth/login")
        .send({ username: "admin", password: `wrong-${i}` });
      codes.push(r.status);
    }
    assert.ok(codes.includes(429), `expected 429 in ${JSON.stringify(codes)}`);

    const big = await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .set("Content-Type", "application/json")
      .send('{"x":"' + "A".repeat(3 * 1024 * 1024) + '"}')
      .expect(413);
    assert.equal(big.body.error, "payload_too_large");
    assert.ok(!big.text.includes("node_modules"));

    const bad = await request(relay.app)
      .post("/api/events")
      .set("X-Device-Token", "test-device-key")
      .set("Content-Type", "application/json")
      .send("{bad")
      .expect(400);
    assert.equal(bad.body.error, "malformed_json");
  } finally {
    await relay.close();
  }
});
