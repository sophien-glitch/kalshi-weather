// A tiny DOM for the page scripts' tests: elements, classes, data attributes, hidden, and the
// selectors the scripts use (tag, .class, #id, [attr], [attr="v"], :not(...), :scope>, descendants).
function parseSimple(s){const r={tag:null,id:null,cls:[],attrs:[],nots:[]};let i=0;
  const m=s.match(/^[a-zA-Z][a-zA-Z0-9]*/);if(m){r.tag=m[0].toLowerCase();i=m[0].length;}
  while(i<s.length){const ch=s[i];
    if(ch==='.'){const m2=s.slice(i+1).match(/^[\w-]+/);r.cls.push(m2[0]);i+=1+m2[0].length;}
    else if(ch==='#'){const m2=s.slice(i+1).match(/^[\w-]+/);r.id=m2[0];i+=1+m2[0].length;}
    else if(ch==='['){const j=s.indexOf(']',i);const body=s.slice(i+1,j);const mm=body.match(/^([\w-]+)(?:([\^]?=)["']?([^"']*)["']?)?$/);
      r.attrs.push({k:mm[1],op:mm[2]||null,v:mm[3]});i=j+1;}
    else if(s.startsWith(':not(',i)){let d=0,j=i+4;for(;j<s.length;j++){if(s[j]==='(')d++;if(s[j]===')'){d--;if(d===0)break;}}
      r.nots.push(parseSimple(s.slice(i+5,j)));i=j+1;}
    else if(s.startsWith(':scope',i)){r.scope=true;i+=6;}
    else throw new Error('selector '+s);}
  return r;}
function attrOf(e,k){if(k==='hidden')return e.hidden?'':null;if(k.startsWith('data-')){const n=k.slice(5).replace(/-(\w)/g,(_,c)=>c.toUpperCase());return e.dataset[n]!==undefined?String(e.dataset[n]):null;}
  if(k==='id')return e.id||null;return e.attrs&&e.attrs[k]!==undefined?e.attrs[k]:null;}
function matchSimple(e,r,scope){if(r.scope)return e===scope;if(r.tag&&e.tagName!==r.tag)return false;if(r.id&&e.id!==r.id)return false;
  for(const c of r.cls)if(!e.classList.contains(c))return false;
  for(const a of r.attrs){const v=attrOf(e,a.k);if(v===null)return false;if(a.op==='='&&v!==a.v)return false;if(a.op==='^='&&!v.startsWith(a.v))return false;}
  for(const n of r.nots)if(matchSimple(e,n,scope))return false;return true;}
function parseSel(sel){return sel.split(',').map(x=>x.trim()).map(x=>{const toks=x.replace(/\s*>\s*/g,' > ').split(/\s+/);const parts=[];let child=false;
  for(const t of toks){if(t==='>'){child=true;continue;}parts.push({r:parseSimple(t),child});child=false;}return parts;});}
function matches(e,parts,scope){let k=parts.length-1;if(!matchSimple(e,parts[k].r,scope))return false;let cur=e;
  for(k=k-1;k>=0;k--){const viaChild=parts[k+1].child;let p=cur.parentElement,ok=false;
    while(p){if(matchSimple(p,parts[k].r,scope)){ok=true;break;}if(viaChild)break;p=p.parentElement;}
    if(!ok)return false;cur=p;}return true;}
class El{constructor(tag,cls){this.tagName=tag;this.children=[];this.parentElement=null;this.dataset={};this.style={};this.hidden=false;this._t='';this.attrs={};this._l={};this.open=false;
  const s=new Set((cls||'').split(' ').filter(Boolean));this.classList={s,add:c=>s.add(c),remove:c=>s.delete(c),contains:c=>s.has(c),toggle:(c,on)=>{if(on===undefined)on=!s.has(c);on?s.add(c):s.delete(c);return on;}};}
  get className(){return [...this.classList.s].join(' ');}set className(v){this.classList.s.clear();String(v).split(' ').filter(Boolean).forEach(c=>this.classList.s.add(c));}
  get textContent(){return this._t+this.children.map(c=>c.textContent).join('');}set textContent(v){this._t=String(v);this.children=[];}
  get innerHTML(){return this.textContent;}set innerHTML(v){this._t=String(v).replace(/<[^>]*>/g,'');this.children=[];}
  get parentNode(){return this.parentElement;}get firstChild(){return this.children[0]||null;}
  get nextElementSibling(){const p=this.parentElement;if(!p)return null;const i=p.children.indexOf(this);return p.children[i+1]||null;}
  appendChild(c){if(c.parentElement)c.remove();c.parentElement=this;this.children.push(c);return c;}
  insertBefore(c,ref){if(c.parentElement)c.remove();c.parentElement=this;const i=ref?this.children.indexOf(ref):-1;if(i<0)this.children.push(c);else this.children.splice(i,0,c);return c;}
  remove(){const p=this.parentElement;if(p){p.children.splice(p.children.indexOf(this),1);this.parentElement=null;}}
  setAttribute(k,v){this.attrs[k]=String(v);if(k==='id')this.id=String(v);}removeAttribute(k){delete this.attrs[k];}getAttribute(k){return attrOf(this,k);}
  addEventListener(t,f){(this._l[t]=this._l[t]||[]).push(f);}fire(t){(this._l[t]||[]).forEach(f=>f({target:this}));}
  _all(){const out=[];const w=x=>{for(const k of x.children){if(k instanceof El){out.push(k);w(k);}}};w(this);return out;}
  querySelectorAll(sel){const ps=parseSel(sel);return this._all().filter(e=>ps.some(p=>matches(e,p,this)));}
  querySelector(sel){return this.querySelectorAll(sel)[0]||null;}
  closest(sel){const ps=parseSel(sel);let x=this;while(x){if(ps.some(p=>matches(x,p,null)))return x;x=x.parentElement;}return null;}}
function h(tag,cls,data,kids,text){const e=new El(tag,cls);Object.assign(e.dataset,data||{});(kids||[]).forEach(k=>e.appendChild(k));if(text)e._t=text;return e;}
module.exports={El,h};
