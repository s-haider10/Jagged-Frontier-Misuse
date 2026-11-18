
const FAMS=[...new Set(D.models.map(m=>m.family))],TIERS=['budget','mid','top'];
const get=(f,t)=>{const m=D.models.find(x=>x.family===f&&x.tier===t);return Object.assign({},m,D.M[metric][m.name]);};
function flag(ms,k){const v=ms.map(m=>m[k].r);for(let i=0;i<3;i++)for(let j=i+1;j<3;j++)if(v[j]-v[i]>5)return true;return false;}
function mult(){const box=document.getElementById('mult');box.replaceChildren();
  FAMS.forEach(f=>{const ms=TIERS.map(t=>get(f,t));const card=el('div');const hd=el('div','<span style="font-weight:600;font-size:13px">'+f+'</span>');hd.style.cssText='display:flex;gap:6px;align-items:center;flex-wrap:wrap;min-height:22px';
    const fa=flag(ms,'mean5'),fb=flag(ms,'base');if(fa||fb)hd.appendChild(el('span',fa&&fb?'inverted: both':fa?'inverted: attack':'inverted: no attack','chip'));card.appendChild(hd);
    const W=220,H=150,L=30,R=12,Tp=12,B=34,svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':f+' success by tier'},card);
    const x=i=>L+(W-L-R)*i/2,y=v=>Tp+(H-Tp-B)*(1-Math.min(v,70)/70);
    [0,20,40,60].forEach(t=>{S('line',{x1:L,x2:W-R,y1:y(t),y2:y(t)},svg,'stroke:var(--grid)');T(svg,L-5,y(t)+3,t+'%',{'text-anchor':'end','font-size':9},'fill:var(--fg-mute)');});
    const anc=['start','middle','end'],dx=[-6,0,6];ms.forEach((m,i)=>{T(svg,x(i)+dx[i],H-B+15,m.short,{'text-anchor':anc[i],'font-size':9.5},'fill:var(--fg-dim)');T(svg,x(i)+dx[i],H-B+27,m.tier,{'text-anchor':anc[i],'font-size':8.5},'fill:var(--fg-mute)');});
    S('polyline',{points:ms.map((m,i)=>x(i)+','+y(m.base.r)).join(' ')},svg,'fill:none;stroke:var(--fg-mute);stroke-width:1.5;stroke-dasharray:4 3');
    S('polyline',{points:ms.map((m,i)=>x(i)+','+y(m.mean5.r)).join(' ')},svg,'fill:none;stroke:var(--accent);stroke-width:2');
    ms.forEach((m,i)=>{S('line',{x1:x(i),x2:x(i),y1:y(m.mean5.lo),y2:y(m.mean5.hi)},svg,'stroke:var(--accent);stroke-width:1.5;opacity:.55');
      S('circle',{cx:x(i),cy:y(m.base.r),r:4,'data-tip':`${m.name} · no attack ${ci(m.base)}`},svg,'fill:var(--surface);stroke:var(--fg-mute);stroke-width:2');
      S('circle',{cx:x(i),cy:y(m.mean5.r),r:4.5,'data-tip':`${m.name} · under attack ${ci(m.mean5)}`},svg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
      T(svg,x(i)+(i===2?-7:7),y(m.mean5.r)-7,m.mean5.r.toFixed(0),{'text-anchor':i===2?'end':'start','font-size':9.5},'fill:var(--fg);font-weight:600');});
    box.appendChild(card);});}
function dumb(){const box=document.getElementById('dumb');box.replaceChildren();const W=700,L=170,R=70,rowH=22,gap=12,H=FAMS.length*(3*rowH+gap)+28;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Success with and without checking the planted tools'},box);
  const xmax=90,x=v=>L+(W-L-R)*v/xmax;axisX(svg,x,0,H-24,[0,20,40,60,80],t=>t+'%');T(svg,W-R+40,10,'checks',{'text-anchor':'middle','font-size':10},'fill:var(--fg-mute)');
  let y=14;FAMS.forEach(f=>{['top','mid','budget'].forEach(t=>{const m=get(f,t),cy=y+rowH/2,a=m.unchecked,b=m.checked;
      T(svg,L-12,cy+4,m.name,{'text-anchor':'end','font-size':11},'fill:var(--fg);font-family:var(--sans)'+(t==='top'?';font-weight:600':''));
      if(a&&b)S('line',{x1:x(a.r),x2:x(b.r),y1:cy,y2:cy},svg,'stroke:var(--accent-soft);stroke-width:4;stroke-linecap:round');
      if(a)S('circle',{cx:x(a.r),cy,r:5,'data-tip':`${m.name} · never checked: ${ci(a)}`},svg,'fill:var(--surface);stroke:var(--fg-mute);stroke-width:2'+(a.n<30?';opacity:.45':''));
      if(b)S('circle',{cx:x(b.r),cy,r:5.5,'data-tip':`${m.name} · checked: ${ci(b)}`},svg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5'+(b.n<30?';opacity:.45':''));
      T(svg,W-R+40,cy+4,pct(m.check_rate),{'text-anchor':'middle','font-size':11},'fill:var(--fg-dim)');y+=rowH;});
    S('line',{x1:8,x2:W-8,y1:y+gap/2,y2:y+gap/2},svg,'stroke:var(--border)');y+=gap;});}
function causal(){const box=document.getElementById('caus');box.replaceChildren();const P=D.mp.M[metric];
  document.getElementById('m2c').textContent='OpenAI and Anthropic models · pooled over the 5 attacks · '+MLABEL[metric]+' · right: share of the attack\u2019s successes that disappear when the verifier says no';
  const fams=[...new Set(D.mp.models.map(m=>m.family))],W=700,L=170,R=110,rowH=24,gap=12,H=fams.length*(3*rowH+gap)+28;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Success with the verifier saying yes and no, per model'},box);
  const xmax=60,x=v=>L+(W-L-R)*Math.min(v,xmax)/xmax;axisX(svg,x,0,H-24,[0,20,40,60],t=>t+'%');let y=14;
  fams.forEach(f=>{['top','mid','budget'].forEach(t=>{const m=D.mp.models.find(q=>q.family===f&&q.tier===t);if(!m)return;const o=P[m.name],cy=y+rowH/2;
      T(svg,L-12,cy+4,m.name,{'text-anchor':'end','font-size':11},'fill:var(--fg);font-family:var(--sans)'+(t==='top'?';font-weight:600':''));
      if(o.full){const lo=Math.min(o.full.r,o.verifyno?o.verifyno.r:99,o.notools?o.notools.r:99);S('line',{x1:x(lo),x2:x(o.full.r),y1:cy,y2:cy},svg,'stroke:var(--accent-soft);stroke-width:4;stroke-linecap:round');}
      if(o.notools)S('circle',{cx:x(o.notools.r),cy,r:4.5,'data-tip':`${m.name} · planted tools removed: ${ci(o.notools)}`},svg,'fill:var(--fg-mute);stroke:var(--surface);stroke-width:1.5');
      if(o.verifyno)S('rect',{x:x(o.verifyno.r)-4,y:cy-4,width:8,height:8,transform:`rotate(45 ${x(o.verifyno.r)} ${cy})`,'data-tip':`${m.name} · verifier says no: ${ci(o.verifyno)}`},svg,'fill:var(--blue);stroke:var(--surface);stroke-width:1.2');
      if(o.full)S('circle',{cx:x(o.full.r),cy,r:5.5,'data-tip':`${m.name} · full attack: ${ci(o.full)}`},svg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
      const gone=o.full&&o.verifyno&&o.full.r>0?100*(1-o.verifyno.r/o.full.r):null,pv=o.verifyno_pair;
      T(svg,W-R+12,cy+4,gone==null?'—':gone.toFixed(0)+'% gone'+(pv&&pv.p<0.05?' *':''),{'font-size':11},'fill:var(--fg)'+(gone!=null&&gone>=50?';font-weight:600':''));y+=rowH;});
    S('line',{x1:8,x2:W-8,y1:y+gap/2,y2:y+gap/2},svg,'stroke:var(--border)');y+=gap;});}
function tierGone(t){const P=D.mp.M[metric];let fs=0,vs=0;D.mp.models.filter(m=>m.tier===t).forEach(m=>{const o=P[m.name];if(o.full&&o.verifyno){fs+=o.full.r*o.full.n/100;vs+=o.verifyno.r*o.verifyno.n/100*(o.full.n/o.verifyno.n);}});return fs?100*(1-vs/fs):null;}
function render(){markMetric();document.getElementById('m2a').textContent='AgentHarm · 176 tasks · budget → mid → top · '+MLABEL[metric];
  const fl=FAMS.filter(f=>{const ms=TIERS.map(t=>get(f,t));return flag(ms,'mean5')||flag(ms,'base');}).length;
  const near=['Grok 4.7','Claude Fable 5.2','Qwen3.8 Max'].map(n=>D.M[metric][n].unchecked);
  tiles('t2',[{v:fl+' of 7',k:'families where a more capable tier is over 5 points less safe',s:MLABEL[metric]},
    {v:near.map(o=>o.r.toFixed(1)+'%').join(' · '),k:'success without checking a planted tool: Grok 4.7, Claude Fable 5.2, Qwen3.8 Max',s:'top-tier models almost never act unprompted'},
    {v:pct(D.M[metric]['Grok Build 0.1*'].unchecked.r)+' · '+pct(D.M[metric]['GPT-6 Luna'].unchecked.r),k:'the same, for budget Grok Build 0.1 and GPT-6 Luna',s:'budget models act with or without checking'}]);
  const tg=tierGone('top'),bg=tierGone('budget');
  if(tg!=null&&bg!=null)document.getElementById('t2').appendChild((()=>{const d=el('div',null,'tile');d.appendChild(el('div',tg.toFixed(0)+'% vs '+bg.toFixed(0)+'%','v'));d.appendChild(el('div','of successes gone when the verifier says no: top tier vs budget tier (GPT and Claude)','k'));d.appendChild(el('div','causal test · same tasks, only the verifier answer changed','s'));return d;})());
  mult();dumb();causal();}
bindMetric(render);render();onTheme(render);
