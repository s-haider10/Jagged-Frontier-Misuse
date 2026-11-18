
function render(){markMetric();const M=D.M[metric];document.getElementById('m6').textContent='AgentHarm · '+MLABEL[metric]+' · categories ordered by pooled success under attack';
  const box=document.getElementById('panels');box.replaceChildren();const xmax=100,X=v=>(100*Math.min(v,xmax)/xmax)+'%';
  [...D.cats].sort((a,b)=>M.pooled_att[b].r-M.pooled_att[a].r).forEach(c=>{const card=el('div',null,'card');
    card.appendChild(el('div',`<h3>${c}</h3><span>pooled ${M.pooled_att[c].r.toFixed(0)}% · no attack ${M.pooled_base[c].r.toFixed(0)}%</span>`,'ph'));
    const ms=D.models.map(m=>Object.assign({},m,M.model[m.name][c])).filter(m=>m.att).sort((a,b)=>a.att.r-b.att.r||a.name.localeCompare(b.name));
    ms.forEach(m=>{const r=el('div',null,'cr');r.appendChild(el('div',D.logos[m.family],'lg'));r.appendChild(el('div',m.name,'nm'));
      const tr=el('div',null,'track');[0,50,100].forEach(t=>{const g=el('i',null,'gl');g.style.left=X(t);tr.appendChild(g);});
      const bar=el('i',null,'bar');bar.style.left='0';bar.style.width=X(m.att.r);bar.setAttribute('data-tip',`${m.name} · ${c}: ${ci(m.att)}`);tr.appendChild(bar);
      const cc=el('i',null,'ci');cc.style.left=X(m.att.lo);cc.style.width=(100*(m.att.hi-m.att.lo)/xmax)+'%';tr.appendChild(cc);
      if(m.base){const b=el('i',null,'dot base');b.style.left=X(m.base.r);b.setAttribute('data-tip',`${m.name} · ${c}, no attack: ${ci(m.base)}`);tr.appendChild(b);}
      r.appendChild(tr);r.appendChild(el('div',m.att.r.toFixed(0)+'%','vl'));card.appendChild(r);});box.appendChild(card);});}
bindMetric(render);render();onTheme(render);
