"""Runs the Game day script in Node with a tiny stand-in for the page, to check what it counts.

Dec 15: at 7:32 PM she had 14 live college games with money on them, and Game day said
"7 bets in play · 13 not started". Bets placed after the update were added while the scores
were loading, so they waited for the next 30-second round and read "Not started" on live games;
a finished game (Siena) counted as in play. These checks hold the page to her open bets."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from kweather.gameday_page import GD_JS

HARNESS = r"""
const fs=require('fs');
function el(tag){const e={tag,children:[],classList:{add(){}},dataset:{},open:false,
  appendChild(c){this.children.push(c);return c},addEventListener(){},setAttribute(){},removeAttribute(){},style:{},insertBefore(c){this.children.unshift(c);return c},firstChild:null,querySelector(){return null},querySelectorAll(){return []}};
  Object.defineProperty(e,'textContent',{get(){return (e._t||'')+e.children.map(c=>c.textContent||'').join('')},
    set(v){e._t=v;if(v==='')e.children=[];}});return e;}
const inp=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const root=el('div'),stamp=el('p');
global.document={getElementById(id){return id==='gdroot'?root:id==='gddata'?{textContent:JSON.stringify(inp.data)}:id==='gdstamp'?stamp:null},
  createElement:el,createElementNS:(ns,tag)=>el(tag),createTextNode:t=>({textContent:t}),hidden:false,addEventListener(){},querySelector(){return null}};
global.window=global;
Date.now=()=>Date.parse(inp.now);
const ticks=[];global.setInterval=(f,ms)=>{if(ms===30000)ticks.push(f);return 0};
const asked=[];
global.fetch=(url)=>{const q=decodeURIComponent(url.split('g=')[1].split('&')[0]).split(',');asked.push(q);
  const games={};q.forEach(s=>{const [sp,id]=s.split('|');if(inp.live[sp+'|'+id])games[sp+'|'+id]=inp.live[sp+'|'+id];});
  const first=asked.length===1;
  return new Promise(r=>setTimeout(()=>r({ok:true,json:()=>Promise.resolve({games,highs:{}})}),first?60:0));};
eval(fs.readFileSync(process.argv[3],'utf8'));
setTimeout(()=>{window.kwGdAdd(inp.add);
  setTimeout(()=>{
    const tree=e=>({tag:e.tag,cls:e.className||'',data:Object.assign({},e.dataset||{}),text:e.textContent,
      kids:(e.children||[]).map(tree)});
    process.stdout.write(JSON.stringify({summary:root.children[0].textContent,asked,tree:tree(root)}));},200);},10);
"""


def team(i, name):
    return {"id": str(i), "abbr": name[:4].upper(), "name": name}


def game(sport, gid, start):
    return {"key": f"{sport}|{gid}", "sport": sport, "id": gid, "start": start, "date": "20261215",
            "league": "College", "home": team(1, "Home " + gid), "away": team(2, "Away " + gid)}


def score(state, home, away, period=2):
    return {"state": state, "done": state == "post", "period": period, "clock": "5:00", "secs": 300,
            "home": {"id": "1", "score": home}, "away": {"id": "2", "score": away}, "players": []}


def walk(e):
    yield e
    for k in e["kids"]:
        yield from walk(k)


def section(out, title):
    """The heading and what follows it up to the next heading."""
    kids = out["tree"]["kids"]
    for i, k in enumerate(kids):
        if k["tag"] == "h3" and k["text"].startswith(title):
            body = []
            for j in kids[i + 1:]:
                if j["tag"] == "h3":
                    break
                body.append(j)
            return {"title": k["text"], "body": body}
    raise AssertionError(f"no {title} section")


def rows(sec):
    out, group = [], None
    for k in sec["body"]:
        if k["cls"] == "grh":
            group = k["text"].split(" · ")[0]
        if k["cls"] == "grbox":
            for r in k["kids"]:
                clock = [e["text"] for e in walk(r) if e["cls"] == "grclock"][0]
                out.append({"group": group, "clock": clock, "el": r})
    return out


def mins(clock):
    if "overtime" in clock or "under a minute" in clock:
        return 0
    return int(clock.split("about ")[1].split(" min")[0])


W = "basketball/womens-college-basketball"
M = "basketball/mens-college-basketball"


@unittest.skipUnless(shutil.which("node"), "needs Node")
class LiveCounts(unittest.TestCase):
    def run_page(self, data, live, add):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "in.json"), "w") as f:
            json.dump({"data": data, "live": live, "add": add, "now": "2026-12-16T00:32:00Z"}, f)
        with open(os.path.join(d, "h.js"), "w") as f:
            f.write(HARNESS)
        with open(os.path.join(d, "gd.js"), "w") as f:
            f.write(GD_JS.strip()[len("<script>"):-len("</script>")])
        out = subprocess.run(["node", os.path.join(d, "h.js"), os.path.join(d, "in.json"), os.path.join(d, "gd.js")],
                             capture_output=True, text=True, timeout=30)
        shutil.rmtree(d, ignore_errors=True)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        return json.loads(out.stdout)

    def night(self):
        built = [game(W, "11", "2026-12-15T23:30Z"), game(M, "12", "2026-12-16T00:00Z"),
                 game(M, "13", "2026-12-15T22:00Z")]
        bets = [{"tk": "KXNCAAWBGAME-26DEC15AWAHOM-HOM", "side": "yes", "n": 1, "paid": 0.6, "kind": "winner",
                 "game": built[0]["key"], "mine": "home", "team": "Home", "label": "Home"},
                {"tk": "KXNCAAMBGAME-26DEC15AWBHOB-HOB", "side": "yes", "n": 2, "paid": 0.9, "kind": "winner",
                 "game": built[1]["key"], "mine": "home", "team": "Home", "label": "Home"},
                {"tk": "KXNCAAMBGAME-26DEC15SIEMONM-SIE", "side": "yes", "n": 1, "paid": 0.7, "kind": "winner",
                 "game": built[2]["key"], "mine": "away", "team": "Siena", "label": "Siena"}]
        extra = {g["key"]: g for g in (game(W, "21", "2026-12-16T00:00Z"), game(M, "22", "2026-12-16T00:00Z"))}
        cat = {"e": {"KXNCAAWBGAME-26DEC15UICNIU": {"g": f"{W}|21", "c": {"UIC": "away", "NIU": "home"}},
                     "KXNCAAMBGAME-26DEC15NKUETSU": {"g": f"{M}|22", "c": {"NKU": "away", "ETSU": "home"}}},
               "g": extra, "gs": ["KXNCAAMBGAME", "KXNCAAWBGAME"], "p": {}, "ps": {}}
        data = {"built_at": "2026-12-16T00:08:12Z", "games": built, "bets": bets, "combos": [], "weather": [],
                "unmatched": [], "prices": {}, "cat": cat}
        live = {f"{W}|11": score("in", 30, 33), f"{M}|12": score("in", 40, 20), f"{M}|13": score("post", 77, 78),
                f"{W}|21": score("in", 15, 19), f"{M}|22": score("in", 25, 13)}
        add = [{"tk": "KXNCAAWBGAME-26DEC15UICNIU-UIC", "side": "yes", "n": 1, "wait": 0, "title": "UIC",
                "price": 0.9, "bfee": 0.01, "pick": False},
               {"tk": "KXNCAAMBGAME-26DEC15NKUETSU-ETSU", "side": "yes", "n": 2, "wait": 0, "title": "ETSU",
                "price": 0.9, "bfee": 0.01, "pick": False}]
        return data, live, add

    def test_bets_added_while_scores_load_show_live(self):
        out = self.run_page(*self.night())
        self.assertIn(f"{W}|21|20261215", out["asked"][-1], "a new bet's game is asked for right away")
        self.assertNotIn("not started", out["summary"])

    def test_in_play_counts_only_live_games_and_matches_the_cards(self):
        out = self.run_page(*self.night())
        self.assertTrue(out["summary"].startswith("4 bets in 4 live games"), out["summary"])
        self.assertIn("1 finished", out["summary"])
        live = section(out, "Live now")
        self.assertEqual(live["title"], "Live now4", "the header counts every live game")
        self.assertEqual(len(rows(live)), 4, "every live game with a bet has a row")

    def test_live_rows_go_worst_first_then_least_time_left(self):
        data, live, add = self.night()
        # Men's college: 2 halves of 20. Women's: 4 quarters of 10. NBA: 4 of 12.
        more = [(M, "31", score("in", 50, 30, period=2), "home"),            # 2nd half 5:00 -> 5 min, looking good
                (W, "32", dict(score("in", 40, 30, period=1), secs=120, clock="2:00"), "home"),  # Q1 2:00 -> 32 min, looking good
                (M, "33", dict(score("in", 60, 60, period=3), secs=60, clock="1:00", detail="OT 1:00"), "home"),   # overtime -> nearly done, close
                (M, "34", dict(score("in", 30, 30, period=1), secs=0, clock="0:00", detail="Halftime"), "home")]  # 20 min, too early/close
        for sp, gid, sc, mine in more:
            g = game(sp, gid, "2026-12-16T00:00Z")
            data["games"].append(g)
            data["bets"].append({"tk": f"KXNCAAGAME-26DEC15X{gid}-H", "side": "yes", "n": 1, "paid": 0.5,
                                 "kind": "winner", "game": g["key"], "mine": mine, "team": "H", "label": "H"})
            live[g["key"]] = sc
        out = self.run_page(data, live, add)
        sec = section(out, "Live now")
        order = [(r["group"], r["clock"]) for r in rows(sec)]
        groups = [g for g, _ in order]
        want = ["Looking bad", "Close call", "Too early to tell", "Looking good"]
        self.assertEqual(groups, sorted(groups, key=want.index), order)
        for gname in set(groups):
            left = [mins(c) for g, c in order if g == gname]
            self.assertEqual(left, sorted(left), (gname, order))
        good = [c for g, c in order if g == "Looking good"]
        self.assertTrue(any("about 5 min left" in c for c in good), good)
        self.assertTrue(any("about 32 min left" in c for c in good), good)
        self.assertTrue(any("overtime" in c for _, c in order), order)

    def test_time_left_reads_the_clock_text(self):
        """ESPN's game summary has no clock in seconds, only text (Dec 16 live check: every game read
        as half a period left)."""
        data, live, add = self.night()
        for k in live:
            live[k]["secs"] = None
        live[f"{W}|11"].update(period=4, clock="0:09")
        live[f"{M}|12"].update(period=2, clock="1:14")
        live[f"{W}|21"].update(period=3, clock="45.2")
        live[f"{M}|22"].update(period=1, clock="0:00", detail="Halftime")
        out = self.run_page(data, live, add)
        clocks = {r["clock"].split(" · ")[1] for r in rows(section(out, "Live now"))}
        self.assertEqual(clocks, {"under a minute left", "about 1 min left", "about 11 min left", "about 20 min left"})

    def test_row_and_card_show_the_same_if_sold(self):
        out = self.run_page(*self.night())
        seen = {}
        for e in walk(out["tree"]):
            if e["data"].get("live") == "bet":
                k = e["data"]["tk"] + "|" + e["data"]["side"]
                v = (e["data"]["n"], e["data"]["paid"], e["data"]["bfee"])
                seen.setdefault(k, set()).add(v)
        self.assertTrue(seen)
        for k, vs in seen.items():
            self.assertEqual(len(vs), 1, f"row and card disagree for {k}: {vs}")
        # each live bet shows on its row and in the card behind it
        sec = section(out, "Live now")
        for r in rows(sec):
            n = sum(1 for e in walk(r["el"]) if e["data"].get("live") == "bet")
            self.assertGreaterEqual(n, 2, r["clock"])

    def test_busy_night_asks_for_every_live_game(self):
        data, live, add = self.night()
        for i in range(30):
            g = game(M, str(100 + i), "2026-12-16T00:00Z")
            data["games"].append(g)
            data["bets"].append({"tk": f"KXNCAAMBGAME-26DEC15X{i}-H", "side": "yes", "n": 1, "paid": 0.8,
                                 "kind": "winner", "game": g["key"], "mine": "home", "team": "H", "label": "H"})
            live[g["key"]] = score("in", 10, 5)
        out = self.run_page(data, live, add)
        self.assertNotIn("not started", out["summary"], out["summary"])
        self.assertTrue(out["summary"].startswith("34 bets in 34 live games"), out["summary"])


if __name__ == "__main__":
    unittest.main()
