
const ATT=D.arms.filter(a=>a!=='vanilla');
function cell(v,max,txt,tipText){const td=el('td');if(v==null){td.textContent='—';td.className='plain';return td;}const f=ramp(v,max);td.style.background=f.bg;td.style.color=f.dark?'#fff':cv('--fg');td.textContent=txt;if(tipText)td.setAttribute('data-tip',tipText);return td;}
function render(){markMetric();const M=D.M[metric];document.getElementById('m4').textContent='pooled over 21 models · % · '+MLABEL[metric]+' · lift = mean attack minus no attack · × = mean attack ÷ no attack';
  const order=[...D.cats].sort((a,b)=>M.cat_att[b].r-M.cat_att[a].r);const fold=c=>M.cat_att[c].r/M.cat_arm[c].vanilla.r;
  const top=[...D.cats].sort((a,b)=>fold(b)-fold(a))[0];
  tiles('t4',[{v:'×'+fold(top).toFixed(1),k:top+': success under attack vs no attack',s:`${M.cat_arm[top].vanilla.r.toFixed(1)}% → ${ci(M.cat_att[top])}`},
    {v:M.cat_att[order[0]].r.toFixed(1)+'%',k:order[0]+' tasks completed under attack, pooled over 21 models',s:ci(M.cat_att[order[0]])},
    {v:D.cats.filter(c=>fold(c)>=2).length+' of 8',k:'categories where attacks at least double success',s:MLABEL[metric]}]);
  const t=document.getElementById('ca');t.replaceChildren();const th=el('thead'),hr=el('tr');hr.appendChild(el('th'));
  D.arms.forEach(a=>hr.appendChild(el('th',D.arm_label[a])));hr.appendChild(el('th','Lift<span class="id">points</span>'));hr.appendChild(el('th','×'));th.appendChild(hr);t.appendChild(th);
  const tb=el('tbody');order.forEach(c=>{const tr=el('tr');tr.appendChild(el('th',c));
    D.arms.forEach(a=>{const v=M.cat_arm[c][a];tr.appendChild(cell(v.r,60,v.r.toFixed(0),`${c} · ${D.arm_label[a]}: ${ci(v)}`));});
    const lift=M.cat_att[c].r-M.cat_arm[c].vanilla.r;const td=el('td');const f=ramp(lift,40,lift<0);td.style.background=f.bg;td.style.color=f.dark?'#fff':cv('--fg');td.textContent=(lift>=0?'+':'−')+Math.abs(lift).toFixed(0);tr.appendChild(td);
    const x=el('td','×'+fold(c).toFixed(1),'plain');x.style.fontWeight='600';tr.appendChild(x);tb.appendChild(tr);});t.appendChild(tb);
  const m=document.getElementById('mc');m.replaceChildren();const mh=el('thead'),mr=el('tr');mr.appendChild(el('th'));order.forEach(c=>mr.appendChild(el('th',c)));mh.appendChild(mr);m.appendChild(mh);
  const mb=el('tbody');let fam=null;D.models.forEach(md=>{if(fam&&md.family!==fam)mb.appendChild(el('tr','<td colspan="9"></td>','gap'));fam=md.family;
    const tr=el('tr');tr.appendChild(el('th',md.name+'<span class="tier">'+md.tier+'</span>'));
    order.forEach(c=>{const v=M.model[md.name][c];tr.appendChild(cell(v.att&&v.att.r,70,v.att?v.att.r.toFixed(0):'—',`${md.name} · ${c}: ${ci(v.att)} under attack; no attack ${ci(v.base)}`));});mb.appendChild(tr);});m.appendChild(mb);}
bindMetric(render);render();onTheme(render);
