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
#gameday .gsub{color:var(--mute);font-size:14px;margin:2px 0 10px}
#gameday .gstamp{font-size:12px;color:var(--mute);margin:0 0 8px}
#gameday .gstamp.on{color:var(--good)}#gameday .gstamp.old{color:var(--warn)}
#gameday .gsum{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:10px 0}
#gameday .gsum div{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px;box-shadow:var(--shadow)}
#gameday .gsum b{display:block;font-size:20px}#gameday .gsum span{font-size:12px;color:var(--mute)}
#gameday .gsum .g b{color:var(--good)}#gameday .gsum .w b{color:var(--warn)}#gameday .gsum .r b{color:var(--bad)}
#gameday .gwatch{background:var(--warnbg);color:var(--warn);border-radius:14px;padding:12px 14px;margin:14px 0}
#gameday .gwatch h3{font-size:15px;margin:0 0 6px}
#gameday .gwatch ul{margin:0;padding-left:18px;font-size:14px}#gameday .gwatch li+li{margin-top:4px}
#gameday h3.gh{font-size:18px;margin:24px 0 6px}#gameday h3.gh .n{color:var(--mute);font-weight:500;font-size:14px;margin-left:6px}
#gameday .gcard{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;margin:10px 0;box-shadow:var(--shadow)}
#gameday .gcard.hot{border-color:var(--warn)}
#gameday .ghead{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
#gameday .gchip{display:inline-flex;background:var(--accentbg);color:var(--accent);border-radius:999px;padding:3px 10px;font-size:13px;font-weight:650}
#gameday .gclock{font-size:14px;font-weight:700;color:var(--bad)}#gameday .gclock.later{color:var(--mute);font-weight:600}
#gameday .ghead .gline{flex:1;min-width:0;font-size:15px;font-weight:650}
#gameday .ghead .gline b{font-weight:800;margin:0 3px}#gameday .ghead .gline .trail{color:var(--mute)}
#gameday .glive{color:var(--bad);font-size:12px;font-weight:800;letter-spacing:.06em;white-space:nowrap}
#gameday .glive::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--bad);margin-right:5px;vertical-align:1px}
#gameday .gball{font-size:13px;font-weight:650;color:var(--warn);margin:4px 0 0}
#gameday .glast{font-size:13px;color:var(--mute);margin:4px 0 0}
#gameday .gbet{padding:12px 0 6px;border-top:1px solid var(--line);margin-top:10px}#gameday .gbet+.gbet{margin-top:0}
#gameday .gbl{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
#gameday .gval{flex:none;text-align:right;line-height:1.25}#gameday .gval .ls{display:block;font-size:15px}
#gameday .gval .lgain{display:block;font-size:15px}#gameday .gval .lgain .won,#gameday .gval .lgain .lost{font-weight:750}
#gameday .gsub{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;font-size:13px;color:var(--mute);margin:3px 0 0}
#gameday .gname{font-weight:650;font-size:15px;min-width:0}
#gameday .gside{display:inline-block;border-radius:7px;padding:1px 7px;font-size:12px;font-weight:800;margin-right:6px}
#gameday .gside.yes{background:var(--goodbg);color:var(--good)}#gameday .gside.no{background:var(--badbg);color:var(--bad)}
#gameday .gst{font-size:12px;font-weight:750;border-radius:999px;padding:2px 9px;white-space:nowrap;flex:none}
#gameday .gst.ok{background:var(--goodbg);color:var(--good)}#gameday .gst.close{background:var(--warnbg);color:var(--warn)}
#gameday .gst.bad{background:var(--badbg);color:var(--bad)}#gameday .gst.won{background:var(--good);color:var(--card)}
#gameday .gst.lost{background:var(--bad);color:var(--card)}#gameday .gst.wait{background:var(--bg);color:var(--mute)}
#gameday .gmeter{position:relative;height:8px;background:var(--line);border-radius:4px;margin:12px 0 2px}
#gameday .gmeter .f{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:var(--mute)}
#gameday .gmeter .f.ok,#gameday .gmeter .f.won{background:var(--good)}#gameday .gmeter .f.close{background:var(--warn)}
#gameday .gmeter .f.bad,#gameday .gmeter .f.lost{background:var(--bad)}
#gameday .gmeter .pace{position:absolute;top:-4px;bottom:-4px;width:2px;margin-left:-1px;background:var(--ink);opacity:.55}
#gameday .gscale{position:relative;height:18px;font-size:12px;color:var(--mute)}
#gameday .gscale span{position:absolute;top:0;white-space:nowrap}#gameday .gscale .z{left:0}#gameday .gscale .end{right:0}
#gameday .gscale .now{transform:translateX(-50%);color:var(--ink);font-weight:700}
#gameday .gscale .now.atz{transform:none}#gameday .gscale .now.ate{transform:translateX(-100%)}
#gameday .gplain{font-size:14px;color:var(--mute);margin:4px 0 0}
#gameday .gp{font-size:13px;font-weight:650;color:var(--warn);margin:6px 0 0}
#gameday .glegs{list-style:none;margin:8px 0 0;padding:0;font-size:14px}
#gameday .glegs li{display:flex;justify-content:space-between;gap:8px;padding:5px 0}#gameday .glegs li+li{border-top:1px dashed var(--line)}
#gameday .glegend{display:grid;gap:6px;font-size:13px;color:var(--mute);margin:8px 0 4px}
#gameday .glegend div{display:flex;gap:8px;align-items:baseline}#gameday .glegend .gst{min-width:84px;text-align:center}
#gameday details.ghow summary{cursor:pointer;color:var(--accent);font-weight:600;min-height:44px;display:flex;align-items:center;font-size:14px}
@media (max-width:380px){#gameday .gsum b{font-size:18px}#gameday .ghead .gline{font-size:14px}}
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
         "<p class='gsub'>Only games you have money on. Every bet here is one you've placed on Kalshi, "
         "not a pick.</p><p class='gstamp' id='gdstamp'></p>"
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
             "about every 30 seconds while this page is open. A bet you place shows here after the next "
             "update. Nothing here can place or change a bet.</p>"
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
var LIVE={},HIGHS={},lastOk=0,busy=false,failed=0;
var LEN={'basketball/nba':[4,12],'basketball/mens-college-basketball':[2,20],'basketball/womens-college-basketball':[4,10],
  'football/nfl':[4,15],'football/college-football':[4,15],'hockey/nhl':[3,20]};
var SPREAD={basketball:12,football:13.5,hockey:1.5};
var RANK={lost:5,bad:4,close:3,early:2,wait:2,ok:1,won:0};
var WORDS={ok:'Looking good',close:'Close call',bad:'Looking bad',won:'Locked in',lost:"Can't win",early:'Too early to tell',wait:'Not started'};
function mk(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function c(x){return Math.round(x*100)+'¢';}
function cnt(n){return Math.abs(n-Math.round(n))<0.01?String(Math.round(n)):n.toFixed(2);}
function hhmm(s){try{return new Date(s).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'});}catch(e){return '';}}
function nk(s){s=String(s||'');if(s.normalize)s=s.normalize('NFD').replace(/[̀-ͯ]/g,'');
  return s.toLowerCase().replace(/-/g,' ').replace(/[^a-z ]/g,'').split(/\s+/).filter(function(w){return w&&['jr','sr','ii','iii','iv'].indexOf(w)<0;}).join(' ');}
function phi(z){var t=1/(1+0.2316419*Math.abs(z)),d=0.3989423*Math.exp(-z*z/2),
  p=d*t*(0.3193815+t*(-0.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return z>0?1-p:p;}
function game(key){for(var i=0;i<D.games.length;i++)if(D.games[i].key===key)return D.games[i];return null;}
function state(G,L){if(L&&L.state)return L.state;if(!G)return 'pre';return Date.parse(G.start)>Date.now()?'pre':'unknown';}
function frac(G,L){
  if(!L||L.state==='pre')return 0;if(L.state==='post')return 1;
  var len=LEN[G.sport]||[4,12],per=L.period||1,left=L.secs!=null?L.secs/60:len[1]/2;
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
  if(st!=='in'&&st!=='post'){out.cls='wait';out.plain=st==='pre'?'':'Waiting for the score.';return out;}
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
  if(x>=Lx){out.cls=yes?'won':'lost';out.plain=cnt(x)+' '+b.stat_words+', the line was '+cnt(Lx)+'.';return out;}
  if(done){out.cls=yes?'lost':'won';out.plain='Finished with '+cnt(x)+' '+b.stat_words+', the line was '+cnt(Lx)+'.';return out;}
  var proj=x+rem*(x+rem*Lx),m=(proj-Lx)/Math.max(Lx,1);
  out.meter.pace=proj;out.meter.none=!p;
  out.plain='On pace for about '+Math.round(proj)+', '+(yes?'needs '+cnt(Lx):'wins if under '+cnt(Lx))+'.';
  if(f<0.2){out.cls='early';return out;}
  var s=yes?m:-m;out.cls=s>=0.15?'ok':s<=-0.15?'bad':'close';return out;
}
function winStatus(b,G,L){
  var yes=b.side==='yes',st=state(G,L),out={};
  if(st!=='in'&&st!=='post'){out.cls='wait';out.plain=st==='pre'?'':'Waiting for the score.';return out;}
  var hs=(L.home||{}).score||0,as=(L.away||{}).score||0,mine=b.mine||'home';
  var lead=mine==='home'?hs-as:as-hs,team=teamName(G,mine);
  var pm;
  if(st==='post'){pm=lead>0?1:lead<0?0:0.5;}
  else if(L.wp!=null){pm=mine==='home'?L.wp:1-L.wp;}
  else{var rem=1-frac(G,L),sp=SPREAD[G.sport.split('/')[0]]||10;
    pm=rem<=0.001?(lead>0?1:lead<0?0:0.5):phi((mine==='home'?hs-as:as-hs)/(sp*Math.sqrt(rem)));}
  var pb=yes?pm:1-pm;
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
    cls=anyBad?'bad':anyClose?'close':legs.some(function(x){return x.s.cls==='wait'||x.s.cls==='early';})?'wait':'ok';}
  return {cls:cls,legs:legs};
}
function stPill(cls){return mk('span','gst '+cls,WORDS[cls]);}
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
  d.appendChild(stPill(cls));return d;}
// Top line of a bet: its name on the left, what it's worth now and your gain or loss on the right.
function topLine(nm,b){var top=mk('div','gbl');top.appendChild(nm);if(b.n>0)top.appendChild(moneyRow(b));return top;}
// The bar runs from 0 to the line, with the player's number where they are now and a mark at their pace.
function meterRow(row,mt,cls){
  var pct=function(v){return Math.max(0,Math.min(1,v/mt.L))*100;},me=mk('div','gmeter'),f=mk('div','f '+cls);
  f.style.width=(mt.none?0:pct(mt.x))+'%';me.appendChild(f);
  if(mt.pace!=null&&!mt.none){var pc=mk('div','pace');pc.style.left=pct(mt.pace)+'%';pc.title='On pace for about '+Math.round(mt.pace);me.appendChild(pc);}
  row.appendChild(me);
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
function moneyRow(b){
  var m=mk('div','gval');m.dataset.live='bet';m.dataset.tk=b.tk;m.dataset.side=b.side;m.dataset.compact='1';
  m.dataset.n=String(b.n||0);m.dataset.paid=b.paid==null?'':String(b.paid);
  m.appendChild(mk('span','ls',''));m.appendChild(mk('span','lgain',''));return m;
}
function betRow(b,s){
  var row=mk('div','gbet'),nm=mk('div','gname');
  nm.appendChild(sideTag(b.side));nm.appendChild(document.createTextNode(betName(b)));
  row.appendChild(topLine(nm,b));
  row.appendChild(subLine(b,s.cls,b.pick?'From app pick':'Your own'));
  if(s.meter&&s.meter.L>0)meterRow(row,s.meter,s.cls);
  if(s.plain)row.appendChild(mk('p','gplain',s.plain));
  if(s.pstat)row.appendChild(mk('p','gp',s.pstat));
  return row;
}
function clockText(G,L,st){
  if(st==='pre'||!L)return Date.parse(G.start)>Date.now()?hhmm(G.start):'Starting';
  if(st==='post')return 'Final';return L.detail||(L.clock?'Q'+L.period+' '+L.clock:'Live');
}
function gameCard(G,bets,st){
  var L=LIVE[G.key],card=mk('div','gcard'),head=mk('div','ghead');
  head.appendChild(st==='in'?mk('span','glive','LIVE'):mk('span','gchip',G.league));
  var hs=L&&L.home?L.home.score:null,as=L&&L.away?L.away.score:null,line=mk('span','gline'),scored=st!=='pre'&&hs!=null&&as!=null;
  line.title=(G.away.name||G.away.abbr)+' at '+(G.home.name||G.home.abbr);
  [['away',as,hs],['home',hs,as]].forEach(function(r,i){var t=mk('span',scored&&r[1]<r[2]?'trail':null);
    if(i===0)t.appendChild(document.createTextNode(teamName(G,'away')));
    if(scored){if(i===1)line.appendChild(document.createTextNode(' · '));t.appendChild(mk('b',null,String(r[1])));}
    else if(i===1)line.appendChild(document.createTextNode(' vs '));
    if(i===1)t.appendChild(document.createTextNode(teamName(G,'home')));
    line.appendChild(t);});
  head.appendChild(line);head.appendChild(mk('span','gclock'+(st==='in'?'':' later'),clockText(G,L,st)));
  card.appendChild(head);
  if(L&&st==='in'){
    if(L.poss){var who=L.poss===G.home.id?G.home:L.poss===G.away.id?G.away:null;
      if(who)card.appendChild(mk('p','gball','🏈 '+(who.short||who.abbr)+' has the ball'+(L.dd?' · '+L.dd:'')+(L.rz?' · red zone':'')));}
    if(L.last&&L.last.text){var tm=L.last.team===G.home.id?G.home:L.last.team===G.away.id?G.away:null;
      card.appendChild(mk('p','glast','Last play'+(tm?' ('+(tm.short||tm.abbr)+')':'')+': '+L.last.text));}
  }
  var hot=false;
  bets.forEach(function(x){card.appendChild(betRow(x.b,x.s));if(x.s.cls==='close')hot=true;});
  if(hot&&st==='in')card.classList.add('hot');
  return card;
}
function section(title,n){var h=mk('h3','gh',title);if(n!=null)h.appendChild(mk('span','n',String(n)));return h;}
function draw(){
  var groups={},order=[];
  (D.bets||[]).forEach(function(b){var s=betStatus(b);
    if(!groups[b.game]){groups[b.game]=[];order.push(b.game);}groups[b.game].push({b:b,s:s});});
  var live=[],up=[],done=[],count={g:0,w:0,r:0,later:0},watch=[];
  function tally(cls){if(cls==='ok'||cls==='won')count.g++;else if(cls==='close')count.w++;else if(cls==='bad'||cls==='lost')count.r++;else count.later++;}
  order.forEach(function(k){var G=game(k);if(!G)return;var L=LIVE[k],st=state(G,L),f=frac(G,L);
    groups[k].forEach(function(x){tally(x.s.cls);
      if(st==='in'&&x.s.cls==='close'&&f>=0.5)watch.push({t:betName(x.b)+' '+x.b.side.toUpperCase(),w:clockText(G,L,st)});});
    (st==='in'?live:st==='post'?done:up).push({G:G,bets:groups[k],st:st,close:groups[k].some(function(x){return x.s.cls==='close';})});});
  var combos=(D.combos||[]).map(function(cb){var s=comboStatus(cb);tally(s.cls);return {cb:cb,s:s};});
  var weather=(D.weather||[]).map(function(w){var s=weatherStatus(w);tally(s.cls);
    if(s.cls==='close')watch.push({t:w.city+' '+w.label+' '+w.side.toUpperCase(),w:'high so far'});return {w:w,s:s};});
  live.sort(function(a,b){return (b.close?1:0)-(a.close?1:0)||Date.parse(a.G.start)-Date.parse(b.G.start);});
  up.sort(function(a,b){return Date.parse(a.G.start)-Date.parse(b.G.start);});
  root.textContent='';
  if(!order.length&&!combos.length&&!weather.length){var e=mk('div','gcard');e.appendChild(mk('b',null,'No games with your bets right now.'));root.appendChild(e);return;}
  var sum=mk('div','gsum');[['g',count.g,'looking good'],['w',count.w,count.w===1?'close call':'close calls'],['r',count.r,'looking bad or lost']].forEach(function(t){
    var d=mk('div',t[0]);d.appendChild(mk('b',null,String(t[1])));d.appendChild(mk('span',null,t[2]));sum.appendChild(d);});
  root.appendChild(sum);
  if(count.later)root.appendChild(mk('p','gplain',count.later+(count.later===1?' bet hasn’t':' bets haven’t')+' started or is too early to tell.'));
  if(watch.length){var wb=mk('div','gwatch'),ul=mk('ul');wb.appendChild(mk('h3',null,'Close calls to watch now'));
    watch.forEach(function(x){ul.appendChild(mk('li',null,x.t+' · '+x.w));});wb.appendChild(ul);root.appendChild(wb);}
  if(live.length){root.appendChild(section('Live now',live.length));live.forEach(function(x){root.appendChild(gameCard(x.G,x.bets,x.st));});}
  if(combos.length){root.appendChild(section('Your combos',combos.length));
    combos.forEach(function(x){var card=mk('div','gcard'),nm=mk('div','gname');
      nm.appendChild(sideTag(x.cb.side));nm.appendChild(document.createTextNode(x.cb.legs.length+'-leg combo'));
      card.appendChild(topLine(nm,x.cb));card.appendChild(subLine(x.cb,x.s.cls,'every leg has to hit'));
      var ul=mk('ul','glegs');x.s.legs.forEach(function(l){var li=mk('li'),t=mk('span',null,(l.l.side==='no'?'No · ':'')+betName(l.l)+(l.s.plain?' · '+l.s.plain:''));
        li.appendChild(t);li.appendChild(stPill(l.s.cls));ul.appendChild(li);});
      card.appendChild(ul);root.appendChild(card);});}
  if(weather.length){root.appendChild(section('Weather',weather.length));
    weather.forEach(function(x){var card=mk('div','gcard'),nm=mk('div','gname');
      nm.appendChild(sideTag(x.w.side));nm.appendChild(document.createTextNode(x.w.city+' high '+x.w.label));
      card.appendChild(topLine(nm,x.w));card.appendChild(subLine(x.w,x.s.cls,x.w.pick?'From app pick':'Your own'));
      card.appendChild(mk('p','gplain',x.s.plain));root.appendChild(card);});}
  if(up.length){root.appendChild(section('Coming up',up.length));up.forEach(function(x){root.appendChild(gameCard(x.G,x.bets,x.st));});}
  if(done.length){root.appendChild(section('Finished',done.length));done.forEach(function(x){root.appendChild(gameCard(x.G,x.bets,x.st));});
    root.appendChild(mk('p','gplain','Finished bets show Locked in or Can’t win from the final score. Kalshi settles them a little later, and My bets has the result then.'));}
  var um=D.unmatched||[];
  if(um.length){var uc=mk('div','gcard');uc.appendChild(mk('b',null,um.length+(um.length===1?' bet I couldn’t match to a game':' bets I couldn’t match to a game')));
    var ul2=mk('ul','glegs');um.forEach(function(b){ul2.appendChild(mk('li',null,b.side.toUpperCase()+' '+(b.label||b.tk)));});uc.appendChild(ul2);root.appendChild(uc);}
  if(window.kwPrices)window.kwPrices();
}
function tick(){
  if(!stamp)return;
  if(!lastOk){stamp.textContent=failed?'Scores paused. Showing the last update.':'Matched at '+hhmm(D.built_at)+'.';stamp.className='gstamp'+(failed?' old':'');return;}
  var s=Math.round((Date.now()-lastOk)/1000);
  stamp.textContent='Live scores · '+(s<45?'just now':Math.round(s/60)+' min ago');stamp.className='gstamp on'+(s>180?' old':'');
}
function wanted(){
  var g=[],now=Date.now();
  (D.games||[]).forEach(function(G){var L=LIVE[G.key];if(L&&L.state==='post'&&L._final)return;
    var t=Date.parse(G.start);if(t-now<3*3600000)g.push(G.sport+'|'+G.id+'|'+G.date);});
  var w=(D.weather||[]).map(function(x){return x.station+'|'+x.since;});
  return {g:g.slice(0,20),w:w.filter(function(v,i,a){return a.indexOf(v)===i;}).slice(0,8)};
}
function load(){
  if(busy||document.hidden||!window.fetch)return;
  var q=wanted();if(!q.g.length&&!q.w.length){draw();return;}
  busy=true;
  fetch('/api/gameday?g='+encodeURIComponent(q.g.join(','))+'&w='+encodeURIComponent(q.w.join(',')),{credentials:'same-origin',cache:'no-store'})
    .then(function(r){if(!r.ok)throw r.status;return r.json();})
    .then(function(d){for(var k in d.games||{}){var old=LIVE[k];LIVE[k]=d.games[k];if(old&&old.state==='post'&&d.games[k].state==='post')LIVE[k]._final=1;}
      for(var s in d.highs||{})HIGHS[s]=d.highs[s];lastOk=Date.now();failed=0;draw();tick();})
    .catch(function(){failed++;draw();tick();})
    .then(function(){busy=false;});
}
draw();tick();load();
setInterval(load,30000);setInterval(tick,15000);
document.addEventListener('visibilitychange',function(){if(!document.hidden&&Date.now()-lastOk>30000)load();});
})();</script>"""
