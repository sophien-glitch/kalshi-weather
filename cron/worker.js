// Backup timer for the app's updates (Cloudflare Worker, cron trigger only).
// GitHub skips some scheduled runs on busy days, sometimes a whole hour. Each slot,
// this checks whether an update of kalshi.yml started on main since the slot began
// (any run that wasn't cancelled or skipped), and if none did, starts one the same
// way the "Run workflow" button does. It reads and starts runs only: it changes no
// code and touches nothing at Kalshi. The GitHub key (GH_TOKEN) is a Worker secret
// that only you add in Cloudflare; it needs Actions read and write on this one repo.
//
// Dec 15 (on her yes): on Dec 15 at 6:40 AM ET GitHub took the backup's start request
// but never made the run, so nothing updated until 7:20. Now each start is checked:
// the timer waits, looks for the new run, and asks again up to 3 times. If no update
// gets going, or the last update stopped with an error, or GitHub turns the key down,
// it sends a phone alert through the free ntfy app, to the private topic name you add
// in Cloudflare as the Worker secret NTFY_TOPIC. Without that secret it only logs.

export const REPO = "sophien-glitch/kalshi-weather";
const SKIPPED = new Set(["cancelled", "startup_failure", "skipped"]);
const FAILED = new Set(["failure", "timed_out", "startup_failure"]);
const TRIES = 3;
// Dec 20 (her "Both"): the timer checks every 30 minutes, at :15 and :45, so a skipped
// update is caught about 15 minutes into its slot instead of 40 (on Dec 20 GitHub skipped
// its noon tries and the page stayed on the 11:09 AM update until 12:40 PM).
export const CHECK_EVERY = 30;

// Same slots as kalshi.yml: hourly, but half-hourly 00:00-04:59 UTC (7-11 PM ET in winter).
export function slotStart(now) {
  const s = new Date(now);
  s.setUTCSeconds(0, 0);
  const half = s.getUTCHours() <= 4 && s.getUTCMinutes() >= 30;
  s.setUTCMinutes(half ? 30 : 0);
  return s;
}

export function slotMinutes(now) {
  return new Date(now).getUTCHours() <= 4 ? 30 : 60;
}

export function needsRun(runs, now) {
  const since = slotStart(now);
  return !(runs || []).some(
    (r) => new Date(r.created_at) >= since && !SKIPPED.has(r.conclusion)
  );
}

// The newest update that finished, if it stopped with an error since the last check.
// One alert per failed update: only failures that finished since the previous check.
export function newFailure(runs, now) {
  const done = (runs || [])
    .filter((r) => r.status === "completed" && r.conclusion !== "cancelled" && r.conclusion !== "skipped")
    .sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
  const last = done[0];
  if (!last || !FAILED.has(last.conclusion)) return null;
  const ended = new Date(last.updated_at || last.created_at);
  return now - ended <= CHECK_EVERY * 60 * 1000 ? last : null;
}

// "6:40 AM" in New York time, for the alert text.
export function eastern(t) {
  return new Date(t).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function alert(env, title, text) {
  console.log(`ALERT: ${title} ${text}`);
  if (!env.NTFY_TOPIC) return false;
  try {
    const res = await fetch(`https://ntfy.sh/${encodeURIComponent(env.NTFY_TOPIC)}`, {
      method: "POST",
      headers: { Title: title, Tags: "warning", Click: env.PAGE_URL || "https://kalshi-weather.pages.dev/" },
      body: text,
    });
    console.log(`Alert sent: ntfy answered ${res.status}.`);
    return res.ok;
  } catch (e) {
    console.log(`Alert not sent: ${e}`);
    return false;
  }
}

export async function check(env, now, opts = {}) {
  const wait = opts.wait ?? 30000;
  const when = eastern(now);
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
  const list = async () => {
    const res = await fetch(`${base}/runs?branch=main&per_page=20`, { headers });
    console.log(`Listing runs: GitHub answered ${res.status}.`);
    return res.ok ? (await res.json()).workflow_runs || [] : res.status;
  };
  let runs = await list();
  if (typeof runs === "number") {
    const key = runs === 401 || runs === 403;
    await alert(env, "Edge Piece backup check couldn't reach GitHub",
      key ? `At ${when} GitHub turned down the backup timer's key (answer ${runs}). It may have expired. ` +
            "Until it's replaced, missed updates won't be restarted."
          : `At ${when} GitHub answered ${runs} when the backup timer checked for updates.`);
    return "error";
  }
  const failed = newFailure(runs, now);
  if (failed) {
    await alert(env, "Edge Piece update stopped with an error",
      `The update that started at ${eastern(failed.created_at)} stopped with an error, so your page didn't refresh then.`);
  }
  if (!needsRun(runs, now)) {
    console.log("An update already started this slot.");
    return failed ? "failed" : "ran";
  }
  let last = "";
  for (let i = 1; i <= TRIES; i++) {
    const go = await fetch(`${base}/dispatches`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ ref: "main" }),
    });
    last = go.status;
    console.log(`No update this slot, try ${i}: GitHub answered ${go.status}.`);
    await sleep(wait);
    runs = await list();
    if (typeof runs !== "number" && !needsRun(runs, now)) {
      console.log(`Update started on try ${i}.`);
      return "started";
    }
  }
  await alert(env, "Edge Piece missed an update",
    `GitHub didn't start the update for the ${eastern(slotStart(now))} slot, and the backup timer's ${TRIES} tries ` +
    `didn't get one going either (last answer ${last}). Your page still shows the last update. ` +
    "The next check will try again.");
  return "missed";
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(check(env, new Date(event.scheduledTime)));
  },
};
