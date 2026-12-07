// Update timer: a small Cloudflare Worker that starts the app's hourly update.
// GitHub's own schedule sometimes skips hours (it skipped 4 of 10 on Dec 7), so
// this starts each update on time instead. It only asks GitHub to run the
// "Kalshi weather" workflow. It never touches Kalshi and can't place a bet.
//
// It needs one secret, GH_TOKEN: a GitHub key that may only start this repo's
// workflows. The "Update timer" workflow copies it from the DISPATCH_TOKEN
// repository secret, so it's never written in a file.

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(startUpdate(env, event.cron));
  },
};

export async function startUpdate(env, cron) {
  if (!env.GH_TOKEN) {
    console.log("No GH_TOKEN secret yet, so no update started.");
    return 0;
  }
  const url = `https://api.github.com/repos/${env.REPO}/actions/workflows/${env.WORKFLOW}/dispatches`;
  const r = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "kalshi-picks-timer",
    },
    body: JSON.stringify({ ref: "main", inputs: { scorecard_only: "false", timer: "true" } }),
  });
  if (r.status === 204) {
    console.log(`Started an update (${cron}).`);
  } else {
    // GitHub's answer says why (an expired key, say). It never contains the key.
    console.log(`GitHub answered ${r.status}: ${(await r.text()).slice(0, 300)}`);
  }
  return r.status;
}
