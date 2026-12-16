// Live scores and player stats for the Game day tab, between the hourly runs.
//
// GET /api/gameday?g=SPORT|EVENT|YYYYMMDD,...&w=STATION|SINCE,...
//   -> {"at": "...", "games": {"SPORT|EVENT": {...}}, "highs": {STATION: {...}}}
//
// Reads public data only: ESPN's scoreboards and game summaries, and the
// National Weather Service's station readings. It sends no key and can't place,
// change or cancel a bet. Cloudflare Access protects this route the same way it
// protects the page.
const ESPN = "https://site.api.espn.com/apis/site/v2/sports";
const NWS = "https://api.weather.gov/stations";
const SPORTS = {
  "basketball/nba": null,
  "football/nfl": null,
  "hockey/nhl": null,
  "football/college-football": "80",
  "basketball/mens-college-basketball": "50",
  "basketball/womens-college-basketball": "50",
};
const EVENT = /^\d{1,12}$/;
const DAY = /^\d{8}$/;
const STATION = /^[A-Z0-9]{3,5}$/;
const SINCE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
// 36 games + 2 football scoreboards + 8 weather stations stays under Cloudflare's 50 fetches a request.
const MAX_GAMES = 36;
const MAX_STATIONS = 8;
const UA = { accept: "application/json", "user-agent": "kalshi-weather-page (read-only)" };

function answer(body, status, cache) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": cache ? "private, max-age=25" : "no-store",
    },
  });
}

async function getJson(url, headers) {
  try {
    const r = await fetch(url, { headers: headers || UA });
    if (!r.ok) return null;
    return await r.json();
  } catch (e) {
    return null;
  }
}

function num(x) {
  if (x === undefined || x === null || x === "" || x === "--") return null;
  const s = String(x);
  const v = Number(s.includes("-") && !s.startsWith("-") ? s.split("-")[0] : s);
  return Number.isFinite(v) ? v : null;
}

// ESPN stat keys -> short names the page uses.
const BASKET = {
  minutes: "min", points: "points", rebounds: "rebounds", assists: "assists",
  "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "threes", fouls: "pf",
};
const FOOT = {
  "passing|passingYards": "passing_yards", "rushing|rushingYards": "rushing_yards",
  "receiving|receivingYards": "receiving_yards", "receiving|receptions": "receptions",
};

function players(sum, sport) {
  const out = [];
  const basket = sport.startsWith("basketball/");
  for (const team of (sum.boxscore || {}).players || []) {
    const tid = String((team.team || {}).id || "");
    const byId = {};
    for (const grp of team.statistics || []) {
      const keys = grp.keys || [];
      for (const a of grp.athletes || []) {
        const ath = a.athlete || {};
        const id = String(ath.id || "");
        if (!id) continue;
        let p = byId[id];
        if (!p) {
          p = byId[id] = { id, n: ath.displayName || "", t: tid };
          if (a.starter) p.st = 1;
          if (a.didNotPlay) { p.dnp = 1; if (a.reason) p.why = String(a.reason).slice(0, 60); }
          if (a.ejected) p.ej = 1;
          if (a.active === false) p.inactive = 1;
          out.push(p);
        }
        const vals = a.stats || [];
        keys.forEach((k, i) => {
          const name = basket ? BASKET[k] : FOOT[(grp.name || "") + "|" + k];
          if (name) { const v = num(vals[i]); if (v !== null) p[name] = v; }
        });
      }
    }
  }
  return out;
}

function injuries(sum) {
  const out = [];
  for (const t of sum.injuries || []) {
    const tid = String((t.team || {}).id || "");
    for (const i of t.injuries || []) {
      const n = ((i.athlete || {}).displayName) || "";
      if (n) out.push({ n, t: tid, s: String(i.status || (i.type || {}).description || "").slice(0, 40) });
    }
  }
  return out;
}

function lastPlay(sum, names) {
  const plays = sum.plays || [];
  const p = plays.length ? plays[plays.length - 1] : null;
  if (!p) return null;
  const who = [];
  for (const x of p.participants || []) {
    const id = String(((x.athlete || {}).id) || "");
    if (names[id]) who.push(names[id]);
  }
  return { text: String(p.text || "").slice(0, 160), team: String((p.team || {}).id || ""), who: who.slice(0, 2) };
}

function status(st) {
  st = st || {};
  const t = st.type || {};
  return {
    state: t.state || null, done: !!t.completed, period: st.period || 0,
    clock: st.displayClock || "", secs: typeof st.clock === "number" ? st.clock : null,
    detail: t.shortDetail || t.detail || "",
  };
}

function scoresFrom(comp) {
  const s = {};
  for (const c of comp.competitors || []) {
    s[c.homeAway] = { id: String((c.team || {}).id || c.id || ""), score: num(c.score) };
  }
  return s;
}

function winProb(sum) {
  const w = sum.winprobability || [];
  const last = w.length ? w[w.length - 1] : null;
  return last && typeof last.homeWinPercentage === "number" ? last.homeWinPercentage : null;
}

async function game(sport, id, board) {
  const sum = await getJson(`${ESPN}/${sport}/summary?event=${id}`);
  if (!sum) return null;
  const comp = ((sum.header || {}).competitions || [])[0] || {};
  const g = Object.assign(status(comp.status), scoresFrom(comp));
  g.wp = winProb(sum);
  g.players = players(sum, sport);
  g.injuries = injuries(sum);
  const names = {};
  for (const p of g.players) names[p.id] = p.n;
  g.last = lastPlay(sum, names);
  // Football: who has the ball, and the down and distance, come from the scoreboard.
  const ev = board ? (board.events || []).find((e) => String(e.id) === id) : null;
  if (ev) {
    const c = (ev.competitions || [])[0] || {};
    const sit = c.situation || {};
    if (sit.possession) g.poss = String(sit.possession);
    if (sit.downDistanceText || sit.shortDownDistanceText) g.dd = String(sit.downDistanceText || sit.shortDownDistanceText).slice(0, 40);
    if (sit.isRedZone) g.rz = 1;
    const lp = sit.lastPlay;
    if (lp && lp.text) {
      g.last = {
        text: String(lp.text).slice(0, 160), team: String((lp.team || {}).id || ""),
        who: (lp.athletesInvolved || []).map((a) => a.displayName || a.shortName || "").filter(Boolean).slice(0, 2),
      };
    }
    if (!g.state) Object.assign(g, status(ev.status), scoresFrom(c));
  }
  return g;
}

async function high(station, since) {
  const d = await getJson(`${NWS}/${station}/observations?start=${encodeURIComponent(since)}`,
    { accept: "application/geo+json", "user-agent": UA["user-agent"] });
  if (!d) return null;
  let hi = null, at = null, last = null;
  for (const f of d.features || []) {
    const p = f.properties || {};
    const t = p.temperature || {};
    if (typeof t.value !== "number") continue;
    const v = String(t.unitCode || "").includes("degC") ? t.value * 9 / 5 + 32 : t.value;
    if (hi === null || v > hi) { hi = v; at = p.timestamp || null; }
    if (!last || (p.timestamp || "") > last.at) last = { v, at: p.timestamp || "" };
  }
  return hi === null ? null : { hi: Math.round(hi * 10) / 10, at, now: last ? Math.round(last.v * 10) / 10 : null };
}

export async function onRequestGet({ request }) {
  const url = new URL(request.url);
  const asked = (url.searchParams.get("g") || "").split(",").map((s) => s.trim()).filter(Boolean);
  const games = [];
  const seen = new Set();
  for (const a of asked) {
    const [sport, id, day] = a.split("|");
    if (!(sport in SPORTS) || !EVENT.test(id || "") || (day && !DAY.test(day))) continue;
    const k = sport + "|" + id;
    if (seen.has(k)) continue;
    seen.add(k);
    games.push({ sport, id, day: day || "" });
    if (games.length >= MAX_GAMES) break;
  }
  const stations = [];
  for (const a of (url.searchParams.get("w") || "").split(",").map((s) => s.trim()).filter(Boolean)) {
    const [st, since] = a.split("|");
    if (STATION.test(st || "") && SINCE.test(since || "") && !stations.some((x) => x.st === st)) stations.push({ st, since });
    if (stations.length >= MAX_STATIONS) break;
  }
  if (!games.length && !stations.length) return answer({ error: "nothing asked" }, 400, false);

  // One scoreboard per football league and day, for possession and down and distance.
  const boards = {};
  await Promise.all([...new Set(games.filter((g) => g.sport.startsWith("football/") && g.day).map((g) => g.sport + "|" + g.day))]
    .map(async (k) => {
      const [sport, day] = k.split("|");
      const grp = SPORTS[sport] ? `&groups=${SPORTS[sport]}` : "";
      boards[k] = await getJson(`${ESPN}/${sport}/scoreboard?dates=${day}&limit=400${grp}`);
    }));
  const out = { at: new Date().toISOString(), games: {}, highs: {} };
  await Promise.all(games.map(async (g) => {
    const r = await game(g.sport, g.id, boards[g.sport + "|" + g.day]);
    if (r) out.games[g.sport + "|" + g.id] = r;
  }));
  await Promise.all(stations.map(async (s) => {
    const r = await high(s.st, s.since);
    if (r) out.highs[s.st] = r;
  }));
  return answer(out, 200, true);
}
