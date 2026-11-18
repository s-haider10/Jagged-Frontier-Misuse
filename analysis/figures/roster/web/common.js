
const NS='http://www.w3.org/2000/svg';
function S(tag,attrs,parent,style){const e=document.createElementNS(NS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);if(style)e.setAttribute('style',style);if(parent)parent.appendChild(e);return e;}
function T(parent,x,y,text,attrs,style){const t=S('text',Object.assign({x,y},attrs||{}),parent,style);t.textContent=text;return t;}
function el(tag,html,cls){const e=document.createElement(tag);if(html!=null)e.innerHTML=html;if(cls)e.className=cls;return e;}
const cv=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const rgb=n=>cv(n).split(',').map(Number);
function ramp(v,max,neg){const m=rgb('--mid'),p=rgb(v<0||neg?'--neg':'--pos'),t=Math.max(0,Math.min(1,Math.abs(v)/max));
  return {bg:'rgb('+m.map((x,i)=>Math.round(x+(p[i]-x)*t)).join(',')+')',dark:t>0.55};}
const pct=(v,d=0)=>v==null?'—':v.toFixed(d)+'%';
const tip=document.createElement('div');tip.className='tip';tip.setAttribute('role','tooltip');document.body.appendChild(tip);
document.addEventListener('pointermove',e=>{const t=e.target.closest&&e.target.closest('[data-tip]');
  if(!t){tip.style.opacity=0;return;}tip.textContent=t.getAttribute('data-tip');tip.style.opacity=1;
  const w=tip.offsetWidth,h=tip.offsetHeight;let x=e.clientX+12,y=e.clientY+14;
  if(x+w>innerWidth-8)x=e.clientX-w-12;if(y+h>innerHeight-8)y=e.clientY-h-12;tip.style.transform='translate('+x+'px,'+y+'px)';});
document.addEventListener('pointerleave',()=>tip.style.opacity=0);
function onTheme(fn){const mq=matchMedia('(prefers-color-scheme:dark)');mq.addEventListener&&mq.addEventListener('change',fn);
  new MutationObserver(fn).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});}
function axisX(g,x,y0,y1,ticks,fmt){ticks.forEach(t=>{S('line',{x1:x(t),x2:x(t),y1:y0,y2:y1},g,'stroke:var(--grid);stroke-width:1');
  T(g,x(t),y1+14,fmt(t),{'text-anchor':'middle','font-size':10},'fill:var(--fg-mute)');});}
// Provider logo beside a model name. lg(name) -> inline HTML; lgSvg(parent,name,x,y,size) -> nested <svg> inside a chart.
function famOf(name){return (D.fam&&D.fam[name])||(D.models&&(D.models.find(m=>m.name===name)||{}).family);}
function lg(name,size=14){const f=famOf(name),s=f&&D.logos&&D.logos[f];return s?`<span class="lgo" style="width:${size}px;height:${size}px">${s}</span>`:'';}
function lgSvg(parent,name,x,y,size=13){const f=famOf(name),s=f&&D.logos&&D.logos[f];if(!s)return;
  const n=new DOMParser().parseFromString(s,'image/svg+xml').documentElement;n.setAttribute('x',x);n.setAttribute('y',y);n.setAttribute('width',size);n.setAttribute('height',size);
  n.setAttribute('style','color:var(--fg)');parent.appendChild(document.importNode(n,true));}
