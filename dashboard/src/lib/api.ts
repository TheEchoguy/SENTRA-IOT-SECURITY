/**
 * Typed HTTP and Socket.io /dash client for the SENTRA blind-relay backend.
 * NOTE: The master key is NEVER transmitted by any function in this module.
 */

import { io, type Socket } from "socket.io-client";
import type { SentraCommand } from "./crypto";
import type { AlertInfo, DeviceInfo, StoredEnvelope } from "./types";

export async function login(username: string, password: string): Promise<string> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    throw new Error("Invalid username or password");
  }
  const data = (await res.json()) as { token: string };
  return data.token;
}

export async function fetchEvents(token: string, limit = 100): Promise<StoredEnvelope[]> {
  const res = await fetch(`/api/events?limit=${encodeURIComponent(String(limit))}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch events (${res.status})`);
  }
  const data = (await res.json()) as { events: StoredEnvelope[] };
  return data.events;
}

export async function fetchDevices(
  token: string
): Promise<{ devices: DeviceInfo[]; alerts: AlertInfo[] }> {
  const res = await fetch("/api/devices", {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch devices (${res.status})`);
  }
  return (await res.json()) as { devices: DeviceInfo[]; alerts: AlertInfo[] };
}

export async function sendSignedCommand(
  token: string,
  deviceId: string,
  command: SentraCommand & { sig: string }
): Promise<{ ok: boolean; status: string; nonce: string }> {
  const res = await fetch("/api/commands", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ device_id: deviceId, command }),
  });
  const body = (await res.json().catch(() => ({}))) as {
    ok?: boolean;
    status?: string;
    nonce?: string;
    error?: string;
  };
  if (!res.ok) {
    throw new Error(body.error || `Command failed (${res.status})`);
  }
  return {
    ok: Boolean(body.ok),
    status: body.status || "relayed",
    nonce: body.nonce || command.nonce,
  };
}

export function connectDashSocket(token: string): Socket {
  return io("/dash", {
    auth: { token },
    transports: ["websocket", "polling"],
  });
}

export function randomNonceHex(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

// Keep export used by scaffold smoke test intact.
export const placeholder = true;
