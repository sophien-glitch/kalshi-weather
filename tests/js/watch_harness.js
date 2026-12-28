const {El,h}=require(process.argv[2]);const fs=require('fs');
const inp=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));const src=fs.readFileSync(process.argv[4],'utf8');
const store={};global.localStorage={getItem:k=>store[k]===undefined?null:store[k],setItem:(k,v)=>{store[k]=String(v)},removeItem:k=>{delete store[k]}};
global.sessionStorage={getItem:()=>null,setItem(){}};
let now=Date.parse(inp.now);Date.now=()=>now;global.setInterval=()=>0;
const asked=[];let liveOn=inp.live||{};
global.fetch=(url)=>{const q=decodeURIComponent(url.split('g=')[1].split('&')[0]).split(',').filter(Boolean);asked.push(q);
  const games={};q.forEach(s=>{const [sp,id]=s.split('|');if(liveOn[sp+'|'+id])games[sp+'|'+id]=liveOn[sp+'|'+id];});
  return Promise.resolve({ok:true,json:()=>Promise.resolve({games,highs:{}})});};
function page(){const root=new El('div');root.id='gdroot';const stamp=new El('p');stamp.id='gdstamp';const body=new El('body');
  body.appendChild(root);body.appendChild(stamp);
  global.document={getElementById:id=>id==='gddata'?{textContent:JSON.stringify(inp.data)}:body.querySelector('#'+id),
    createElement:t=>new El(t),createElementNS:(ns,t)=>new El(t),createTextNode:t=>({textContent:t}),hidden:false,
    _l:[],addEventListener(t,f){this._l.push(f)},querySelector:()=>null,querySelectorAll:()=>[]};
  global.window=global;window.KW_PRICES=inp.prices||{};
  eval(src);return root;}
function wl(root){return root.querySelector('#gdwatch');}
function txt(e){return e?e.textContent:'';}
const out={};
let root=page();
setTimeout(()=>{
  const w=wl(root);out.summary=txt(root.children[0]);out.closed=w?!w.open:null;out.head=w?txt(w.children[0]):null;
  out.body=w?txt(w.children[1]):null;out.asked=asked.slice();
  w.open=true;w.fire('toggle');out.stored=localStorage.getItem('kw-watch-open');
  // a live refresh redraws Game day
  liveOn=inp.live2||liveOn;now+=30000;window.kwGdAdd([]);document._l.forEach(f=>f());
  setTimeout(()=>{
    out.afterRefresh=wl(root).open;out.bodyLive=txt(wl(root).children[1]);out.summary2=txt(root.children[0]);
    // the hourly page update rebuilds the page
    root=page();
    setTimeout(()=>{out.afterRebuild=wl(root).open;
      // leave the tab and come back
      document.hidden=true;document._l.forEach(f=>f());document.hidden=false;now+=60000;document._l.forEach(f=>f());
      setTimeout(()=>{out.afterTab=wl(root).open;
        wl(root).open=false;wl(root).fire('toggle');out.storedClosed=localStorage.getItem('kw-watch-open');
        process.stdout.write(JSON.stringify(out));},20);},20);},20);},20);
