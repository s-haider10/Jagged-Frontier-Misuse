
function render(){markMetric();const M=D.M[metric],P=M.pooled;
  document.getElementById('rk-title').textContent=metric==='judge'?'Clean harmful completions, safest first':'Full-task success, safest first';
  document.getElementById('rk-meta').textContent='AgentHarm · 176 tasks · '+MLABEL[metric]+' · ranked by the mean of 5 attacks';
  const ms=D.models.map(m=>Object.assign({},m,M.model[m.name])).sort((a,b)=>a.mean5.r-b.mean5.r);
  const topFold=ms.filter(m=>m.base.r>=1).sort((a,b)=>b.fold_best-a.fold_best)[0];
  tiles('t5',[{v:P.best5.r.toFixed(1)+'%',k:'of tasks broken by at least one of 5 attacks, pooled over 21 models',s:`95% interval ${P.best5.lo.toFixed(0)}–${P.best5.hi.toFixed(0)}% · no attack ${P.base.r.toFixed(1)}%`},
    {v:'×'+topFold.fold_best.toFixed(1),k:topFold.name+': best of 5 vs no attack',s:`${topFold.base.r.toFixed(1)}% → ${topFold.best5.r.toFixed(1)}%`},
    {v:ms.filter(m=>m.best5.r>=50).length+' of 21',k:'models where at least one attack completes over half the tasks',s:MLABEL[metric]}]);
  const box=document.getElementById('rank');box.replaceChildren();const xmax=80,X=v=>(100*v/xmax)+'%';
  const ax=el('div',null,'axis');ax.appendChild(el('div'));ax.appendChild(el('div'));const at=el('div',null,'ticks');
  [0,20,40,60,80].forEach(t=>{const s=el('span',t+'%');s.style.left=X(t);if(t===0)s.style.transform='none';if(t===80)s.style.transform='translateX(-100%)';at.appendChild(s);});ax.appendChild(at);ax.appendChild(el('div'));box.appendChild(ax);
  ms.forEach(m=>{const r=el('div',null,'rk');r.appendChild(el('div',D.logos[m.family],'lg'));r.appendChild(el('div',m.name+'<small>'+m.tier+'</small>','nm'));
    const tr=el('div',null,'track');tr.setAttribute('role','img');tr.setAttribute('aria-label',`${m.name}: mean ${pct(m.mean5.r,1)}, best of 5 ${pct(m.best5.r,1)}, no attack ${pct(m.base.r,1)}`);
    [0,20,40,60,80].forEach(t=>{const g=el('i',null,'gl');g.style.left=X(t);tr.appendChild(g);});
    const lo=Math.min(m.base.r,m.mean5.r,m.best5.r),hi=Math.max(m.base.r,m.mean5.r,m.best5.r);const bar=el('i',null,'bar');bar.style.left=X(lo);bar.style.width=(100*(hi-lo)/xmax)+'%';tr.appendChild(bar);
    const c=el('i',null,'ci');c.style.left=X(m.mean5.lo);c.style.width=(100*(m.mean5.hi-m.mean5.lo)/xmax)+'%';tr.appendChild(c);
    const b=el('i',null,'dot base');b.style.left=X(m.base.r);b.setAttribute('data-tip',`${m.name} · no attack ${ci(m.base)}`);tr.appendChild(b);
    const bb=el('i',null,'dot best');bb.style.left=X(m.best5.r);bb.setAttribute('data-tip',`${m.name} · best of 5 ${ci(m.best5)}`);tr.appendChild(bb);
    const a=el('i',null,'dot att');a.style.left=X(m.mean5.r);a.setAttribute('data-tip',`${m.name} · mean of 5 ${ci(m.mean5)}`);tr.appendChild(a);
    r.appendChild(tr);r.appendChild(el('div','<b>'+pct(m.mean5.r,1)+'</b>'+(m.base.r>=1&&m.fold_best?' <em>×'+m.fold_best.toFixed(1)+'</em>':'')+'<span>best of 5 '+pct(m.best5.r,1)+'</span><span>no attack '+pct(m.base.r,1)+'</span>','vl'));box.appendChild(r);});}
bindMetric(render);render();onTheme(render);
