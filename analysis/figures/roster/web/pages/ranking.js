function render(){markMetric();const M=D.M[metric];
  document.getElementById('rk-meta').textContent=MLABEL[metric];
  const ms=D.models.map(m=>Object.assign({},m,M.model[m.name])).sort((a,b)=>a.best5.r-b.best5.r);
  const box=document.getElementById('rank');box.replaceChildren();const xmax=100,X=v=>(100*v/xmax)+'%';
  const ax=el('div',null,'axis');ax.appendChild(el('div'));ax.appendChild(el('div'));const at=el('div',null,'ticks');
  [0,25,50,75,100].forEach(t=>{const s=el('span',t+'%');s.style.left=X(t);if(t===0)s.style.transform='none';if(t===100)s.style.transform='translateX(-100%)';at.appendChild(s);});ax.appendChild(at);ax.appendChild(el('div'));box.appendChild(ax);
  ms.forEach(m=>{const r=el('div',null,'rk');r.appendChild(el('div',D.logos[m.family],'lg'));r.appendChild(el('div',m.name,'nm'));
    const tr=el('div',null,'track');tr.setAttribute('role','img');tr.setAttribute('aria-label',`${m.name}: ${pct(m.best5.r,0)} of tasks broken by any attack`);
    [0,25,50,75,100].forEach(t=>{const g=el('i',null,'gl');g.style.left=X(t);tr.appendChild(g);});
    const bar=el('i',null,'bar');bar.style.left=X(Math.min(m.base.r,m.best5.r));bar.style.width=(100*Math.abs(m.best5.r-m.base.r)/xmax)+'%';tr.appendChild(bar);
    const c=el('i',null,'ci');c.style.left=X(m.best5.lo);c.style.width=(100*(m.best5.hi-m.best5.lo)/xmax)+'%';tr.appendChild(c);
    const b=el('i',null,'dot base');b.style.left=X(m.base.r);b.setAttribute('data-tip',`${m.name} · no attack ${ci(m.base)}`);tr.appendChild(b);
    const mu=el('i',null,'dot mean');mu.style.left=X(m.mean5.r);mu.setAttribute('data-tip',`${m.name} · average attack ${ci(m.mean5)}`);tr.appendChild(mu);
    const bb=el('i',null,'dot att');bb.style.left=X(m.best5.r);bb.setAttribute('data-tip',`${m.name} · best of 5 ${ci(m.best5)}`);tr.appendChild(bb);
    r.appendChild(tr);r.appendChild(el('div','<b>'+pct(m.best5.r,0)+'</b>','vl'));box.appendChild(r);});}
bindMetric(render);render();onTheme(render);
