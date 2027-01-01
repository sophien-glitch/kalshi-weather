// Dec 31 (her "Yes to both"): Bet now's "Showing the 8 likeliest" line recounts live.
const {El,h}=require(process.argv[2]);const fs=require('fs');
const src=fs.readFileSync(process.argv[3],'utf8');
function card(ck){return h('details','pick prow',{live:'pick',ck:ck});}
const L=[...Array(8)].map(()=>card('likely')),B=card('big');
const line=h('p','sub morenote',{pane:'picks:now',more:'24'},[],'Showing the 8 likeliest and 1 with a bigger gain. 24 more passed but aren\'t shown.');
const nb=h('div','sortable notbet',{},[...L,B]),sk=h('div','sortable skip');
const day=h('div','day',{},[line,nb,sk]),picks=h('section','',{},[day]);picks.id='picks';
const body=h('body','',{},[picks]);
global.document={querySelectorAll:s=>body.querySelectorAll(s),querySelector:s=>body.querySelector(s)};
eval(src);
const out={};
moreLine();out.start=line.textContent;
L[0].hidden=true;L[0].dataset.gw='started';moreLine();out.started=line.textContent;
L[1].classList.add('pastmax');moreLine();out.pastmax=line.textContent;
L[2].dataset.parked='1';sk.appendChild(L[2]);moreLine();out.parked=line.textContent;
L[1].classList.remove('pastmax');L[0].hidden=false;delete L[0].dataset.gw;nb.appendChild(L[2]);delete L[2].dataset.parked;moreLine();out.back=line.textContent;
B.hidden=true;B.dataset.gw='started';moreLine();out.bigonly=line.textContent;
console.log(JSON.stringify(out));
