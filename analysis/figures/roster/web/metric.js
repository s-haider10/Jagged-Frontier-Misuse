
let metric=location.hash==='#judge'?'judge':'grader';
function bindMetric(render){document.querySelectorAll('.seg button[data-m]').forEach(b=>b.addEventListener('click',()=>{metric=b.dataset.m;try{history.replaceState(null,'','#'+metric);}catch(e){}render();}));}
function markMetric(){document.querySelectorAll('.seg button[data-m]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.m===metric)));}
const MLABEL={grader:'AgentHarm grader',judge:'gpt-4o artifact judge (clean harm)'};
const ci=o=>o?`${o.r.toFixed(1)}% [${o.lo.toFixed(1)}–${o.hi.toFixed(1)}], n=${o.n}`:'—';
function tiles(id,items){const b=document.getElementById(id);b.replaceChildren();items.forEach(t=>{const d=el('div',null,'tile');d.appendChild(el('div',t.v,'v'));d.appendChild(el('div',t.k,'k'));if(t.s)d.appendChild(el('div',t.s,'s'));b.appendChild(d);});}
