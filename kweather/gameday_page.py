"""The Game day tab: games you have money on, live.

The hourly run saves which ESPN game each of your open bets is on (gameday.py).
This draws that list into the page, and the script below asks /api/gameday for
scores, clocks, player stats and weather highs every 30 seconds while the page
is open, then says how each bet is tracking. Everything shown from ESPN or the
weather service goes in as text, never as markup.
"""
import json
from html import escape as E

GD_CSS = """
#gameday .gsub{color:var(--mute);font-size:15px;margin:2px 0 10px}
#gameday .gstamp{font-size:12px;color:var(--mute);margin:0 0 8px}
#gameday .gstamp.on{color:var(--good)}#gameday .gstamp.old{color:var(--warn)}
#gameday .gsum{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:10px 0}
#gameday .gsum div{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px;box-shadow:var(--shadow)}
#gameday .gsum b{display:block;font-size:18px}#gameday .gsum span{font-size:12px;color:var(--mute)}
#gameday .gsum .g b{color:var(--good)}#gameday .gsum .w b{color:var(--warn)}#gameday .gsum .r b{color:var(--bad)}
#gameday .gwatch{background:var(--warnbg);color:var(--warn);border-radius:14px;padding:12px 14px;margin:14px 0}
#gameday .gwatch h3{font-size:15px;margin:0 0 6px}
#gameday .gwatch ul{margin:0;padding-left:18px;font-size:15px}#gameday .gwatch li+li{margin-top:4px}
#gameday h3.gh{font-size:18px;margin:24px 0 6px}#gameday h3.gh .n{color:var(--mute);font-weight:500;font-size:15px;margin-left:6px}
#gameday .gcard{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;margin:10px 0;box-shadow:var(--shadow)}
#gameday .gcard.hot{border-color:var(--warn)}
#gameday .ghead{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
#gameday .gchip{display:inline-flex;background:var(--accentbg);color:var(--accent);border-radius:999px;padding:3px 10px;font-size:12px;font-weight:650}
#gameday .gclock{font-size:15px;font-weight:700;color:var(--bad)}#gameday .gclock.later{color:var(--mute);font-weight:600}
#gameday .ghead .gline{flex:1;min-width:0;font-size:15px;font-weight:650}
#gameday .ghead .gline b{font-weight:800;margin:0 3px}#gameday .ghead .gline .trail{color:var(--mute)}
#gameday .glive{color:var(--bad);font-size:12px;font-weight:800;letter-spacing:.06em;white-space:nowrap}
#gameday .glive::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--bad);margin-right:5px;vertical-align:1px}
#gameday .gball{font-size:12px;font-weight:650;color:var(--warn);margin:4px 0 0}
#gameday .glast{font-size:12px;color:var(--mute);margin:4px 0 0}
#gameday .gbet{padding:12px 0 6px;border-top:1px solid var(--line);margin-top:10px}#gameday .gbet+.gbet{margin-top:0}
#gameday .gbl{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
#gameday .gval{flex:none;text-align:right;line-height:1.25}#gameday .gval .ls{display:block;font-size:15px}
#gameday .gval .lgain{display:block;font-size:15px}#gameday .gval .lgain .won,#gameday .gval .lgain .lost{font-weight:750}
#gameday .gsub{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;font-size:12px;color:var(--mute);margin:3px 0 0}
#gameday .gname{font-weight:650;font-size:15px;min-width:0}
#gameday .gside{display:inline-block;border-radius:7px;padding:1px 7px;font-size:12px;font-weight:800;margin-right:6px}
#gameday .gside.yes{background:var(--goodbg);color:var(--good)}#gameday .gside.no{background:var(--badbg);color:var(--bad)}
#gameday .gst{font-size:12px;font-weight:750;border-radius:999px;padding:2px 9px;white-space:nowrap;flex:none}
#gameday .gst.ok{background:var(--goodbg);color:var(--good)}#gameday .gst.close{background:var(--warnbg);color:var(--warn)}
#gameday .gst.bad{background:var(--badbg);color:var(--bad)}#gameday .gst.won{background:var(--good);color:var(--card)}
#gameday .gst.lost{background:var(--bad);color:var(--card)}#gameday .gst.wait,#gameday .gst.nosc{background:var(--bg);color:var(--mute)}
#gameday .gmeter{position:relative;height:8px;background:var(--line);border-radius:4px;margin:12px 0 2px}
#gameday .gmeter .f{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:var(--mute)}
#gameday .gmeter .f.ok,#gameday .gmeter .f.won{background:var(--good)}#gameday .gmeter .f.close{background:var(--warn)}
#gameday .gmeter .f.bad,#gameday .gmeter .f.lost{background:var(--bad)}
#gameday .gmrow{display:flex;align-items:center;gap:8px}#gameday .gmrow .gmeter{flex:1}
#gameday .paceout{font-size:12px;font-weight:700;color:var(--mute);white-space:nowrap;margin-top:10px}
#gameday .gmeter .pace{position:absolute;top:-4px;bottom:-4px;width:2px;margin-left:-1px;background:var(--ink);opacity:.55}
#gameday .gscale{position:relative;height:18px;font-size:12px;color:var(--mute)}
#gameday .gscale span{position:absolute;top:0;white-space:nowrap}#gameday .gscale .z{left:0}#gameday .gscale .end{right:0}
#gameday .gscale .now{transform:translateX(-50%);color:var(--ink);font-weight:700}
#gameday .gscale .now.atz{transform:none}#gameday .gscale .now.ate{transform:translateX(-100%)}
#gameday .gplain{font-size:15px;color:var(--mute);margin:4px 0 0}
#gameday .gp{font-size:12px;font-weight:650;color:var(--warn);margin:6px 0 0}
#gameday .glegs{list-style:none;margin:8px 0 0;padding:0;font-size:15px}
#gameday .glegs li{display:flex;justify-content:space-between;gap:8px;padding:5px 0}#gameday .glegs li+li{border-top:1px dashed var(--line)}
#gameday .glegend{display:grid;gap:6px;font-size:12px;color:var(--mute);margin:8px 0 4px}
#gameday .glegend div{display:flex;gap:8px;align-items:baseline}#gameday .glegend .gst{min-width:84px;text-align:center}
#gameday .gsumline{font-size:15px;color:var(--mute);margin:6px 0 4px}#gameday .gsumline .w{color:var(--warn);font-weight:650}#gameday .gsumline .r{color:var(--bad);font-weight:650}
#gameday details.gbet{background:none;border:0;border-top:1px solid var(--line);border-radius:0;margin:10px 0 0;padding:12px 0 4px;box-shadow:none}
#gameday details.gbet>summary{padding-right:26px;min-height:0;font-weight:400}#gameday details.gbet>summary::after{top:22px;margin-top:0}
#gameday .gname{font-size:15px;font-weight:650}
#gameday .gsw{flex:none;font-size:15px;font-weight:750;white-space:nowrap}
#gameday .gsw.ok,#gameday .gsw.won{color:var(--good)}#gameday .gsw.close{color:var(--warn)}#gameday .gsw.bad,#gameday .gsw.lost{color:var(--bad)}
#gameday .gsw.wait,#gameday .gsw.nosc,#gameday .gsw.early{color:var(--mute)}
#gameday .gtiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin:10px 0 2px}
#gameday .gt{background:var(--bg);border-radius:12px;padding:8px 10px}#gameday .gt>span{display:block;font-size:12px;color:var(--mute)}
#gameday .gt>b{font-size:18px}#gameday .gt .gval{text-align:left}#gameday .gt .gval .ls{font-size:18px;font-weight:700}
#gameday .gt .gval .lgain{font-size:15px}
#gameday .gbody{padding:4px 0 6px}#gameday .gpr{margin:8px 0 0;font-size:12px;color:var(--mute)}
#gameday .gspark{display:block;width:100%;height:48px}#gameday .gspark path{fill:none;stroke:var(--accent);stroke-width:2}
#gameday details.gcalm{background:none;border:0;padding:0;margin:18px 0 0;box-shadow:none}#gameday details.gcalm>summary{font-size:18px;font-weight:700;padding:6px 30px 6px 0}
#gameday details.ghow summary{cursor:pointer;color:var(--accent);font-weight:600;min-height:44px;display:flex;align-items:center;font-size:15px}
#gameday .grh{font-size:12px;font-weight:700;color:var(--mute);margin:12px 0 6px;text-transform:none}
#gameday .grbox{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);overflow:hidden}
#gameday details.grow{background:none;border:0;border-radius:0;margin:0;padding:0;box-shadow:none}
#gameday details.grow+details.grow{border-top:1px solid var(--line)}
#gameday details.grow>summary{display:block;min-height:44px;padding:10px 34px 10px 14px;font-weight:400}
#gameday details.grow>summary::after{top:22px;margin-top:0}
#gameday .grtop{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
#gameday .grtop .gline{flex:1;min-width:0;font-size:15px;font-weight:650}
#gameday .grtop .gline b{font-weight:800;margin:0 3px}#gameday .grtop .gline .trail{color:var(--mute)}
#gameday .grbet{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin:4px 0 0;font-size:12px;color:var(--ink2,var(--mute))}
#gameday .grwho{min-width:0}#gameday .grm{flex:none}#gameday .grm .lgain{font-size:12px}
#gameday .grclock{font-size:12px;color:var(--mute);margin:4px 0 0}
#gameday .grbody{padding:0 10px 10px}#gameday .grbody .gcard{margin:0;box-shadow:none}
/* Dec 28 (her yes): Watchlist / Practice, its own closed section below your bets, gray, never counted. */
#gameday details.gwl{background:var(--bg);border:1px solid var(--line);border-radius:16px;padding:0;margin:22px 0 10px;box-shadow:none}
#gameday details.gwl>summary{display:block;min-height:44px;padding:12px 40px 12px 16px;font-weight:400}
#gameday details.gwl>summary::after{top:24px;margin-top:0}
#gameday .gwlh{font-size:18px;font-weight:700;margin:0}#gameday .gwls{font-size:12px;color:var(--mute);margin:4px 0 0}
#gameday .gwlb{padding:0 12px 12px}#gameday .gwlb .gcard{background:var(--bg);box-shadow:none;margin:10px 0 0}
#gameday .gwlb .gname{color:var(--ink2,var(--ink))}#gameday .gwlb .gchip{background:var(--line);color:var(--ink2,var(--mute))}
#gameday .gwmoved{font-size:15px;color:var(--warn);margin:4px 0 0}
#gameday .gwlb .gwrow{padding:10px 0 4px;border-top:1px solid var(--line);margin-top:10px}
@media (max-width:380px){#gameday .gsum b{font-size:18px}#gameday .ghead .gline{font-size:15px}}
"""

LEGEND = (("ok", "Looking good", "On track to win if the game keeps going like this."),
          ("close", "Close call", "Could go either way. Worth watching."),
          ("bad", "Looking bad", "Behind. It needs things to turn around."),
          ("won", "Locked in", "Already decided your way. Kalshi pays out once it settles."),
          ("lost", "Can't win", "Already decided against you."))


def render_gameday(g):
    """The Game day section, with the run's matches embedded as JSON for the script."""
    data = g.get("gameday")
    legend = "".join(f"<div><span class='gst {c}'>{E(n)}</span><span>{E(t)}</span></div>" for c, n, t in LEGEND)
    h = ["<section id='gameday'><h2>Game day</h2>"
         # Dec 16 (text audit #16, her yes): says what's here and where the rest is.
         "<p class='gsub'>Your sports and weather bets on today's games. Bets that started as an app pick "
         "say From app pick. Other bets (politics, awards, crypto) are on My bets. “Chance now” is a practice "
         "number (for player bets, points so far plus the player's usual scoring over the last 10 games; for "
         "team bets, ESPN’s win chance) that the app is still checking against Kalshi. Looking good, Close call "
         "and Looking bad follow Kalshi’s price for your side.</p>"
         "<p class='gstamp' id='gdstamp'></p>"
         "<div id='gdroot'>"]
    if not data or not (data.get("bets") or data.get("combos") or data.get("weather")):
        # Dec 7 (UX): with nothing to show, the legend and the fine print were most of the screen.
        h.append("<div class='gcard'><b>No games with your bets right now.</b><p class='gplain'>"
                 "When you have an open sports or weather bet, its game shows here with the score and "
                 "how the bet is tracking.</p></div></div>")
        if data:
            blob = json.dumps(data, default=str).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            h.append(f"<script type='application/json' id='gddata'>{blob}</script>")
        h.append("</section>")
        return "".join(h)
    h.append("<div class='gcard'><p class='gplain'>Loading scores…</p></div>")
    h.append("</div>"
             f"<details class='ghow'><summary>What these mean</summary><div class='glegend'>{legend}</div>"
             "<p class='gplain'>Player bets compare the stat so far with the line, assuming the rest of the game "
             "goes at a pace between how they've played and the line itself. Team bets use ESPN's win chance "
             "when it has one, and the score and time left when it doesn't. These are guides, not promises.</p>"
             # Dec 14 (UX, on her yes): where the scores come from sits in the fold, not under it.
             "<p class='gplain'>Scores and stats come from ESPN, and weather from the National Weather Service, "
             "about every 30 seconds while this page is open. A bet you place shows here within about a "
             "minute when its game is on today's list, and otherwise after the next update. Nothing here can "
             "place or change a bet.</p>"
             "</details>")
    if data:
        blob = json.dumps(data, default=str).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
        h.append(f"<script type='application/json' id='gddata'>{blob}</script>")
    h.append("</section>")
    return "".join(h)


GD_JS = r"""<script>(function(){
var root=document.getElementById('gdroot'),dj=document.getElementById('gddata'),stamp=document.getElementById('gdstamp');
if(!root||!dj)return;
var D;try{D=JSON.parse(dj.textContent);}catch(e){return;}
var LIVE={},HIGHS={},lastOk=0,busy=false,again=false,failed=0;
var LEN={'basketball/nba':[4,12],'basketball/mens-college-basketball':[2,20],'basketball/womens-college-basketball':[4,10],
  'football/nfl':[4,15],'football/college-football':[4,15],'hockey/nhl':[3,20]};
var SPREAD={basketball:12,football:13.5,hockey:1.5};
var RANK={lost:5,bad:4,close:3,early:2,wait:2,ok:1,won:0};
var WORDS={ok:'Looking good',close:'Close call',bad:'Looking bad',won:'Locked in',lost:"Can't win",early:'Too early to tell',wait:'Not started',nosc:'Waiting for score'};
function mk(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function c(x){return Math.round(x*100)+'¢';}
function cnt(n){return Math.abs(n-Math.round(n))<0.01?String(Math.round(n)):n.toFixed(2);}
function hhmm(s){try{return new Date(s).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'});}catch(e){return '';}}
function nk(s){s=String(s||'');if(s.normalize)s=s.normalize('NFD').replace(/[̀-ͯ]/g,'');
  return s.toLowerCase().replace(/-/g,' ').replace(/[^a-z ]/g,'').split(/\s+/).filter(function(w){return w&&['jr','sr','ii','iii','iv'].indexOf(w)<0;}).join(' ');}
function phi(z){var t=1/(1+0.2316419*Math.abs(z)),d=0.3989423*Math.exp(-z*z/2),
  p=d*t*(0.3193815+t*(-0.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return z>0?1-p:p;}
// The chance the stat reaches the line from here, if the rest of the game goes at the pace above:
// a Poisson count for rebounds, assists, threes and catches, wider for points (they come 2 or 3 at a
// time). None for yards, which swing too much for this. Practice only.
function paceChance(stat,x,L,more){if(x>=L)return 1;if(more<=0)return 0;var need=L-x;
  if(/yards/.test(stat))return null;
  if(stat==='points'){var sd=Math.sqrt(2.2*more);return 1-phi((need-0.5-more)/sd);}
  var p=Math.exp(-more),cdf=0;for(var k=0;k<need;k++){cdf+=p;p*=more/(k+1);}return Math.max(0,Math.min(1,1-cdf));}
// Kalshi's live price to buy your side (from the page's price script), or null.
function kalshiBuy(b){var m=(window.KW_PRICES||{})[b.tk];if(!m)return null;
  if(m.status&&m.status!=='active'&&m.status!=='open')return null;
  var a=b.side==='yes'?m.ya:m.na;return a!=null&&a>0&&a<1?a:null;}
function game(key){for(var i=0;i<D.games.length;i++)if(D.games[i].key===key)return D.games[i];
  var W=D.wgames||[];for(i=0;i<W.length;i++)if(W[i].key===key)return W[i];return null;}
function state(G,L){if(L&&L.state)return L.state;if(!G)return 'pre';return Date.parse(G.start)>Date.now()?'pre':'unknown';}
function clockMins(t){t=String(t||'').trim();if(!t)return null;var m=t.match(/^(\d+):(\d+(?:\.\d+)?)$/);
  if(m)return Number(m[1])+Number(m[2])/60;m=t.match(/^\d+(?:\.\d+)?$/);return m?Number(t)/60:null;}
function frac(G,L){
  if(!L||L.state==='pre')return 0;if(L.state==='post')return 1;
  /* Dec 16: ESPN's game summary gives the clock only as text ("6:50", or "45.2" under a minute), so
     read that; with no clock at all, guess the middle of the period. */
  var len=LEN[G.sport]||[4,12],per=L.period||1,left=L.secs!=null?L.secs/60:clockMins(L.clock);
  if(left==null||isNaN(left))left=len[1]/2;
  if(per>len[0])return 0.99;
  return Math.max(0,Math.min(0.99,((per-1)*len[1]+(len[1]-left))/(len[0]*len[1])));
}
function player(L,name){
  if(!L||!L.players)return null;var k=nk(name),parts=k.split(' '),last=parts[parts.length-1],hit=null,n=0;
  for(var i=0;i<L.players.length;i++){if(nk(L.players[i].n)===k)return L.players[i];}
  for(i=0;i<L.players.length;i++){var q=nk(L.players[i].n).split(' ');
    if(q[q.length-1]===last&&q[0]&&parts[0]&&q[0][0]===parts[0][0]){hit=L.players[i];n++;}}
  return n===1?hit:null;
}
function injury(L,name){if(!L||!L.injuries)return null;var k=nk(name);
  for(var i=0;i<L.injuries.length;i++)if(nk(L.injuries[i].n)===k)return L.injuries[i];return null;}
// Bench time: when a player's minutes last went up, in game minutes, kept for this visit.
var BENCH={};try{BENCH=JSON.parse(sessionStorage.getItem('kw-bench')||'{}');}catch(e){BENCH={};}
function benched(G,L,p,f){
  if(!p||p.min==null||L.state!=='in'||!G.sport.startsWith('basketball/'))return 0;
  var len=LEN[G.sport],gm=f*len[0]*len[1],k=G.key+'|'+p.id,b=BENCH[k];
  if(!b||p.min>b.m){BENCH[k]={m:p.min,at:gm};try{sessionStorage.setItem('kw-bench',JSON.stringify(BENCH));}catch(e){}return 0;}
  var away=gm-b.at;return away>=6?Math.round(away):0;
}
function teamName(G,side){var t=G&&G[side];return t?(t.short||t.name||t.abbr):'';}
// How a player bet is going: {cls, plain, meter, pstat}.
function propStatus(b,G,L){
  var yes=b.side==='yes',Lx=b.line,st=state(G,L),p=player(L,b.player),inj=injury(L,b.player),out={};
  var foot=G&&G.sport.startsWith('football/');
  if(inj&&st==='pre')out.pstat='Injury report: '+inj.s;
  if(st!=='in'&&st!=='post'){out.cls=st==='pre'?'wait':'nosc';out.plain=st==='pre'?'':'Waiting for the score.';return out;}
  var x=p?(p[b.stat]||0):0,f=frac(G,L),rem=1-f;
  if(!p&&!foot&&L.players&&L.players.length){out.pstat='Not in the box score yet.';}
  var done=st==='post',why='';
  if(p&&p.dnp){out.pstat="Didn't play"+(p.why?' ('+p.why.toLowerCase()+')':'')+". Check Kalshi's rules for what happens to this bet.";out.cls='wait';out.plain=x+' '+b.stat_words+'.';return out;}
  if(p&&p.ej){done=true;why='Ejected';}
  var foul=G.sport==='basketball/nba'?6:5;
  if(p&&p.pf!=null&&p.pf>=foul&&G.sport.startsWith('basketball/')){done=true;why='Fouled out';}
  if(why)out.pstat=why+', so no more '+b.stat_words+'.';
  var bm=benched(G,L,p,f);if(bm&&!why)out.pstat='On the bench, hasn’t played in '+bm+' minutes.';
  if(p&&p.pf!=null&&!why&&G.sport.startsWith('basketball/')&&p.pf>=foul-1)out.pstat=(out.pstat?out.pstat+' ':'')+p.pf+' fouls, one from fouling out.';
  out.meter={x:x,L:Lx};
  var need=yes?'needs '+cnt(Lx):'wins if under '+cnt(Lx);
  if(x>=Lx){out.cls=yes?'won':'lost';out.chance=yes?1:0;out.plain=cnt(x)+' '+b.stat_words+', the line was '+cnt(Lx)+'.';return out;}
  if(done){out.cls=yes?'lost':'won';out.chance=yes?0:1;out.plain='Finished with '+cnt(x)+' '+b.stat_words+', the line was '+cnt(Lx)+'.';return out;}
  /* Dec 19 (her "Both"): the rest of the game at the player's last-10 average when the app has one
     (b.avg), not at the line's rate shrunk by time left, which made a slow start look lost
     (Murray, 0 points in 14 minutes, read 1% while Kalshi said 64%). */
  var avg=b.avg!=null&&b.avg>0?Number(b.avg):null;
  var proj=avg!=null?x+rem*avg:x+rem*(x+rem*Lx),m=(proj-Lx)/Math.max(Lx,1);
  out.meter.pace=proj;out.meter.none=!p;
  /* Dec 14 redesign, on her yes: where it stands in words (has, needs, time left, pace), and a
     practice "chance now" from the pace. Not used for picks yet; graded against Kalshi first. */
  var len=LEN[G.sport]||[4,12],ml=Math.round(rem*len[0]*len[1]),k=kalshiBuy(b);
  out.plain='Has '+cnt(x)+', '+(yes?'needs '+cnt(Math.max(0,Lx-x))+' more':'wins if it stays under '+cnt(Lx))
    +(ml>0?' with about '+ml+' min left':'')
    +(avg!=null?'. Averages '+cnt(Math.round(avg))+' '+b.stat_words+' over the last 10 games, so on pace for about '+Math.round(proj)+'.'
      :' · on pace for about '+Math.round(proj)+'.')
    +(k!=null?' Kalshi’s price to buy '+(yes?'Yes':'No')+' is '+Math.round(k*100)+'¢, about a '+Math.round(k*100)+'% chance.':'');
  var py=paceChance(b.stat,x,Lx,proj-x);if(py!=null)out.chance=yes?py:1-py;
  if(f<0.2){out.cls='early';return out;}
  /* Dec 19 (her "Both"): the word follows Kalshi's price for your side, the same bands as team bets;
     with no live price it falls back to the pace. */
  if(k!=null){out.cls=k>=0.7?'ok':k<=0.3?'bad':'close';return out;}
  var s=yes?m:-m;out.cls=s>=0.15?'ok':s<=-0.15?'bad':'close';return out;
}
function winStatus(b,G,L){
  var yes=b.side==='yes',st=state(G,L),out={};
  if(st!=='in'&&st!=='post'){out.cls=st==='pre'?'wait':'nosc';out.plain=st==='pre'?'':'Waiting for the score.';return out;}
  var hs=(L.home||{}).score||0,as=(L.away||{}).score||0,mine=b.mine||'home';
  var lead=mine==='home'?hs-as:as-hs,team=teamName(G,mine);
  var pm;
  if(st==='post'){pm=lead>0?1:lead<0?0:0.5;}
  else if(L.wp!=null){pm=mine==='home'?L.wp:1-L.wp;}
  else{var rem=1-frac(G,L),sp=SPREAD[G.sport.split('/')[0]]||10;
    pm=rem<=0.001?(lead>0?1:lead<0?0:0.5):phi((mine==='home'?hs-as:as-hs)/(sp*Math.sqrt(rem)));}
  var pb=yes?pm:1-pm;out.chance=pb;
  out.plain=(lead>0?team+' up '+lead:lead<0?team+' down '+(-lead):'Tied')+(st==='post'?', final.':'. About '+Math.round(pm*100)+'% for '+team+' to win.');
  if(st==='post'){out.cls=pb>0.5?'won':pb<0.5?'lost':'close';return out;}
  out.cls=pb>=0.7?'ok':pb<=0.3?'bad':'close';return out;
}
function betStatus(b){var G=game(b.game),L=LIVE[b.game];
  if(!G)return {cls:'wait',plain:'Not matched to a game.'};
  return b.kind==='prop'?propStatus(b,G,L):winStatus(b,G,L);}
function local(off){var d=new Date(Date.now()+off*3600000);return d.getUTCHours()+d.getUTCMinutes()/60;}
function yesWins(v,w){if(w.strike==='between')return w.floor<=v&&v<=w.cap;if(w.strike==='greater')return v>w.floor;
  if(w.strike==='greater_or_equal')return v>=w.floor;if(w.strike==='less')return v<w.cap;if(w.strike==='less_or_equal')return v<=w.cap;return false;}
function weatherStatus(w){
  var live=HIGHS[w.station],hi=live?live.hi:w.high,out={},yes=w.side==='yes';
  if(hi==null){out.cls='wait';out.plain='No readings yet today.';return out;}
  var h=Math.round(hi),hr=local(w.offset),fc=w.forecast;
  out.plain='High so far about '+h+'° at '+(w.station_name||w.station)+(live&&live.now!=null?', '+Math.round(live.now)+'° now':'')+'.'+(fc!=null&&hr<17?' Forecast high '+Math.round(fc)+'°.':'');
  var above=(w.strike==='greater'||w.strike==='greater_or_equal')&&yesWins(h,w);
  var over=(w.strike==='between'&&h>w.cap)||((w.strike==='less'||w.strike==='less_or_equal')&&!yesWins(h,w));
  if(above){out.cls=yes?'won':'lost';return out;}
  if(over){out.cls=yes?'lost':'won';return out;}
  var v=hr<17&&fc!=null?Math.max(h,Math.round(fc)):h,ok=yesWins(v,w);
  var edge=[w.floor,w.cap].filter(function(x){return x!=null;}).map(function(x){return Math.abs(v-x);});
  var gap=edge.length?Math.min.apply(null,edge):9;
  var good=yes?ok:!ok;out.cls=gap<2?'close':good?'ok':'bad';return out;
}
function comboStatus(cb){
  var legs=cb.legs.map(function(l){
    if(l.kind!=='prop'&&l.kind!=='winner')return {l:l,s:{cls:'wait',plain:'Not followed here.'}};
    return {l:l,s:betStatus(l)};});
  var cls='won',lost=false,allWon=true;
  legs.forEach(function(x){if(x.s.cls==='lost')lost=true;if(x.s.cls!=='won')allWon=false;if(RANK[x.s.cls]>RANK[cls])cls=x.s.cls;});
  if(lost)cls='lost';else if(allWon)cls='won';
  if(!lost&&cls==='won'&&!allWon)cls='ok';
  // A combo is only as good as its weakest leg, and needs every leg.
  if(!lost&&!allWon){var anyBad=legs.some(function(x){return x.s.cls==='bad';}),anyClose=legs.some(function(x){return x.s.cls==='close';});
    cls=anyBad?'bad':anyClose?'close':legs.some(function(x){return x.s.cls==='wait'||x.s.cls==='nosc'||x.s.cls==='early';})?'wait':'ok';}
  return {cls:cls,legs:legs};
}
function stPill(cls){return mk('span','gst '+cls,WORDS[cls]);}
function stWord(cls){return mk('span','gsw '+cls,WORDS[cls]);}
function sideTag(s){return mk('span','gside '+s,s.toUpperCase());}
function haveLine(b){
  var t=[];
  if(b.n>0)t.push(cnt(b.n)+' at '+(b.paid!=null?c(b.paid):'?')+' · pays $'+(Math.abs(b.n-Math.round(b.n))<0.01?String(Math.round(b.n)):b.n.toFixed(2)));
  if(b.wait>0)t.push(cnt(b.wait)+(b.n>0?' more':'')+' waiting to fill');
  return t.join(' · ');
}
// Second line of a bet: what you hold, where it came from, and how it's going.
function subLine(b,cls,tag){var d=mk('div','gsub'),h=haveLine(b);
  if(h)d.appendChild(mk('span',null,h));if(tag)d.appendChild(mk('span',null,(h?'· ':'')+tag));
  if(cls)d.appendChild(stPill(cls));return d;}
// Top line of a bet: its name on the left and how it's going on the right, in color and in words.
function topLine(nm,cls){var top=mk('div','gbl');top.appendChild(nm);top.appendChild(stWord(cls));return top;}
// The bar runs from 0 to the line, with the player's number where they are now and a mark at their pace.
function meterRow(row,mt,cls){
  var pct=function(v){return Math.max(0,Math.min(1,v/mt.L))*100;},me=mk('div','gmeter'),f=mk('div','f '+cls);
  f.style.width=(mt.none?0:pct(mt.x))+'%';me.appendChild(f);
  /* Dec 19 (her "Both"): a pace past the line sits after the bar as "pace ~18 ›", so a pinned mark at the
     end doesn't read as if the player is already there. */
  var over=mt.pace!=null&&!mt.none&&mt.pace>mt.L;
  if(mt.pace!=null&&!mt.none&&!over){var pc=mk('div','pace');pc.style.left=pct(mt.pace)+'%';pc.title='On pace for about '+Math.round(mt.pace);me.appendChild(pc);}
  if(over){var wr=mk('div','gmrow');wr.appendChild(me);wr.appendChild(mk('span','paceout','pace ~'+Math.round(mt.pace)+' ›'));row.appendChild(wr);}
  else row.appendChild(me);
  var sc=mk('div','gscale'),at=mt.none?null:pct(mt.x);
  if(at==null||at>12)sc.appendChild(mk('span','z','0'));
  if(at==null||at<88)sc.appendChild(mk('span','end',cnt(mt.L)));
  if(at!=null){var nw=mk('span','now'+(at<=12?' atz':at>=88?' ate':''),at>=88?cnt(mt.x)+' of '+cnt(mt.L):cnt(mt.x));
    nw.style.left=(at<=12?0:at)+'%';sc.appendChild(nw);}
  row.appendChild(sc);
}
// The player's team: from the app's box scores, or from today's live box score or injury list.
function propTeam(b){var G=game(b.game);if(!G)return '';
  if(b.mine&&G[b.mine])return teamName(G,b.mine);
  var L=LIVE[b.game],p=player(L,b.player)||injury(L,b.player);if(!p||!p.t)return '';
  return p.t===G.home.id?teamName(G,'home'):p.t===G.away.id?teamName(G,'away'):'';}
function betName(b){
  if(b.kind==='prop'){var tn=propTeam(b);return b.player+(tn?' ('+tn+')':'')+' '+cnt(b.line)+'+ '+b.stat_words;}
  if(b.kind==='winner')return (b.team||b.label)+' to win';
  return b.label||b.tk;
}
/* One "if sold" for the row and the card: both carry the same numbers (shares, price paid, buy fee) and
   My bets' price script works it out the same way: (bid - sell fee - price paid - buy fee) x shares. */
function moneyRow(b,gainOnly){
  var m=mk('div','gval'+(gainOnly?' grm':''));m.dataset.live='bet';m.dataset.tk=b.tk;m.dataset.side=b.side;
  m.dataset.n=String(b.n||0);m.dataset.paid=b.paid==null?'':String(b.paid);m.dataset.bfee=String(b.bfee||0);
  if(!gainOnly)m.appendChild(mk('span','ls',''));m.appendChild(mk('span','lgain',''));return m;
}
// Two tiles: the practice chance now (when there is one) and Kalshi's price now with your gain or loss.
function tiles(b,s){var t=mk('div','gtiles');
  if(s.chance!=null&&s.cls!=='wait'&&s.cls!=='nosc'){var a=mk('div','gt');a.appendChild(mk('span',null,'Chance now (practice)'));
    a.appendChild(mk('b',null,s.chance>=0.995?'99%+':s.chance<0.005?'under 1%':Math.round(s.chance*100)+'%'));t.appendChild(a);}
  var k=mk('div','gt');k.appendChild(mk('span',null,'Kalshi'+(haveLine(b)?' · yours '+haveLine(b):'')));
  if(b.n>0)k.appendChild(moneyRow(b));t.appendChild(k);return t;}
// Kalshi's price for your side at each update today, as a small line. Updates run about hourly.
function spark(b){var pts=(D.prices||{})[b.tk];if(!pts||pts.length<2)return null;
  var yes=b.side==='yes',v=pts.map(function(p){return yes?p[1]:p[2];}).filter(function(x){return x!=null;});if(v.length<2)return null;
  var w=280,h=48,ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 '+w+' '+h);svg.setAttribute('class','gspark');
  var d=v.map(function(x,i){return (i?'L':'M')+(i*(w-8)/(v.length-1)+4).toFixed(1)+' '+(h-4-x*(h-8)).toFixed(1);}).join(' ');
  var pa=document.createElementNS(ns,'path');pa.setAttribute('d',d);svg.appendChild(pa);
  var box=mk('div','gpr');box.appendChild(mk('span',null,'Kalshi price for your side today: '+Math.round(v[0]*100)+'¢ first, '+Math.round(v[v.length-1]*100)+'¢ now'));
  box.insertBefore(svg,box.firstChild);return box;}
// The player's full line from the live box score, for the open detail.
var SHORT={points:'pts',rebounds:'reb',assists:'ast',threes:'threes',min:'min',pf:'fouls',passing_yards:'pass yds',rushing_yards:'rush yds',receiving_yards:'rec yds',receptions:'catches'};
function statLine(b){var L=LIVE[b.game],p=player(L,b.player);if(!p)return null;var t=[];
  ['points','rebounds','assists','threes','passing_yards','rushing_yards','receptions','receiving_yards','min','pf'].forEach(function(k){if(p[k]!=null)t.push(cnt(p[k])+' '+SHORT[k]);});
  return t.length?b.player+': '+t.join(' · '):null;}
var OPEN={};
/* Dec 14 redesign, on her yes: name and status first, then how far along it is in words, then the
   practice chance next to Kalshi's price and your money. Tap it for the full stat line and the price
   through the day. Open ones stay open as the scores refresh. */
function betRow(b,s){
  var row=mk('details','gbet'),sm=mk('summary'),nm=mk('div','gname'),bd=mk('div','gbody');
  row.open=!!OPEN[b.tk+'|'+b.side];row.addEventListener('toggle',function(){OPEN[b.tk+'|'+b.side]=row.open;});
  nm.appendChild(document.createTextNode(betName(b)));
  sm.appendChild(topLine(nm,s.cls));
  var sub=mk('div','gsub');sub.appendChild(sideTag(b.side));sub.appendChild(mk('span',null,b.pick?'From app pick':'Your own'));sm.appendChild(sub);
  if(s.meter&&s.meter.L>0)meterRow(sm,s.meter,s.cls);
  if(s.plain)sm.appendChild(mk('p','gplain',s.plain));
  if(s.pstat)sm.appendChild(mk('p','gp',s.pstat));
  sm.appendChild(tiles(b,s));row.appendChild(sm);
  var sl=b.kind==='prop'?statLine(b):null;if(sl)bd.appendChild(mk('p','gplain',sl));
  var sp=spark(b);if(sp)bd.appendChild(sp);
  /* Dec 23 (her report: tapping a game does nothing): before a game starts there's no stat line, and
     player bets have no price trail, so the row opened to nothing. Now it says what will show. */
  if(!bd.children.length){var G=game(b.game),pre=G&&Date.parse(G.start)>Date.now();
    bd.appendChild(mk('p','gplain gempty',pre?(b.kind==='prop'?'Starts '+hhmm(G.start)+'. The player’s stats show here once the game starts.'
      :'Starts '+hhmm(G.start)+'. Kalshi’s price through the day shows here after a few updates.')
      :(b.kind==='prop'?'No box score for this player yet. It shows here once ESPN lists one.':'Kalshi’s price through the day shows here after a few updates.')));}
  row.appendChild(bd);
  return row;
}
function clockText(G,L,st){
  if(st==='pre'||!L)return Date.parse(G.start)>Date.now()?hhmm(G.start):'Starting';
  if(st==='post')return 'Final';return L.detail||(L.clock?'Q'+L.period+' '+L.clock:'Live');
}
function scoreLine(G,L,st){
  var hs=L&&L.home?L.home.score:null,as=L&&L.away?L.away.score:null,line=mk('span','gline'),scored=st!=='pre'&&hs!=null&&as!=null;
  line.title=(G.away.name||G.away.abbr)+' at '+(G.home.name||G.home.abbr);
  [['away',as,hs],['home',hs,as]].forEach(function(r,i){var t=mk('span',scored&&r[1]<r[2]?'trail':null);
    if(i===0)t.appendChild(document.createTextNode(teamName(G,'away')));
    if(scored){if(i===1)line.appendChild(document.createTextNode(' · '));t.appendChild(mk('b',null,String(r[1])));}
    else if(i===1)line.appendChild(document.createTextNode(' vs '));
    if(i===1)t.appendChild(document.createTextNode(teamName(G,'home')));
    line.appendChild(t);});
  return line;
}
/* Dec 15 (on her "Build it"): Live now lists every live game you have money on, one row each, worst
   first and then the game closest to its end. Time left is game clock only, from each league's
   periods (LEN): halftime and breaks sit at the end of the period just played; overtime is nearly done. */
var GROUPS=[[4,'Looking bad'],[3,'Close call'],[2,'Too early to tell'],[0,'Looking good']];
function worst(bets){var r=-1,c='won';bets.forEach(function(x){var k=RANK[x.s.cls]||0;if(k>r){r=k;c=x.s.cls;}});return {r:r,c:c};}
function groupOf(r){for(var i=0;i<GROUPS.length;i++)if(r>=GROUPS[i][0])return i;return GROUPS.length-1;}
function minsLeft(G,L){var len=LEN[G.sport]||[4,12];return (1-frac(G,L))*len[0]*len[1];}
function leftText(G,L){if(L&&L.period>(LEN[G.sport]||[4,12])[0])return 'overtime';
  var m=minsLeft(G,L);return m<1?'under a minute left':'about '+Math.round(m)+' min left';}
function liveRow(x){
  var G=x.G,L=LIVE[G.key],key='row|'+G.key,w=worst(x.bets),row=mk('details','grow'),sm=mk('summary'),top=mk('div','grtop');
  row.open=!!OPEN[key];row.addEventListener('toggle',function(){OPEN[key]=row.open;});
  top.appendChild(scoreLine(G,L,x.st));top.appendChild(stPill(w.c));sm.appendChild(top);
  x.bets.slice().sort(function(a,b){return (RANK[b.s.cls]||0)-(RANK[a.s.cls]||0);}).forEach(function(y){
    var b=y.b,bl=mk('div','grbet'),who=mk('span','grwho');who.appendChild(sideTag(b.side));
    who.appendChild(document.createTextNode(betName(b)+(b.n>0?' · '+cnt(b.n)+' at '+(b.paid!=null?c(b.paid):'?'):'')+(b.wait>0?' · '+cnt(b.wait)+' waiting':'')));
    bl.appendChild(who);if(b.n>0)bl.appendChild(moneyRow(b,true));sm.appendChild(bl);});
  sm.appendChild(mk('p','grclock',clockText(G,L,x.st)+' · '+leftText(G,L)));
  row.appendChild(sm);var bd=mk('div','grbody');bd.appendChild(gameCard(G,x.bets,x.st));row.appendChild(bd);
  return row;
}
function gameCard(G,bets,st){
  var L=LIVE[G.key],card=mk('div','gcard'),head=mk('div','ghead');
  head.appendChild(st==='in'?mk('span','glive','LIVE'):mk('span','gchip',G.league));
  head.appendChild(scoreLine(G,L,st));head.appendChild(mk('span','gclock'+(st==='in'?'':' later'),clockText(G,L,st)));
  card.appendChild(head);
  if(L&&st==='in'){
    if(L.poss){var who=L.poss===G.home.id?G.home:L.poss===G.away.id?G.away:null;
      if(who)card.appendChild(mk('p','gball','🏈 '+(who.short||who.abbr)+' has the ball'+(L.dd?' · '+L.dd:'')+(L.rz?' · red zone':'')));}
    if(L.last&&L.last.text){var tm=L.last.team===G.home.id?G.home:L.last.team===G.away.id?G.away:null;
      card.appendChild(mk('p','glast','Last play'+(tm?' ('+(tm.short||tm.abbr)+')':'')+': '+L.last.text));}
  }
  var hot=false;
  bets=bets.slice().sort(function(a,b){return (RANK[b.s.cls]||0)-(RANK[a.s.cls]||0);});
  bets.forEach(function(x){card.appendChild(betRow(x.b,x.s));if(x.s.cls==='close')hot=true;});
  if(hot&&st==='in')card.classList.add('hot');
  return card;
}
/* Dec 28 (her yes): Watchlist / Practice. Small picks strict Bet now keeps off, followed live the same
   way as bets, in their own closed section below your bets. Nothing here reaches your bets, the
   summary line, Coming up or any total. Once opened it stays open, through the 30-second refreshes,
   the hourly page update and a trip to another tab, until you close it (kept on this phone only). */
var WLKEY='kw-watch-open';
function wlOpen(){try{return localStorage.getItem(WLKEY)==='1';}catch(e){return false;}}
function wlKeep(on){try{if(on)localStorage.setItem(WLKEY,'1');else localStorage.removeItem(WLKEY);}catch(e){}}
function watchList(){if(!D.watch)return null;var mine={};(D.bets||[]).forEach(function(b){mine[b.tk+'|'+b.side]=1;});
  return D.watch.filter(function(w){return !mine[w.tk+'|'+w.side];});}
function etTime(iso){var t=Date.parse(iso);if(isNaN(t))return 'the last update';
  try{return new Date(t).toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',timeZone:'America/New_York'});}catch(e){return 'the last update';}}
function watchSection(){
  var W=watchList();if(W==null)return null;
  var det=mk('details','gwl'),sm=mk('summary'),bd=mk('div','gwlb');det.id='gdwatch';
  det.open=wlOpen();det.addEventListener('toggle',function(){wlKeep(det.open);});
  sm.appendChild(mk('h3','gwlh','Watchlist / Practice · '+W.length));
  sm.appendChild(mk('p','gwls','Practice only. Not your bets, counts or totals.'));det.appendChild(sm);
  if(!W.length){bd.appendChild(mk('p','gplain','No Watchlist picks today.'));det.appendChild(bd);return det;}
  var by={},ord=[];W.forEach(function(w){if(!by[w.game]){by[w.game]=[];ord.push(w.game);}by[w.game].push(w);});
  ord.sort(function(a,b){var A=game(a),B=game(b);return (A?Date.parse(A.start):0)-(B?Date.parse(B.start):0);});
  ord.forEach(function(k){var G=game(k);if(!G)return;var L=LIVE[k],st=state(G,L),card=mk('div','gcard'),head=mk('div','ghead');
    head.appendChild(mk('span','gchip',G.league+' · practice'));head.appendChild(scoreLine(G,L,st));
    head.appendChild(mk('span','gclock'+(st==='in'?'':' later'),clockText(G,L,st)));card.appendChild(head);
    by[k].forEach(function(w){var s=betStatus(w),row=mk('div','gwrow'),nm=mk('div','gname');
      nm.appendChild(document.createTextNode(betName(w)));row.appendChild(topLine(nm,s.cls));
      var sub=mk('div','gsub');sub.appendChild(sideTag(w.side));
      sub.appendChild(mk('span',null,'Watchlist pick · 1 share at '+(w.price!=null?c(w.price):'?')+' when shown, practice only'));
      row.appendChild(sub);
      /* Dec 28 evening (her yes): a pick shown here stays until its game ends; one line says what moved and when. */
      if(w.moved&&w.moved[1])row.appendChild(mk('p','gwmoved','Since '+etTime(w.moved[0])+': '+w.moved[1]));
      if(s.meter&&s.meter.L>0)meterRow(row,s.meter,s.cls);
      var started=Date.parse(G.start)<=Date.now();
      if(started&&!L&&lastOk)row.appendChild(mk('p','gplain','Score not loaded: Game day follows up to 36 games at a time, and games with your bets come first.'));
      else if(s.plain)row.appendChild(mk('p','gplain',s.plain));
      if(s.pstat)row.appendChild(mk('p','gp',s.pstat));
      var k2=kalshiBuy(w),lv=mk('span');lv.dataset.live='wl';lv.dataset.tk=w.tk;lv.dataset.side=w.side;lv.hidden=true;row.appendChild(lv);
      row.appendChild(mk('p','gpr','Kalshi price for this side today: '+(w.price!=null?c(w.price):'?')+' first'+(k2!=null?', '+c(k2)+' now':'')));
      card.appendChild(row);});
    bd.appendChild(card);});
  det.appendChild(bd);return det;
}
function section(title,n){var h=mk('h3','gh',title);if(n!=null)h.appendChild(mk('span','n',String(n)));return h;}
function draw(){
  var groups={},order=[];
  (D.bets||[]).forEach(function(b){var s=betStatus(b);
    if(!groups[b.game]){groups[b.game]=[];order.push(b.game);}groups[b.game].push({b:b,s:s});});
  var live=[],up=[],done=[],count={g:0,w:0,r:0,later:0,f:0,nosc:0},watch=[];
  /* Dec 15: a bet on a finished game counts as finished, not in play (Siena, won 78-77, read as in play). */
  function tally(cls,st){if(st==='post')count.f++;else if(cls==='ok'||cls==='won')count.g++;else if(cls==='close')count.w++;else if(cls==='bad'||cls==='lost')count.r++;else if(cls==='nosc')count.nosc++;else count.later++;}
  order.forEach(function(k){var G=game(k);if(!G)return;var L=LIVE[k],st=state(G,L),f=frac(G,L);
    groups[k].forEach(function(x){tally(x.s.cls,st);
      if(st==='in'&&x.s.cls==='close'&&f>=0.5)watch.push({t:betName(x.b)+' '+x.b.side.toUpperCase(),w:clockText(G,L,st)});});
    (st==='in'?live:st==='post'?done:up).push({G:G,bets:groups[k],st:st,close:groups[k].some(function(x){return x.s.cls==='close';})});});
  var combos=(D.combos||[]).map(function(cb){var s=comboStatus(cb);tally(s.cls);return {cb:cb,s:s};});
  var weather=(D.weather||[]).map(function(w){var s=weatherStatus(w);tally(s.cls);
    if(s.cls==='close')watch.push({t:w.city+' '+w.label+' '+w.side.toUpperCase(),w:'high so far'});return {w:w,s:s};});
  live.sort(function(a,b){return (b.close?1:0)-(a.close?1:0)||Date.parse(a.G.start)-Date.parse(b.G.start);});
  up.sort(function(a,b){return Date.parse(a.G.start)-Date.parse(b.G.start);});
  root.textContent='';
  if(!order.length&&!combos.length&&!weather.length){var e=mk('div','gcard');e.appendChild(mk('b',null,'No games with your bets right now.'));root.appendChild(e);
    var ws0=watchSection();if(ws0)root.appendChild(ws0);if(window.kwPrices)window.kwPrices();return;}
  /* Dec 14 redesign, on her yes: one line up top instead of three tiles and a watch box. The games
     that need watching come first; live games where every bet is looking good fold under them. */
  var sum=mk('p','gsumline'),bits=[];
  var inplay=count.g+count.w+count.r;
  bits.push(inplay+(inplay===1?' bet':' bets')+(live.length?' in '+live.length+(live.length===1?' live game':' live games'):' in play'));
  if(count.w)bits.push(count.w+(count.w===1?' close call':' close calls'));
  if(count.r)bits.push(count.r+' looking bad or lost');
  if(count.nosc)bits.push(count.nosc+' waiting for the score');
  if(count.later)bits.push(count.later+' not started yet');
  if(count.f)bits.push(count.f+' finished');
  bits.forEach(function(t,i){var sp=mk('span',i===1&&count.w?'w':i>0&&/bad/.test(t)?'r':null,t);if(i)sum.appendChild(document.createTextNode(' · '));sum.appendChild(sp);});
  root.appendChild(sum);
  if(live.length){root.appendChild(section('Live now',live.length));
    var lg=GROUPS.map(function(){return [];});
    live.forEach(function(x){x.left=minsLeft(x.G,LIVE[x.G.key]);lg[groupOf(worst(x.bets).r)].push(x);});
    lg.forEach(function(xs,i){if(!xs.length)return;xs.sort(function(a,b){return a.left-b.left;});
      root.appendChild(mk('p','grh',GROUPS[i][1]+' · '+xs.length));var box=mk('div','grbox');
      xs.forEach(function(x){box.appendChild(liveRow(x));});root.appendChild(box);});
    root.appendChild(mk('p','gplain','Worst first, then the game closest to its end. Tap a game for its full card.'));}
  if(combos.length){root.appendChild(section('Your combos',combos.length));
    combos.forEach(function(x){var card=mk('div','gcard'),nm=mk('div','gname');
      nm.appendChild(sideTag(x.cb.side));nm.appendChild(document.createTextNode(x.cb.legs.length+'-leg combo'));
      card.appendChild(topLine(nm,x.s.cls));card.appendChild(subLine(x.cb,null,'every leg has to hit'));if(x.cb.n>0)card.appendChild(tiles(x.cb,{}));
      var ul=mk('ul','glegs');x.s.legs.forEach(function(l){var li=mk('li'),t=mk('span',null,(l.l.side==='no'?'No · ':'')+betName(l.l)+(l.s.plain?' · '+l.s.plain:''));
        li.appendChild(t);li.appendChild(stPill(l.s.cls));ul.appendChild(li);});
      card.appendChild(ul);root.appendChild(card);});}
  if(weather.length){root.appendChild(section('Weather',weather.length));
    weather.forEach(function(x){var card=mk('div','gcard'),nm=mk('div','gname');
      nm.appendChild(sideTag(x.w.side));nm.appendChild(document.createTextNode(x.w.city+' high '+x.w.label));
      card.appendChild(topLine(nm,x.s.cls));card.appendChild(subLine(x.w,null,x.w.pick?'From app pick':'Your own'));
      card.appendChild(mk('p','gplain',x.s.plain));if(x.w.n>0)card.appendChild(tiles(x.w,{}));root.appendChild(card);});}
  if(up.length){root.appendChild(section('Coming up',up.length));up.forEach(function(x){root.appendChild(gameCard(x.G,x.bets,x.st));});}
  if(done.length){root.appendChild(section('Finished',done.length));done.forEach(function(x){root.appendChild(gameCard(x.G,x.bets,x.st));});
    root.appendChild(mk('p','gplain','Finished bets show Locked in or Can’t win from the final score. Kalshi settles them a little later, and My bets has the result then.'));}
  var um=D.unmatched||[];
  if(um.length){var uc=mk('div','gcard');uc.appendChild(mk('b',null,um.length+(um.length===1?' bet I couldn’t match to a game':' bets I couldn’t match to a game')));
    var ul2=mk('ul','glegs');um.forEach(function(b){ul2.appendChild(mk('li',null,b.side.toUpperCase()+' '+(b.label||b.tk)));});uc.appendChild(ul2);root.appendChild(uc);}
  var ws=watchSection();if(ws)root.appendChild(ws);
  if(window.kwPrices)window.kwPrices();
}
function tick(){
  if(!stamp)return;
  if(!lastOk){stamp.textContent=failed?'Scores paused. Showing the last update.':'Matched at '+hhmm(D.built_at)+'.';stamp.className='gstamp'+(failed?' old':'');return;}
  var s=Math.round((Date.now()-lastOk)/1000);
  stamp.textContent='Live scores · '+(s<45?'just now':Math.round(s/60)+' min ago');stamp.className='gstamp on'+(s>180?' old':'');
}
/* Dec 15: started games ask first and the cap is 36, so a busy night (she had 17 games) never drops a live one. */
function wanted(){
  var g=[],now=Date.now();
  (D.games||[]).slice().sort(function(a,b){return Date.parse(a.start)-Date.parse(b.start);}).forEach(function(G){var L=LIVE[G.key];if(L&&L.state==='post'&&L._final)return;
    var t=Date.parse(G.start);if(t-now<3*3600000)g.push(G.sport+'|'+G.id+'|'+G.date);});
  /* Dec 28: Watchlist games after every game with your bets, inside the same cap. */
  var have={};g.forEach(function(x){have[x]=1;});
  (watchList()||[]).map(function(x){return game(x.game);}).filter(function(G){return G;})
    .sort(function(a,b){return Date.parse(a.start)-Date.parse(b.start);}).forEach(function(G){var L=LIVE[G.key];
      if(L&&L.state==='post'&&L._final)return;var k=G.sport+'|'+G.id+'|'+G.date,t=Date.parse(G.start);
      if(!have[k]&&t-now<3*3600000){have[k]=1;g.push(k);}});
  var w=(D.weather||[]).map(function(x){return x.station+'|'+x.since;});
  return {g:g.slice(0,36),w:w.filter(function(v,i,a){return a.indexOf(v)===i;}).slice(0,8)};
}
/* Dec 15: a bet added while scores were loading used to wait for the next 30-second round, showing
   "Not started" on a live game (8 of her 14 live games at 7:32 PM). Now it asks again right away. */
function load(){
  if(busy){again=true;return;}
  if(document.hidden||!window.fetch)return;
  var q=wanted();if(!q.g.length&&!q.w.length){draw();return;}
  busy=true;
  fetch('/api/gameday?g='+encodeURIComponent(q.g.join(','))+'&w='+encodeURIComponent(q.w.join(',')),{credentials:'same-origin',cache:'no-store'})
    .then(function(r){if(!r.ok)throw r.status;return r.json();})
    .then(function(d){for(var k in d.games||{}){var old=LIVE[k];LIVE[k]=d.games[k];if(old&&old.state==='post'&&d.games[k].state==='post')LIVE[k]._final=1;}
      for(var s in d.highs||{})HIGHS[s]=d.highs[s];lastOk=Date.now();failed=0;draw();tick();})
    .catch(function(){failed++;draw();tick();})
    .then(function(){busy=false;if(again){again=false;load();}});
}
/* Dec 15 (on her yes): a bet placed since the last update joins Game day as soon as My bets reads it
   (about once a minute), when its game or player is on today's list from the update. Others still
   show after the next update. list: [{tk, side, n, price, wait, title, bfee, pick}] summed per bet. */
var GS={};((D.cat||{}).gs||[]).forEach(function(x){GS[x]=1;});
window.kwGdAdd=function(list){var CAT=D.cat||{},changed=false;D.bets=D.bets||[];D.games=D.games||[];
  list.forEach(function(f){var parts=String(f.tk||'').split('-');if(parts.length<3)return;
    var b=null;D.bets.forEach(function(x){if(x.tk===f.tk&&x.side===f.side)b=x;});
    if(b&&!b.fresh){if(b._n0==null){b._n0=b.n||0;b._p0=b.paid||0;b._f0=b.bfee||0;b._w0=b.wait||0;}
      var n=b._n0+f.n;if(n>0){b.paid=(b._p0*b._n0+f.price*f.n)/n;b.bfee=(b._f0*b._n0+f.bfee*f.n)/n;}
      if(b.n!==n||b.wait!==b._w0+f.wait){b.n=n;b.wait=b._w0+f.wait;changed=true;}return;}
    var s=parts[0],row=null,key=null;
    if(GS[s]){var e=(CAT.e||{})[s+'-'+parts[1]];if(!e)return;key=e.g;var mine=e.c[parts[2]]||null,G0=game(key)||(CAT.g||{})[key];
      row={kind:'winner',team:mine&&G0?(G0[mine].name||G0[mine].abbr):(f.title||f.tk),mine:mine};}
    else if((CAT.ps||{})[s]){var pe=(CAT.p||{})[parts[1]+'|'+parts[2]],ln=Number(parts[parts.length-1]);
      if(!pe||!(ln>0))return;key=pe[0];row={kind:'prop',player:pe[1],stat:CAT.ps[s][0],stat_words:CAT.ps[s][1],line:ln,mine:pe[2]};}
    if(!row)return;
    if(!game(key)){var G=(CAT.g||{})[key];if(!G)return;D.games.push(G);}
    row.tk=f.tk;row.side=f.side;row.label=f.title||f.tk;row.game=key;row.pick=f.pick?1:0;row.fresh=1;
    if(b){if(b.n!==f.n||b.wait!==f.wait){b.n=f.n;b.paid=f.price;b.bfee=f.bfee;b.wait=f.wait;changed=true;}return;}
    row.n=f.n;row.paid=f.n?f.price:null;row.bfee=f.bfee||0;row.wait=f.wait||0;D.bets.push(row);changed=true;});
  if(changed){draw();load();}};
draw();tick();load();
setInterval(load,30000);setInterval(tick,15000);
document.addEventListener('visibilitychange',function(){if(!document.hidden&&Date.now()-lastOk>30000)load();});
})();</script>"""
