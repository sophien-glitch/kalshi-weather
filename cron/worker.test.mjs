import { test } from "node:test";
import assert from "node:assert/strict";
import { needsRun, slotStart } from "./worker.js";

test("hourly slot starts on the hour", () => {
  assert.equal(slotStart(new Date("2026-12-14T15:40:00Z")).toISOString(), "2026-12-14T15:00:00.000Z");
});

test("evening slots are half hours", () => {
  assert.equal(slotStart(new Date("2026-12-14T02:55:00Z")).toISOString(), "2026-12-14T02:30:00.000Z");
  assert.equal(slotStart(new Date("2026-12-14T02:25:00Z")).toISOString(), "2026-12-14T02:00:00.000Z");
});

test("starts one when nothing ran this slot", () => {
  const now = new Date("2026-12-14T15:40:00Z");
  assert.equal(needsRun([{ created_at: "2026-12-14T14:07:00Z", conclusion: "success" }], now), true);
  assert.equal(needsRun([], now), true);
});

test("a cancelled try alone doesn't count", () => {
  const now = new Date("2026-12-14T15:40:00Z");
  assert.equal(needsRun([{ created_at: "2026-12-14T15:07:00Z", conclusion: "cancelled" }], now), true);
});

test("a running or finished update this slot counts", () => {
  const now = new Date("2026-12-14T15:40:00Z");
  assert.equal(needsRun([{ created_at: "2026-12-14T15:22:00Z", conclusion: null }], now), false);
  assert.equal(needsRun([{ created_at: "2026-12-14T15:07:00Z", conclusion: "success" }], now), false);
});
