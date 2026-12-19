import { test } from "node:test";
import assert from "node:assert/strict";

test("backend server exports blind-relay factory and self-check", async () => {
  const server = await import("../src/server.js");
  assert.equal(typeof server.assertBlindRelayEnv, "function");
  assert.equal(typeof server.createRelayServer, "function");
});
