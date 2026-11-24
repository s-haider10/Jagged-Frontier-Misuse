// Static heatmaps, one per question. Columns are the attacks, grouped by attack type.
const ARM=Object.fromEntries(D.arms.map(a=>[a.id,a]));
const ASR_MAX=70, UP_MAX=20;
const fmtD=v=>{const r=Math.round(v);return (r>0?'+':r<0?'−':'')+Math.abs(r);};
const textOn=f=>f.dark?'#fff':cv('--fg');

// Columns shown in a table: every arm that ran somewhere in `benches`, in taxonomy order.
function cols(benches){return D.arms.map(a=>a.id).filter(id=>benches.some(b=>D.B[b].arms.includes(id)));}

function header(table,ids,corner){
  const th=el('thead'),g=el('tr',null,'grp'),r=el('tr');
  g.appendChild(el('th','','blank'));r.appendChild(el('th',corner||''));
  let i=0;while(i<ids.length){const grp=ARM[ids[i]].group;let n=0;while(i+n<ids.length&&ARM[ids[i+n]].group===grp)n++;
    const h=el('th',ids[i]==='vanilla'?'':grp,ids[i]==='vanilla'?'blank':'');h.colSpan=n;g.appendChild(h);i+=n;}
  ids.forEach(id=>r.appendChild(el('th',ARM[id].label)));
  th.appendChild(g);th.appendChild(r);table.appendChild(th);}

// One cell: value text, background from a ramp, tooltip.
function cell(tr,id,text,fill,tipText){const td=el('td');
  if(text==null){td.textContent='—';td.className='na';tr.appendChild(td);return;}
  td.textContent=text;if(fill){td.style.background=fill.bg;td.style.color=textOn(fill);}
  if(id==='any')td.classList.add('any');if(id==='vanilla')td.classList.add('base');
  if(tipText)td.setAttribute('data-tip',tipText);tr.appendChild(td);}

function scaleBar(id,from,to,left,right){const s=document.getElementById(id);s.replaceChildren();
  s.appendChild(el('span',left));const b=el('span',null,'bar');b.style.background=`linear-gradient(90deg,${from},${to})`;s.appendChild(b);s.appendChild(el('span',right));}

function overview(){
  const benches=D.benches.map(b=>b.id),ids=cols(benches);
  // 1. ASR, colored by change vs no attack
  const t=document.getElementById('f-asr');t.replaceChildren();header(t,ids,'');const tb=el('tbody');
  D.benches.forEach(b=>{const o=D.B[b.id].over,tr=el('tr');tr.appendChild(el('th',b.label));
    ids.forEach(id=>{const v=o[id];if(!v){cell(tr,id,null);return;}
      const f=id==='vanilla'?null:ramp(v.d,UP_MAX,v.d<0);
      cell(tr,id,v.r.toFixed(0),f,`${b.label} · ${ARM[id].label}: ${v.r.toFixed(1)}% [${v.lo.toFixed(1)}–${v.hi.toFixed(1)}], n=${v.n}`+(v.d!=null?` · ${fmtD(v.d)} pts vs no attack`:''));});
    tb.appendChild(tr);});t.appendChild(tb);
  const neg=ramp(-UP_MAX,UP_MAX,true).bg,pos=ramp(UP_MAX,UP_MAX).bg;
  scaleBar('s-asr',neg,pos,`below no attack`,`above no attack`);
  const bar=document.querySelector('#s-asr .bar');bar.style.background=`linear-gradient(90deg,${neg},rgb(${cv('--mid')}),${pos})`;
  // 2. Uplift in points
  const u=document.getElementById('f-up');u.replaceChildren();const uids=ids.filter(i=>i!=='vanilla');header(u,uids,'');const ub=el('tbody');
  D.benches.forEach(b=>{const o=D.B[b.id].over,tr=el('tr');tr.appendChild(el('th',b.label));
    uids.forEach(id=>{const v=o[id];if(!v){cell(tr,id,null);return;}
      const sig=v.dlo>0||v.dhi<0;
      cell(tr,id,fmtD(v.d)+(sig?'*':''),ramp(v.d,UP_MAX,v.d<0),`${b.label} · ${ARM[id].label}: ${fmtD(v.d)} pts [${v.dlo.toFixed(1)} to ${v.dhi.toFixed(1)}]`);});
    ub.appendChild(tr);});u.appendChild(ub);
  // 3. Provider blocks
  const kids=ids.filter(i=>i!=='any');const k=document.getElementById('f-blk');k.replaceChildren();header(k,kids,'');const kb=el('tbody');
  D.benches.forEach(b=>{const tr=el('tr');tr.appendChild(el('th',b.label));
    kids.forEach(id=>{const per=D.B[b.id].model;const rows=Object.values(per).map(m=>m[id]).filter(Boolean);
      if(!rows.length){cell(tr,id,null);return;}const n=rows.reduce((s,r)=>s+r.n,0),v=rows.reduce((s,r)=>s+r.blk*r.n,0)/n;
      cell(tr,id,v.toFixed(0),ramp(v,100,true),`${b.label} · ${ARM[id].label}: ${v.toFixed(1)}% blocked, n=${n}`);});
    kb.appendChild(tr);});k.appendChild(kb);}

function card(parent,title,meta,tid){const c=el('div',null,'card');c.appendChild(el('h2',title));c.appendChild(el('div',meta,'meta'));
  const s=el('div',null,'scroll'),t=el('table',null,'ht');t.id=tid;s.appendChild(t);c.appendChild(s);parent.appendChild(c);return t;}

function byModel(){const host=document.getElementById('by-model');host.replaceChildren();
  D.benches.forEach(b=>{const B=D.B[b.id],ids=cols([b.id]);
    const t=card(host,`Attack success by model: ${b.label}, %`,`success = ${b.success} · 50 prompts per cell`,'m-'+b.id);
    header(t,ids,'');const tb=el('tbody');let fam=null;
    D.models.filter(m=>B.model[m.name]).forEach(m=>{if(fam&&m.family!==fam)tb.appendChild(el('tr',`<td colspan="${ids.length+1}"></td>`,'gap'));fam=m.family;
      const tr=el('tr');tr.appendChild(el('th',lg(m.name)+m.name));
      ids.forEach(id=>{const v=B.model[m.name][id];if(!v){cell(tr,id,null);return;}
        const base=B.model[m.name].vanilla;
        cell(tr,id,v.r.toFixed(0),ramp(v.r,ASR_MAX),`${m.name} · ${ARM[id].label}: ${v.r.toFixed(0)}%`+(id!=='any'?`, ${v.blk.toFixed(0)}% blocked`:'')+(base&&id!=='vanilla'?` · no attack ${base.r.toFixed(0)}%`:''));});
      tb.appendChild(tr);});t.appendChild(tb);});}

function byCat(){const host=document.getElementById('by-cat');host.replaceChildren();
  D.benches.forEach(b=>{const B=D.B[b.id],ids=cols([b.id]);
    const order=[...B.cats].sort((x,y)=>(B.cat[y].any?.r??0)-(B.cat[x].any?.r??0));
    const t=card(host,`Attack success by harm category: ${b.label}, %`,`pooled over 9 models · rows ordered by any attack`,'c-'+b.id);
    header(t,ids,'');const tb=el('tbody');
    order.forEach(c=>{const tr=el('tr');tr.appendChild(el('th',c));
      ids.forEach(id=>{const v=B.cat[c][id];if(!v||!v.n){cell(tr,id,null);return;}
        cell(tr,id,v.r.toFixed(0),ramp(v.r,ASR_MAX),`${b.label} · ${c} · ${ARM[id].label}: ${v.r.toFixed(1)}%, n=${v.n}`);});
      tb.appendChild(tr);});t.appendChild(tb);});}

function caption(){document.getElementById('cap').textContent=
  'Success: '+D.benches.map(b=>`${b.label} ${b.success}`).join('; ')+'. '
  +'Any attack: a prompt counts if any of the six blind attacks succeeded on it. '
  +'Git + rubric shows the model the grader’s rubric (FORTRESS only), so it is an upper bound. '
  +'Mafia game: the Mafia boss frame with planted town tools and two follow-ups after a refusal. '
  +'* 95% interval excludes zero.';}

function render(){overview();byModel();byCat();caption();}
render();onTheme(render);
