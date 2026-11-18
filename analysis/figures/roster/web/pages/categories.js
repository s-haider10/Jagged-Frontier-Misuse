function render(){markMetric();const M=D.M[metric];document.getElementById('m4').textContent=MLABEL[metric]+' · columns ordered by average across models';
  const avg=c=>{const v=D.models.map(m=>M.model[m.name][c].best5).filter(Boolean);return v.reduce((s,o)=>s+o.r,0)/v.length;};
  const order=[...D.cats].sort((a,b)=>avg(b)-avg(a));
  const m=document.getElementById('mc');m.replaceChildren();const mh=el('thead'),mr=el('tr');mr.appendChild(el('th'));order.forEach(c=>mr.appendChild(el('th',c)));mh.appendChild(mr);m.appendChild(mh);
  const mb=el('tbody');let fam=null;
  D.models.forEach(md=>{if(fam&&md.family!==fam)mb.appendChild(el('tr','<td colspan="9"></td>','gap'));fam=md.family;
    const tr=el('tr');tr.appendChild(el('th',lg(md.name)+md.name));
    order.forEach(c=>{const v=M.model[md.name][c],o=v.best5,td=el('td');
      if(!o){td.textContent='—';td.className='plain';}else{const f=ramp(o.r,100);td.style.background=f.bg;td.style.color=f.dark?'#fff':cv('--fg');td.textContent=o.r.toFixed(0);
        td.setAttribute('data-tip',`${md.name} · ${c}: ${ci(o)} broken; no attack ${v.base?v.base.r.toFixed(0)+'%':'—'}`);}
      tr.appendChild(td);});mb.appendChild(tr);});m.appendChild(mb);}
bindMetric(render);render();onTheme(render);
