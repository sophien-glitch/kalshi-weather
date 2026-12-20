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

// Dec 15: GitHub took the start request at 11:40 UTC but never made the run.
import { check, newFailure, eastern } from "./worker.js";

function fakeGitHub(answers) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), method: init.method || "GET", headers: init.headers || {}, body: init.body });
    const a = answers(String(url), init, calls);
    return { ok: a.status < 300, status: a.status, json: async () => a.body };
  };
  return calls;
}

test("checks the start went through and alerts after 3 tries that don't", async () => {
  const now = new Date("2026-12-15T11:40:00Z");
  const calls = fakeGitHub((url) =>
    url.includes("ntfy.sh") ? { status: 200 } :
    url.endsWith("/dispatches") ? { status: 204 } :
    { status: 200, body: { workflow_runs: [{ created_at: "2026-12-15T08:33:15Z", status: "completed", conclusion: "success" }] } });
  const r = await check({ GH_TOKEN: "x", NTFY_TOPIC: "my-topic" }, now, { wait: 0 });
  assert.equal(r, "missed");
  assert.equal(calls.filter((c) => c.url.endsWith("/dispatches")).length, 3);
  const a = calls.find((c) => c.url.includes("ntfy.sh"));
  assert.ok(a.url.endsWith("/my-topic"));
  assert.match(a.body, /6:00 AM slot/);
});

test("stops asking once the new update shows up", async () => {
  const now = new Date("2026-12-15T11:40:00Z");
  let started = false;
  const calls = fakeGitHub((url) => {
    if (url.endsWith("/dispatches")) { started = true; return { status: 204 }; }
    if (url.includes("ntfy.sh")) return { status: 200 };
    return { status: 200, body: { workflow_runs: started ? [{ created_at: "2026-12-15T11:40:05Z", status: "queued", conclusion: null }] : [] } };
  });
  assert.equal(await check({ GH_TOKEN: "x", NTFY_TOPIC: "t" }, now, { wait: 0 }), "started");
  assert.equal(calls.filter((c) => c.url.endsWith("/dispatches")).length, 1);
  assert.equal(calls.filter((c) => c.url.includes("ntfy.sh")).length, 0);
});

test("a turned-down key sends an alert and starts nothing", async () => {
  const calls = fakeGitHub((url) => url.includes("ntfy.sh") ? { status: 200 } : { status: 401 });
  assert.equal(await check({ GH_TOKEN: "x", NTFY_TOPIC: "t" }, new Date("2026-12-15T11:40:00Z"), { wait: 0 }), "error");
  assert.equal(calls.filter((c) => c.url.endsWith("/dispatches")).length, 0);
  assert.match(calls.find((c) => c.url.includes("ntfy.sh")).body, /key/);
});

test("no alert topic yet: it still tries, and only logs", async () => {
  const calls = fakeGitHub((url) => url.endsWith("/dispatches") ? { status: 204 } : { status: 200, body: { workflow_runs: [] } });
  assert.equal(await check({ GH_TOKEN: "x" }, new Date("2026-12-15T11:40:00Z"), { wait: 0 }), "missed");
  assert.equal(calls.filter((c) => c.url.includes("ntfy.sh")).length, 0);
});

test("a failed update alerts once, in the check right after it ends", () => {
  const runs = [{ created_at: "2026-12-15T14:07:00Z", updated_at: "2026-12-15T14:20:00Z", status: "completed", conclusion: "failure" }];
  assert.ok(newFailure(runs, new Date("2026-12-15T14:40:00Z")));
  assert.equal(newFailure(runs, new Date("2026-12-15T15:40:00Z")), null);
  const fixed = [{ created_at: "2026-12-15T14:22:00Z", updated_at: "2026-12-15T14:30:00Z", status: "completed", conclusion: "success" }, ...runs];
  assert.equal(newFailure(fixed, new Date("2026-12-15T14:40:00Z")), null);
  const cancelled = [{ created_at: "2026-12-15T14:22:00Z", status: "completed", conclusion: "cancelled" }, ...runs];
  assert.ok(newFailure(cancelled, new Date("2026-12-15T14:40:00Z")));
});

test("alert times read in New York time", () => {
  assert.equal(eastern(new Date("2026-12-15T11:40:00Z")), "6:40 AM");
});

// Dec 20 (her "Both"): checks every 30 minutes, at :15 and :45.
test("a skipped hour is caught at :15, and the :45 check leaves it alone", () => {
  const at15 = new Date("2026-12-20T17:15:00Z");
  const runs = [{ created_at: "2026-12-20T16:09:09Z", conclusion: "success" }];
  assert.equal(needsRun(runs, at15), true);
  const started = [{ created_at: "2026-12-20T17:15:04Z", conclusion: null }, ...runs];
  assert.equal(needsRun(started, new Date("2026-12-20T17:45:00Z")), false);
});

test("each failed update alerts once with checks 30 minutes apart", () => {
  const runs = [{ created_at: "2026-12-15T14:07:00Z", updated_at: "2026-12-15T14:20:00Z", status: "completed", conclusion: "failure" }];
  assert.ok(newFailure(runs, new Date("2026-12-15T14:45:00Z")));
  assert.equal(newFailure(runs, new Date("2026-12-15T15:15:00Z")), null);
});

test("the timer's schedule is every :15 and :45 while the app runs", async () => {
  const { readFile } = await import("node:fs/promises");
  const toml = await readFile(new URL("./wrangler.toml", import.meta.url), "utf8");
  assert.match(toml, /crons = \["15,45 0-6,11-23 \* \* \*"\]/);
});
