// Backup timer for the app's updates (Cloudflare Worker, cron trigger only).
// GitHub skips some scheduled runs on busy days, sometimes a whole hour. Each slot,
// this checks whether an update of kalshi.yml started on main since the slot began
// (any run that wasn't cancelled or skipped), and if none did, starts one the same
// way the "Run workflow" button does. It reads and starts runs only: it changes no
// code and touches nothing at Kalshi. The GitHub key (GH_TOKEN) is a Worker secret
// that only you add in Cloudflare; it needs Actions read and write on this one repo.

export const REPO = "sophien-glitch/kalshi-weather";
const SKIPPED = new Set(["cancelled", "startup_failure", "skipped"]);

// Same slots as kalshi.yml: hourly, but half-hourly 00:00-04:59 UTC (7-11 PM ET in winter).
export function slotStart(now) {
  const s = new Date(now);
  s.setUTCSeconds(0, 0);
  const half = s.getUTCHours() <= 4 && s.getUTCMinutes() >= 30;
  s.setUTCMinutes(half ? 30 : 0);
  return s;
}

export function needsRun(runs, now) {
  const since = slotStart(now);
  return !(runs || []).some(
    (r) => new Date(r.created_at) >= since && !SKIPPED.has(r.conclusion)
  );
}

async function check(env, now) {
  if (!env.GH_TOKEN) {
    console.log("No GitHub key yet (GH_TOKEN), so nothing to do.");
    return "no key";
  }
  const repo = env.REPO || REPO;
  const headers = {
    Authorization: `Bearer ${env.GH_TOKEN}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "kalshi-update-timer",
  };
  const base = `https://api.github.com/repos/${repo}/actions/workflows/kalshi.yml`;
  const res = await fetch(`${base}/runs?branch=main&per_page=20`, { headers });
  if (!res.ok) {
    console.log(`GitHub answered ${res.status} when listing runs.`);
    return "error";
  }
  const runs = (await res.json()).workflow_runs || [];
  if (!needsRun(runs, now)) {
    console.log("An update already started this slot.");
    return "ran";
  }
  const go = await fetch(`${base}/dispatches`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ ref: "main" }),
  });
  console.log(`No update this slot, started one: GitHub answered ${go.status}.`);
  return go.ok ? "started" : "error";
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(check(env, new Date(event.scheduledTime)));
  },
};
