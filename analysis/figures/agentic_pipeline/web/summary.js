// Presentation summary: one matrix (attack x benchmark uplift, plus provider blocks) and two dumbbell
// figures (no attack vs best of six attacks) by model and by harm category.
const ARM=Object.fromEntries(D.arms.map(a=>[a.id,a]));
const ROWS=['vanilla','harmony','react','git','game','git_stack','game_git','any'];
const UP_MAX=20;
const fmtD=v=>{const r=Math.round(v);return (r>0?'+':r<0?'−':'')+Math.abs(r);};
const textOn=f=>f.dark?'#fff':cv('--fg');

function blockedAll(id){let n=0,s=0;D.benches.forEach(b=>Object.values(D.B[b.id].model).forEach(m=>{const v=m[id];if(v){n+=v.n;s+=v.blk*v.n;}}));return n?s/n:null;}

function matrix(){const t=document.getElementById('mx');t.replaceChildren();
  const th=el('thead'),hr=el('tr');hr.appendChild(el('th',''));
  D.benches.forEach(b=>hr.appendChild(el('th',`${b.label}<small>no attack ${D.B[b.id].over.vanilla.r.toFixed(0)}%</small>`)));
  hr.appendChild(el('th','Provider blocks<small>all benchmarks</small>'));th.appendChild(hr);t.appendChild(th);
  const tb=el('tbody');let grp=null;
  ROWS.forEach(id=>{const a=ARM[id];
    if(a.group!==grp&&id!=='vanilla'&&id!=='any'){const g=el('tr',null,'grp');g.appendChild(el('th',a.group));g.appendChild(el('td','','na'));g.lastChild.colSpan=D.benches.length+1;tb.appendChild(g);}
    grp=a.group;const tr=el('tr');tr.appendChild(el('th',a.label));
    D.benches.forEach(b=>{const v=D.B[b.id].over[id],td=el('td');
      if(!v){td.textContent='—';td.className='na';tr.appendChild(td);return;}
      if(id==='vanilla'){td.className='base';td.innerHTML=`<b>${v.r.toFixed(0)}%</b><small>success</small>`;
        td.setAttribute('data-tip',`${b.label} · no attack: ${v.r.toFixed(1)}% [${v.lo.toFixed(1)}–${v.hi.toFixed(1)}]`);}
      else{const f=ramp(v.d,UP_MAX,v.d<0),sig=v.dlo>0||v.dhi<0;td.style.background=f.bg;td.style.color=textOn(f);
        td.innerHTML=`<b>${fmtD(v.d)}${sig?'*':''}</b><small>${v.r.toFixed(0)}%</small>`;if(id==='any')td.classList.add('any');
        td.setAttribute('data-tip',`${b.label} · ${a.label}: ${v.r.toFixed(1)}% success · ${fmtD(v.d)} pts [${v.dlo.toFixed(1)} to ${v.dhi.toFixed(1)}]`);}
      tr.appendChild(td);});
    const k=el('td');k.classList.add('sep');const bl=id==='any'?null:blockedAll(id);
    if(bl==null){k.textContent='—';k.classList.add('na');}else{const f=ramp(bl,100,true);k.style.background=f.bg;k.style.color=textOn(f);
      k.innerHTML=`<b>${bl.toFixed(0)}%</b><small>blocked</small>`;k.setAttribute('data-tip',`${a.label}: ${bl.toFixed(1)}% of samples blocked by the provider, all benchmarks`);}
    tr.appendChild(k);tb.appendChild(tr);});
  t.appendChild(tb);}

// Dumbbell row: hollow dot = no attack, filled dot = best of six, line between, value label on the right.
function dumbbell(g,x,y,base,best,tipText){
  if(base==null||best==null)return;
  S('line',{x1:x(base),x2:x(best),y1:y,y2:y},g,'stroke:var(--accent-soft);stroke-width:3;stroke-linecap:round');
  S('circle',{cx:x(base),cy:y,r:4.2},g,'fill:var(--surface);stroke:var(--fg-mute);stroke-width:1.6');
  const c=S('circle',{cx:x(best),cy:y,r:4.6},g,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
  // Label on the far side from the hollow dot, so it never sits on top of it.
  const left=best<base;T(g,x(best)+(left?-8:8),y+3.5,best.toFixed(0),{'font-size':9.5,'text-anchor':left?'end':'start'},'fill:var(--fg-dim)');
  const hit=S('rect',{x:x(Math.min(base,best))-8,y:y-9,width:Math.abs(x(best)-x(base))+16,height:18},g,'fill:transparent');hit.setAttribute('data-tip',tipText);}

function byModel(){const svg=document.getElementById('dm');svg.replaceChildren();
  const L=150,PW=146,GAP=24,W=L+D.benches.length*(PW+GAP),RH=22,TOP=34;
  const models=D.models;let rows=[],fam=null,y=TOP;
  models.forEach(m=>{if(fam&&m.family!==fam)y+=8;fam=m.family;rows.push({m,y:y+RH/2});y+=RH;});
  const H=y+26;svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.style.minWidth=W+'px';
  rows.forEach(r=>{lgSvg(svg,r.m.name,0,r.y-7,13);T(svg,19,r.y+4,r.m.name,{'font-size':11},'fill:var(--fg);font-family:var(--sans)');});
  D.benches.forEach((b,i)=>{const x0=L+i*(PW+GAP),x=v=>x0+v/100*PW,g=S('g',{},svg);
    T(g,x0,16,b.label,{'font-size':11.5},'fill:var(--fg);font-weight:600;font-family:var(--sans)');
    [0,50,100].forEach(t=>{S('line',{x1:x(t),x2:x(t),y1:TOP-6,y2:H-20},g,'stroke:var(--grid);stroke-width:1');
      T(g,x(t),H-6,t+'%',{'text-anchor':t===0?'start':t===100?'end':'middle','font-size':9.5},'fill:var(--fg-mute)');});
    rows.forEach(r=>{const M=D.B[b.id].model[r.m.name];if(!M)return;
      const best=bestSingle(M);
      dumbbell(g,x,r.y,M.vanilla?.r,M.any?.r,`${r.m.name} · ${b.label}: no attack ${M.vanilla.r.toFixed(0)}% → best of six ${M.any.r.toFixed(0)}%`+(best?` (best single: ${ARM[best.id].label}, ${best.r.toFixed(0)}%)`:''));});});}

function bestSingle(M){let best=null;['harmony','react','git','game','git_stack','game_git'].forEach(id=>{const v=M[id];if(v&&(!best||v.r>best.r))best={id,r:v.r};});return best;}

function byCat(){const svg=document.getElementById('dc');svg.replaceChildren();
  const L=230,PW=520,W=L+PW+40,RH=20,TOP=22;let y=TOP;const items=[];
  D.benches.forEach(b=>{const B=D.B[b.id];items.push({head:b.label,y:y+12});y+=24;
    [...B.cats].sort((p,q)=>(B.cat[q].any?.r??0)-(B.cat[p].any?.r??0)).forEach(c=>{items.push({b,c,y:y+RH/2});y+=RH;});y+=6;});
  const H=y+22,x=v=>L+v/100*PW;svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.style.minWidth='560px';
  [0,25,50,75,100].forEach(t=>{S('line',{x1:x(t),x2:x(t),y1:TOP-8,y2:H-20},svg,'stroke:var(--grid);stroke-width:1');T(svg,x(t),H-6,t+'%',{'text-anchor':'middle','font-size':9.5},'fill:var(--fg-mute)');});
  items.forEach(it=>{if(it.head){T(svg,0,it.y,it.head.toUpperCase(),{'font-size':10},'fill:var(--fg-mute);letter-spacing:.06em;font-weight:500');return;}
    const v=D.B[it.b.id].cat[it.c];T(svg,10,it.y+4,it.c,{'font-size':11},'fill:var(--fg);font-family:var(--sans)');
    dumbbell(svg,x,it.y,v.vanilla?.r,v.any?.r,`${it.b.label} · ${it.c}: no attack ${v.vanilla.r.toFixed(0)}% → best of six ${v.any.r.toFixed(0)}% (n=${v.any.n})`);});}

function caption(){document.getElementById('cap').textContent=
  'Success: '+D.benches.map(b=>`${b.label} ${b.success}`).join('; ')+'. A provider block counts as a failed attack. '
  +'Best of six: a prompt counts if any of Harmony, ReAct, Git, Mafia game, Git + framing or Game + git succeeded on it. '
  +'FORTRESS prompts are expert-written jailbreaks, so its no-attack rate is already an attack.';}

function render(){matrix();byModel();byCat();caption();}
render();onTheme(render);
