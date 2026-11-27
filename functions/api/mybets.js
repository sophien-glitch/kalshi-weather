// Your own Kalshi bets, live, between the hourly runs.
//
// GET /api/mybets?since=<ms>  ->  {"at": "...", "fills": [...], "orders": [...]}
//
// Read only:
// - It sends GET requests only, to two of Kalshi's portfolio routes (your fills
//   and your waiting orders). There is no code here that can place, change or
//   cancel a bet.
// - The view-only key lives in Cloudflare as an encrypted secret that each
//   hourly run copies from GitHub. It is never sent to the page or logged.
// - It answers only a visit that Cloudflare Access has signed in: it checks
//   Access's signed token against your Access team's public keys and this
//   page's Access app. Anything else, including a visit to a copy of the page
//   that Access doesn't cover, gets "not signed in" and no data. If the run
//   couldn't find your Access settings, it answers "not set up" and nothing else.
const API = "https://api.elections.kalshi.com/trade-api/v2";
const MARKETS = API + "/markets";
const ALLOWED = new Set(["/portfolio/fills", "/portfolio/orders"]);
const TICKER = /^[A-Z0-9][A-Z0-9._-]{1,120}$/;
const DAY = 86400000;

function answer(body, status) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "private, no-store" },
  });
}

function b64url(s) {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

function cookie(request, name) {
  const all = request.headers.get("cookie") || "";
  for (const part of all.split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim();
  }
  return "";
}

// ---- Cloudflare Access: is this a signed-in visit? ----
let certs = { team: null, at: 0, keys: [] };

async function accessKeys(team, fresh) {
  if (!fresh && certs.team === team && Date.now() - certs.at < 3600000 && certs.keys.length) return certs.keys;
  const r = await fetch(`https://${team}/cdn-cgi/access/certs`, { headers: { accept: "application/json" } });
  if (!r.ok) throw new Error("certs");
  const d = await r.json();
  certs = { team, at: Date.now(), keys: d.keys || [] };
  return certs.keys;
}

// null when the visit is signed in, otherwise why not.
async function whyNotSignedIn(request, env) {
  const team = String(env.ACCESS_TEAM_DOMAIN || "").trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  const aud = String(env.ACCESS_AUD || "").trim();
  if (!team || !aud) return "not set up";
  const tok = request.headers.get("cf-access-jwt-assertion") || cookie(request, "CF_Authorization");
  const parts = (tok || "").split(".");
  if (parts.length !== 3) return "not signed in";
  let head, body;
  try {
    head = JSON.parse(new TextDecoder().decode(b64url(parts[0])));
    body = JSON.parse(new TextDecoder().decode(b64url(parts[1])));
  } catch (e) {
    return "not signed in";
  }
  if (head.alg !== "RS256" || !head.kid) return "not signed in";
  let keys;
  try {
    keys = await accessKeys(team, false);
    if (!keys.some((k) => k.kid === head.kid)) keys = await accessKeys(team, true); // keys rotate
  } catch (e) {
    return "couldn't check the sign-in";
  }
  const jwk = keys.find((k) => k.kid === head.kid);
  if (!jwk) return "not signed in";
  let ok = false;
  try {
    const key = await crypto.subtle.importKey("jwk", { kty: jwk.kty, n: jwk.n, e: jwk.e, alg: "RS256", ext: true },
      { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
    ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64url(parts[2]),
      new TextEncoder().encode(parts[0] + "." + parts[1]));
  } catch (e) {
    ok = false;
  }
  if (!ok) return "not signed in";
  const now = Date.now() / 1000;
  if (!body.exp || body.exp < now) return "not signed in";
  if (body.nbf && body.nbf > now + 60) return "not signed in";
  if (body.iss !== `https://${team}`) return "not signed in";
  const auds = Array.isArray(body.aud) ? body.aud : [body.aud];
  if (!auds.includes(aud)) return "not signed in";
  return null;
}

// ---- Kalshi: signed GETs to the two read-only routes ----
let signer = null;

function pemBody(pem) {
  const b = String(pem || "").replace(/\\n/g, "\n").replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
  return Uint8Array.from(atob(b), (c) => c.charCodeAt(0));
}

async function getSigner(env) {
  if (signer) return signer;
  const der = pemBody(env.KALSHI_PRIVATE_KEY_PKCS8);
  if (String(env.KALSHI_KEY_TYPE || "rsa") === "ed25519") {
    const key = await crypto.subtle.importKey("pkcs8", der, { name: "Ed25519" }, false, ["sign"]);
    signer = (data) => crypto.subtle.sign({ name: "Ed25519" }, key, data);
  } else {
    const key = await crypto.subtle.importKey("pkcs8", der, { name: "RSA-PSS", hash: "SHA-256" }, false, ["sign"]);
    signer = (data) => crypto.subtle.sign({ name: "RSA-PSS", saltLength: 32 }, key, data);
  }
  return signer;
}

async function kalshiGet(env, path, params) {
  if (!ALLOWED.has(path)) throw new Error("not a read-only route");
  const sign = await getSigner(env);
  const ts = String(Date.now());
  const url = new URL(API + path);
  for (const [k, v] of Object.entries(params)) url.searchParams.set(k, String(v));
  const sig = new Uint8Array(await sign(new TextEncoder().encode(ts + "GET" + url.pathname)));
  let s = "";
  for (const b of sig) s += String.fromCharCode(b);
  const r = await fetch(url.toString(), {
    method: "GET",
    headers: {
      accept: "application/json", "user-agent": "kalshi-weather-page",
      "KALSHI-ACCESS-KEY": String(env.KALSHI_API_KEY_ID).trim(),
      "KALSHI-ACCESS-TIMESTAMP": ts, "KALSHI-ACCESS-SIGNATURE": btoa(s),
    },
  });
  if (!r.ok) throw new Error(`Kalshi answered ${r.status}`);
  return r.json();
}

function num(v) {
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
}

// The side and action of a fill, as the app's Python side reads them.
function sideAction(f) {
  if ((f.side === "yes" || f.side === "no") && (f.action === "buy" || f.action === "sell")) {
    return [f.side, f.action];
  }
  if (f.outcome_side === "yes" || f.outcome_side === "no") return [f.outcome_side, "buy"];
  return [null, null];
}

function yesPrice(x) {
  const y = x.yes_price_dollars;
  if (y !== undefined && y !== null && y !== "") return num(y);
  const n = x.no_price_dollars;
  if (n !== undefined && n !== null && n !== "") return 1 - num(n);
  if (x.yes_price !== undefined && x.yes_price !== null) return num(x.yes_price) / 100;
  return null;
}

async function titles(tickers) {
  const out = {};
  const list = [...new Set(tickers)].filter((t) => TICKER.test(t)).slice(0, 100);
  if (!list.length) return out;
  try {
    const r = await fetch(`${MARKETS}?limit=200&tickers=${list.map(encodeURIComponent).join(",")}`,
      { headers: { accept: "application/json", "user-agent": "kalshi-weather-page" } });
    if (!r.ok) return out;
    const d = await r.json();
    for (const m of d.markets || []) {
      let t = m.title || "";
      const sub = m.yes_sub_title || "";
      if (sub && !t.toLowerCase().includes(sub.toLowerCase())) t = t ? `${t} · ${sub}` : sub;
      out[m.ticker] = t.slice(0, 200);
    }
  } catch (e) {
    // Titles are a nicety; the ticker stands in.
  }
  return out;
}

export async function onRequestGet({ request, env }) {
  const why = await whyNotSignedIn(request, env);
  if (why === "not set up") return answer({ error: why }, 503);
  if (why) return answer({ error: why }, 403);
  if (!env.KALSHI_API_KEY_ID || !env.KALSHI_PRIVATE_KEY_PKCS8) return answer({ error: "not set up" }, 503);

  const now = Date.now();
  let since = Number(new URL(request.url).searchParams.get("since"));
  if (!Number.isFinite(since) || since <= 0) since = now - DAY;
  since = Math.min(Math.max(since, now - 3 * DAY), now);

  let fillsData, ordersData;
  try {
    [fillsData, ordersData] = await Promise.all([
      kalshiGet(env, "/portfolio/fills", { min_ts: Math.floor(since / 1000), limit: 200 }),
      kalshiGet(env, "/portfolio/orders", { status: "resting", limit: 200 }),
    ]);
  } catch (e) {
    return answer({ error: "Kalshi didn't answer" }, 502);
  }

  const fills = [];
  for (const f of fillsData.fills || []) {
    const tk = String(f.ticker || f.market_ticker || "").toUpperCase();
    const [side, action] = sideAction(f);
    const y = yesPrice(f);
    const at = Date.parse(f.created_time || "") || (f.ts ? num(f.ts) * (num(f.ts) > 1e11 ? 1 : 1000) : 0);
    if (!tk || !side || y === null || !at || at < since) continue;
    fills.push({ tk, side, action, n: num(f.count_fp || f.count), price: side === "yes" ? y : 1 - y, at });
  }
  const orders = [];
  for (const o of ordersData.orders || []) {
    const tk = String(o.ticker || "").toUpperCase();
    const side = o.side, action = o.action;
    const left = num(o.remaining_count_fp || o.remaining_count);
    const at = Date.parse(o.created_time || "") || 0;
    if (!tk || (side !== "yes" && side !== "no") || (action !== "buy" && action !== "sell") || left <= 0) continue;
    if (at && at < since) continue;
    const y = yesPrice(o);
    orders.push({ tk, side, action, n: left, price: y === null ? null : (side === "yes" ? y : 1 - y), at });
  }
  const names = await titles([...fills, ...orders].map((x) => x.tk));
  for (const x of [...fills, ...orders]) x.title = names[x.tk] || x.tk;
  return answer({ at: new Date(now).toISOString(), since, fills, orders }, 200);
}
