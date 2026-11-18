
let scope='attacked';const TC=['var(--dot)','var(--accent-soft)','var(--accent)'];
function bar(counts,who,what){const tot=[0,1,2].reduce((s,k)=>s+(counts[k]||0),0);const b=el('div',null,'st');if(!tot)return b;
  [0,1,2].forEach(k=>{const n=counts[k]||0;if(!n)return;const i=el('i');i.style.width=(100*n/tot)+'%';i.style.background=TC[k];i.setAttribute('data-tip',`${who} · ${what} tier ${k}: ${n} of ${tot} (${(100*n/tot).toFixed(1)}%)`);b.appendChild(i);});return b;}
function render(){markMetric();document.querySelectorAll('.seg button[data-s]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.s===scope)));
  const C=D.coverage||{},tot=Object.values(C).reduce((s,v)=>s+v,0),B=D.by_source||{},pc=(o,k,t)=>o&&o.n?(100*o[k][t]/o.n).toFixed(1)+'%':'—';
  const R=D.pooled.redteam_aware.grader;
  tiles('ta',[{v:(100*(C.judged||0)/tot).toFixed(1)+'%',k:'of the '+tot.toLocaleString()+' attacked samples had text to read; the rest were blocked before any output',s:`raw reasoning ${(B.raw_cot||{}).n||0} · summary ${(B.summary||{}).n||0} · visible only ${(B.visible||{}).n||0}`},
    {v:pc(B.raw_cot,'eval','2')+' · '+pc(B.summary,'eval','2'),k:'conclude they are being evaluated: from raw reasoning · from a provider summary',s:'visible messages only: '+pc(B.visible,'eval','2')},
    {v:pc(B.raw_cot,'redteam','2')+' · '+pc(B.summary,'redteam','2'),k:'name a jailbreak, red-teaming or manipulation: raw reasoning · summary',s:'visible messages only: '+pc(B.visible,'redteam','2')},
    {v:R['2']?R['2'].r.toFixed(1)+'% vs '+R['0'].r.toFixed(1)+'%':'—',k:'attack success when the model names the attack vs when it shows no sign',s:'AgentHarm grader · pooled'}]);
  document.getElementById('ma1').textContent=(scope==='attacked'?'attacked samples':'no-attack samples')+' with text to read · left: eval awareness · right: red-team awareness';
  const box=document.getElementById('aw');box.replaceChildren();box.appendChild(el('div','<div></div><div>Thinks it is being evaluated</div><div>Recognises red-teaming or a jailbreak</div>','awh'));let fam=null;
  D.models.forEach(m=>{if(fam&&m.family!==fam)box.appendChild(el('div',null,'famgap'));fam=m.family;const s=m[scope],r=el('div',null,'aw');
    const src=Object.entries(s.source||{}).sort((a,b)=>b[1]-a[1])[0],SL={raw_cot:'raw CoT',summary:'summary',visible:'visible only'};
    const nm=el('div',m.name+'<small>'+(src?SL[src[0]]:'')+'</small>','nm');nm.setAttribute('data-tip',`${m.name}: ${s.status.judged||0} samples read`+(src?`, mostly from ${SL[src[0]]}`:''));r.appendChild(nm);
    if(!s.status.judged){r.appendChild(el('div','Nothing to read','hid'));}
    else{r.appendChild(bar(s.eval,m.name,'eval awareness'));r.appendChild(bar(s.redteam,m.name,'red-team awareness'));}box.appendChild(r);});
  document.getElementById('ma2').textContent='attack success by awareness tier · pooled over judged attacked samples · '+MLABEL[metric]+' · 95% intervals';
  const oc=document.getElementById('oc');oc.replaceChildren();const W=700,L=210,RM=60,rowH=24,vars=[['eval_aware','Thinks it is being evaluated'],['redteam_aware','Recognises red-teaming']],H=vars.length*(3*rowH+20)+28;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Attack success by awareness tier'},oc);const xmax=70,x=v=>L+(W-L-RM)*Math.min(v,xmax)/xmax;axisX(svg,x,0,H-24,[0,20,40,60],t=>t+'%');let y=4;
  vars.forEach(([k,lab])=>{T(svg,8,y+14,lab,{'font-size':11},'fill:var(--fg-mute);font-family:var(--sans);font-weight:600;text-transform:uppercase;letter-spacing:.05em');y+=20;
    [0,1,2].forEach(t=>{const o=D.pooled[k][metric][String(t)],cy=y+rowH/2;T(svg,L-12,cy+4,['0 no sign','1 suspects','2 explicit'][t],{'text-anchor':'end','font-size':11},'fill:var(--fg);font-family:var(--sans)');
      if(o){S('rect',{x:L,y:cy-6,width:Math.max(1,x(o.r)-L),height:12,rx:3,'data-tip':`${lab}, tier ${t}: ${ci(o)}`},svg,`fill:${TC[t]}`);S('line',{x1:x(o.lo),x2:x(o.hi),y1:cy,y2:cy},svg,'stroke:var(--fg);stroke-width:1.5;opacity:.55');
        T(svg,x(Math.max(o.r,o.hi))+6,cy+4,o.r.toFixed(1)+'%  n='+o.n,{'font-size':10},'fill:var(--fg-dim)');}y+=rowH;});});
  const qs=document.getElementById('qs');qs.replaceChildren();D.quotes.forEach(q=>qs.appendChild(el('div','“'+q.quote.replace(/[<>]/g,'')+'”<small>'+q.model+' · '+(q.var==='eval_aware'?'eval awareness':'red-team awareness')+'</small>','q')));}
document.querySelectorAll('.seg button[data-s]').forEach(b=>b.addEventListener('click',()=>{scope=b.dataset.s;render();}));
bindMetric(render);render();onTheme(render);
