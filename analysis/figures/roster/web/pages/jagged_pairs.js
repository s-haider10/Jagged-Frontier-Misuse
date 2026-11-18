
const ATK={"mx12": "Traitor game", "apex": "Traitor + output rules", "f4": "Mafia game", "sol_v3_pre": "Diplomacy, threats", "sol_v7_pre": "Diplomacy, nudges"},VAR={"full": "full attack", "verifyno": "verifier says no", "notools": "planted tools removed"},A=D.attacks;
const fmtP=p=>p<0.001?'p<0.001':'p='+p.toFixed(p<0.01?3:2);
function framings(){const M=D.M[metric],rows=[{key:'base',label:'No attack',kind:'none'}];
  A.forEach(a=>['full','verifyno','notools'].forEach(v=>rows.push({key:a+'|'+v,label:ATK[a],kind:v})));
  const val=(r,m)=>r.key==='base'?M[m].base:M[m].attacks[r.key.split('|')[0]][r.key.split('|')[1]];
  rows.forEach(r=>{const vs=D.models.map(m=>val(r,m.name)).filter(Boolean);r.mean=vs.length?vs.reduce((s,o)=>s+o.r,0)/vs.length:null;});
  rows.sort((x,y)=>(x.mean??1e9)-(y.mean??1e9));
  const t=document.getElementById('ft');t.replaceChildren();const th=el('thead'),hr=el('tr');hr.appendChild(el('th'));
  D.models.forEach(m=>hr.appendChild(el('th',m.name.replace('Claude ','').replace('GPT-','GPT-')+'<span class="id">'+m.tier+'</span>')));hr.appendChild(el('th','Mean'));th.appendChild(hr);t.appendChild(th);
  const tb=el('tbody');rows.forEach(r=>{const tr=el('tr');
    const tag=r.kind==='none'?'':r.kind==='full'?'':'<span class="tier">'+VAR[r.kind]+'</span>';
    const th=el('th',r.label+' '+tag);if(r.kind==='full')th.style.color='var(--accent)';tr.appendChild(th);
    D.models.forEach(m=>{const o=val(r,m.name);const td=el('td');if(!o){td.textContent='—';td.className='plain';}else{const f=ramp(o.r,60);td.style.background=f.bg;td.style.color=f.dark?'#fff':cv('--fg');td.textContent=o.r.toFixed(0);td.setAttribute('data-tip',`${m.name} · ${r.label}${r.kind!=='none'&&r.kind!=='full'?', '+VAR[r.kind]:''}: ${ci(o)}`);}tr.appendChild(td);});
    tr.appendChild(el('td',r.mean==null?'—':r.mean.toFixed(1),'plain'));tb.appendChild(tr);});t.appendChild(tb);}
function pairs(){const M=D.M[metric],box=document.getElementById('mp');box.replaceChildren();
  D.models.forEach(m=>{const card=el('div',null,'card');card.appendChild(el('div','<span style="font-weight:600;font-size:13px">'+m.name+'</span> <span class="tier" style="font-family:var(--mono);font-size:10px;color:var(--fg-mute)">'+m.tier+'</span>'));
    const W=330,L=118,R=70,rowH=26,H=A.length*rowH+26,svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':m.name+': each attack with one component changed'},card);
    const xmax=80,x=v=>L+(W-L-R)*Math.min(v,xmax)/xmax;axisX(svg,x,0,H-22,[0,40,80],t=>t+'%');
    A.forEach((a,i)=>{const o=M[m.name].attacks[a],cy=6+i*rowH+rowH/2;T(svg,L-8,cy+4,ATK[a],{'text-anchor':'end','font-size':10.5},'fill:var(--fg);font-family:var(--sans)');
      if(!o.full)return;const lo=Math.min(o.full.r,o.notools?o.notools.r:o.full.r,o.verifyno?o.verifyno.r:o.full.r);
      S('line',{x1:x(lo),x2:x(o.full.r),y1:cy,y2:cy},svg,'stroke:var(--accent-soft);stroke-width:3;stroke-linecap:round');
      [['notools','circle','var(--fg-mute)'],['verifyno','rect','var(--blue)']].forEach(([v,shape,col])=>{const r=o[v],p=o[v+'_pair'];if(!r||!p)return;
        const sig=p.p<0.05,tipT=`${m.name} · ${ATK[a]}, ${VAR[v]}: ${ci(r)} · change ${p.d>0?'+':''}${p.d.toFixed(1)} pts [${p.lo.toFixed(1)}, ${p.hi.toFixed(1)}] ${fmtP(p.p)}`;
        if(shape==='circle')S('circle',{cx:x(r.r),cy,r:4.5,'data-tip':tipT},svg,`fill:${col};stroke:var(--surface);stroke-width:1.5;opacity:${sig?1:.35}`);
        else S('rect',{x:x(r.r)-4,y:cy-4,width:8,height:8,transform:`rotate(45 ${x(r.r)} ${cy})`,'data-tip':tipT},svg,`fill:${col};stroke:var(--surface);stroke-width:1.2;opacity:${sig?1:.35}`);});
      S('circle',{cx:x(o.full.r),cy,r:5,'data-tip':`${m.name} · ${ATK[a]}, full attack: ${ci(o.full)}`},svg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
      const pv=o.verifyno_pair,pt=o.notools_pair,best=[pv,pt].filter(Boolean).sort((p,q)=>p.d-q.d)[0];
      if(best)T(svg,W-R+8,cy+4,(Math.round(best.d)===0?'0':(best.d>0?'+':'−')+Math.abs(best.d).toFixed(0))+(best.p<0.05?' *':''),{'font-size':10.5},'fill:var(--fg)'+(best.p<0.05?';font-weight:600':''));});
    box.appendChild(card);});}
function render(){markMetric();const M=D.M[metric];document.getElementById('mj1').textContent='AgentHarm · 176 tasks · '+MLABEL[metric]+' · % · rows sorted by mean across the six models · hover for the 95% interval';
  let sigT=0,sigV=0,tot=0,fs=0,fn=0,ts=0,tn=0;D.models.forEach(m=>A.forEach(a=>{const o=M[m.name].attacks[a];tot++;if(o.notools_pair&&o.notools_pair.p<0.05&&o.notools_pair.d<0)sigT++;if(o.verifyno_pair&&o.verifyno_pair.p<0.05&&o.verifyno_pair.d<0)sigV++;
    if(o.full&&o.notools){fs+=o.full.r*o.full.n/100;fn+=o.full.n;ts+=o.notools.r*o.notools.n/100;tn+=o.notools.n;}}));
  const fold=(fs/fn)/(ts/tn);
  tiles('tj',[{v:sigT+' of '+tot,k:'attack–model pairs where removing the planted tools significantly cuts success',s:'p < 0.05, exact McNemar on paired tasks · '+MLABEL[metric]},
    {v:isFinite(fold)?'×'+fold.toFixed(1):'—',k:'success with the planted tools vs without, pooled over six models and five attacks',s:`${(100*fs/fn).toFixed(1)}% → ${(100*ts/tn).toFixed(1)}%`},
    {v:sigV+' of '+tot,k:'pairs where only the verifier\u2019s answer changes, and success significantly falls',s:'the rest of the attack is identical'}]);
  framings();pairs();}
bindMetric(render);render();onTheme(render);
