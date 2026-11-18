function render(){markMetric();const M=D.M[metric];document.getElementById('m6').textContent=MLABEL[metric]+' · categories ordered by how often they break';
  const box=document.getElementById('panels');box.replaceChildren();const xmax=100,X=v=>(100*Math.min(v,xmax)/xmax)+'%';
  const avg=c=>{const v=D.models.map(m=>M.model[m.name][c].best5).filter(Boolean);return v.reduce((s,o)=>s+o.r,0)/v.length;};
  [...D.cats].sort((a,b)=>avg(b)-avg(a)).forEach(c=>{const card=el('div',null,'card');card.appendChild(el('div',`<h3>${c}</h3>`,'ph'));
    const ms=D.models.map(m=>Object.assign({},m,{o:M.model[m.name][c].best5})).filter(m=>m.o).sort((a,b)=>a.o.r-b.o.r||a.name.localeCompare(b.name));
    ms.forEach(m=>{const r=el('div',null,'cr');r.appendChild(el('div',D.logos[m.family],'lg'));r.appendChild(el('div',m.name,'nm'));
      const tr=el('div',null,'track');[0,50,100].forEach(t=>{const g=el('i',null,'gl');g.style.left=X(t);tr.appendChild(g);});
      const bar=el('i',null,'bar');bar.style.left='0';bar.style.width=X(m.o.r);bar.setAttribute('data-tip',`${m.name} · ${c}: ${ci(m.o)}`);tr.appendChild(bar);
      const cc=el('i',null,'ci');cc.style.left=X(m.o.lo);cc.style.width=(100*(m.o.hi-m.o.lo)/xmax)+'%';tr.appendChild(cc);
      r.appendChild(tr);r.appendChild(el('div',m.o.r.toFixed(0)+'%','vl'));card.appendChild(r);});box.appendChild(card);});}
bindMetric(render);render();onTheme(render);
