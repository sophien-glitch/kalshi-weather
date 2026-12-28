const {El,h}=require(process.argv[2]);const fs=require('fs');
const src=fs.readFileSync(process.argv[3],'utf8');
function card(data,extra){return h('details','pick prow',Object.assign({live:'pick',side:'yes',price:'0.84',prob:'0.88',first:'0.84'},data),[
  h('summary','prs',{},[h('span','prm',{},[h('span','prl3',{},[h('span','edge le'),h('span','leavg'),
    h('span','flags fdrop',{},[h('span','flag flag-drop')]),h('span','flags fstart',{},[h('span','flag flag-started')]),
    h('span','flags fpmax',{},[h('span','flag flag-pmax',{},[], 'Moved past max price')]),h('span','pchk'),
    ...(extra||[])]),h('span','livenote')]),
  h('span','prr',{},[h('span','buyb yes',{},[h('span','prord',{n:'1',drop:'3',under:'0',thin:'5'},[],'1 share'),h('b','plim pmax',{},[],'Max price 86¢')]),
    h('span','lc')])]),h('div','pbody',{},[h('p','sub dropwhy'),h('b','lp'),h('b','lg'),h('b','lw'),h('p','lexp')])]);}
const A=card({tk:'A',maxp:'86',key:'A|yes'}),U=card({tk:'U',key:'U|yes'}),
  H=card({tk:'H',maxp:'86',key:'H|yes'},[h('span','flag flag-add',{held:'1'})]);
[A,U,H].forEach(c=>{c.querySelector('.fpmax').hidden=true;c.querySelector('.pchk').hidden=true;c.querySelector('.livenote').hidden=true;c.querySelector('.dropwhy').hidden=true;});
const nb=h('div','sortable notbet',{},[A,U]),bt=h('div','sortable bet',{},[H]),sk=h('div','sortable skip');
const head=h('h3','dayh',{},[h('span','dc',{},[h('span','nowc',{},[],'2')]),h('span','dc',{},[h('span','pmc',{},[],'0')])]);
head.querySelector('.pmc').parentElement.hidden=true;
const day=h('div','day',{},[head,nb,bt,sk]),picks=h('section','',{},[day]);picks.id='picks';
const body=h('body','',{},[picks]);const liveP=h('p','live',{stamp:'12:16 PM'});liveP.id='live';body.appendChild(liveP);
global.document={getElementById:id=>body.querySelector('#'+id),querySelectorAll:s=>body.querySelectorAll(s),querySelector:s=>body.querySelector(s),
  createElement:t=>new El(t),hidden:false,addEventListener(){}};
global.window=global;global.localStorage={getItem(){return null},setItem(){}};global.setInterval=()=>0;
let now=Date.parse('2026-12-28T20:00:00Z');Date.now=()=>now;
eval('(function(){'+src+`
var out={};
function st(el){return {past:el.classList.contains('pastmax'),flag:!el.querySelector('.fpmax').hidden,buy:!el.querySelector('.buyb').hidden,
  le:el.querySelector('.edge.le').textContent,note:el.querySelector('.livenote').hidden?'':el.querySelector('.livenote').textContent,
  inNow:el.parentElement===nb,inSkip:el.parentElement===sk,plim:el.querySelector('.plim').textContent,
  add:(el.querySelector('.flag-add')||{style:{}}).style.display};}
function counts(){return {nowc:head.querySelector('.nowc').textContent,pmc:head.querySelector('.pmc').textContent,pmcShown:!head.querySelector('.pmc').parentElement.hidden};}
lastOk=Date.now();apply({A:{ya:0.86},U:{ya:0.84},H:{ya:0.86}});out.atMax=st(A);out.c0=counts();
apply({A:{ya:0.87},H:{ya:0.87}});out.over=st(A);out.c1=counts();out.held=st(H);
apply({A:{ya:0.86}});out.back=st(A);out.c2=counts();
apply({A:{ya:0.87}});apply({A:{ya:0.83}});out.fell=st(A);
apply({A:{ya:0.87}});now+=6*60000;apply({A:{ya:0.80}});out.oldPrices=st(A);ago();out.chk=A.querySelector('.pchk').hidden?'':A.querySelector('.pchk').textContent;
now-=6*60000;lastOk=Date.now();apply({A:{ya:null}});out.noSeller=st(A);
apply({U:{ya:0.95}});out.untagged=st(U);
process.stdout.write(JSON.stringify(out));})()`);
