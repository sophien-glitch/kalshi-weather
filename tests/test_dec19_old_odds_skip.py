"""Dec 19 (her yes to the before and after): an NBA prop pick whose sportsbook odds pass 3 hours
old moves from Bet now to Skipped with the reason, instead of disappearing (Grant Williams 5+
points and Christian Anderson Jr. 15+ points vanished at 3:16 PM and weren't in Skipped)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from kweather.digest import LIVE_JS, odds_read_words

CFG = {"props": {"leagues": [{"name": "NBA", "odds_at_et": ["12:00", "15:00", "18:00", "21:00"]}]}}


class Words(unittest.TestCase):
    def test_read_time_and_next_read(self):
        p = {"odds_at": "2026-12-19T17:16:06+00:00"}           # 12:16 PM ET
        self.assertEqual(odds_read_words(p, CFG), ("12:16 PM", "at 3 PM"))
        p = {"odds_at": "2026-12-20T02:05:00+00:00"}           # 9:05 PM ET
        self.assertEqual(odds_read_words(p, CFG), ("9:05 PM", "tomorrow at noon"))
        self.assertEqual(odds_read_words({"odds_at": None}, CFG), ("", ""))

    def test_script_moves_instead_of_hiding(self):
        self.assertIn("else if(o&&now>=o)oldOdds(el);", LIVE_JS)
        self.assertNotIn("else if(o&&now>=o)gone(el,'odds')", LIVE_JS)
        self.assertIn("'Dropped off: sportsbook odds over 3 hours old'", LIVE_JS)
        self.assertIn("moved to Skipped because their sportsbook odds are", LIVE_JS)
        for bad in ("—", "EV", "stale odds"):
            self.assertNotIn(bad, LIVE_JS[LIVE_JS.index("function oldOdds"):LIVE_JS.index("function timed")])


HARNESS = r"""
function E(cls,parent){const e={cls,dataset:{},hidden:false,children:[],parentElement:parent||null,textContent:'',style:{},
  classList:{s:new Set(cls.split(' ')),add(c){this.s.add(c)},remove(c){this.s.delete(c)},contains(c){return this.s.has(c)}},
  appendChild(c){if(c.parentElement){const k=c.parentElement.children;k.splice(k.indexOf(c),1);}c.parentElement=this;this.children.push(c);return c},
  closest(s){let x=this;while(x){if(x.classList.contains(s.slice(1)))return x;x=x.parentElement;}return null},
  querySelector(s){const want=s.split('.').filter(Boolean);const walk=x=>{for(const k of x.children){if(want.every(w=>k.classList.contains(w)))return k;const r=walk(k);if(r)return r;}return null};return walk(this)},
  querySelectorAll(s){const out=[];const want=s.split('.').filter(Boolean);const walk=x=>{for(const k of x.children){if(want.every(w=>k.classList.contains(w)))out.push(k);walk(k);}};walk(this);return out}};
  if(parent)parent.children.push(e);return e;}
const day=E('day'),nb=E('sortable notbet',day),sk=E('sortable skip',day),gn=E('gonenote');
const pick=E('pick prow',nb);Object.assign(pick.dataset,{live:'pick',price:'0.72',first:'0.75',oddsread:'12:16 PM',oddsnext:'at 3 PM'});
E('edge le',pick);E('buyb',pick);const nl=E('nowlbl',pick);nl.hidden=true;const dw=E('dropwhy',pick);dw.hidden=true;E('livenote',pick);
global.document={getElementById:id=>id==='gonenote'?gn:null,querySelectorAll:()=>[]};global.window={};
var HOLD=[30,3],moved=false;
""" 


class Script(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_old_odds_pick_lands_in_skipped_with_its_reason(self):
        src = LIVE_JS[LIVE_JS.index("function q(el,s)"):LIVE_JS.index("function early()")]
        src += LIVE_JS[LIVE_JS.index("var OFFN="):LIVE_JS.index("function timed()")]
        src += LIVE_JS[LIVE_JS.index("function park(el,off)"):LIVE_JS.index("function settle()")]
        src = src.replace("function c(x)", "function c(x)")
        head = LIVE_JS[LIVE_JS.index("function c(x)"):LIVE_JS.index("function pct(x)")]
        js = HARNESS + head + src + r"""
oldOdds(pick);oldOdds(pick);
process.stdout.write(JSON.stringify({inSkip:pick.parentElement===sk,parked:pick.dataset.parked,hidden:pick.hidden,
  edge:pick.querySelector('.edge.le').textContent,now:nl.hidden,why:dw.textContent,whyHidden:dw.hidden,note:gn.textContent}));"""
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "t.js")
            open(f, "w").write(js)
            out = json.loads(subprocess.run(["node", f], capture_output=True, text=True, check=True).stdout)
        self.assertTrue(out["inSkip"])
        self.assertFalse(out["hidden"])
        self.assertEqual(out["edge"], "Dropped off: sportsbook odds over 3 hours old")
        self.assertFalse(out["now"])                     # top price labeled as Kalshi's price now
        self.assertFalse(out["whyHidden"])
        self.assertIn("read at 12:16 PM and are now over 3 hours old", out["why"])
        self.assertIn("The next odds read is at 3 PM, and it comes back to Bet now then", out["why"])
        self.assertIn("First shown at 75¢", out["why"])
        self.assertEqual(out["note"], "1 pick moved to Skipped because its sportsbook odds are over 3 hours old.")


if __name__ == "__main__":
    unittest.main()
