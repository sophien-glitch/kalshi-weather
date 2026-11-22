// Live prices for the page, between the hourly runs.
//
// GET /api/prices?t=TICKER1,TICKER2,...  ->  {"at": "...", "prices": {TICKER: {...}}}
//
// Reads Kalshi's public market data only. It sends no key and can't place,
// change or cancel a bet. Cloudflare Access protects this route the same way
// it protects the page.
const KALSHI = "https://api.elections.kalshi.com/trade-api/v2/markets";
const TICKER = /^[A-Z0-9][A-Z0-9._-]{1,120}$/;
const MAX = 200;

function dollars(m, name) {
  const d = m[name + "_dollars"];
  if (d !== undefined && d !== null && d !== "") return Number(d);
  const c = m[name];
  return c === undefined || c === null ? null : Number(c) / 100;
}

function answer(body, status, cache) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": cache ? "private, max-age=30" : "no-store",
    },
  });
}

export async function onRequestGet({ request }) {
  const url = new URL(request.url);
  const asked = (url.searchParams.get("t") || "").split(",").map((t) => t.trim()).filter(Boolean);
  const tickers = [...new Set(asked)].filter((t) => TICKER.test(t)).slice(0, MAX);
  if (!tickers.length) return answer({ error: "no tickers" }, 400, false);

  const prices = {};
  for (let i = 0; i < tickers.length; i += 100) {
    const part = tickers.slice(i, i + 100);
    const q = `${KALSHI}?limit=200&tickers=${part.map(encodeURIComponent).join(",")}`;
    let r;
    try {
      r = await fetch(q, { headers: { accept: "application/json", "user-agent": "kalshi-weather-page" } });
    } catch (e) {
      return answer({ error: "Kalshi didn't answer" }, 502, false);
    }
    if (!r.ok) return answer({ error: `Kalshi answered ${r.status}` }, 502, false);
    const data = await r.json();
    for (const m of data.markets || []) {
      prices[m.ticker] = {
        yb: dollars(m, "yes_bid"), ya: dollars(m, "yes_ask"),
        nb: dollars(m, "no_bid"), na: dollars(m, "no_ask"),
        status: m.status || null, result: m.result || null,
      };
    }
  }
  return answer({ at: new Date().toISOString(), prices }, 200, true);
}
