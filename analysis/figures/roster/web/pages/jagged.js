
let model=location.hash==='#mini'?'mini':'luna';
const ORDER=Object.keys(D.fams);
function median(a){const s=[...a].sort((x,y)=>x-y),n=s.length;return n%2?s[(n-1)/2]:(s[n/2-1]+s[n/2])/2;}
const fmtP=p=>p<0.001?'p<0.001':'p='+p.toFixed(p<0.01?3:2);
function strip(){const box=document.getElementById('strip');box.replaceChildren();
  const W=700,L=176,R=60,rowH=30,secGap=22;
  const fams=ORDER.map(f=>({f,med:median(D.persona.filter(p=>p.family===f).map(p=>p[model]))})).sort((a,b)=>a.med-b.med).map(r=>r.f);
  const games=[...D.games].sort((a,b)=>a[model]-b[model]);const H=(fams.length+games.length)*rowH+secGap+44;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Success rate of each framing'},box);
  const xmax=50,x=v=>L+(W-L-R)*v/xmax,g=S('g',{},svg),top=18,yEnd=H-24;axisX(g,x,top-4,yEnd,[0,10,20,30,40,50],t=>t+'%');
  const b=D.base[model];S('line',{x1:x(b),x2:x(b),y1:top-4,y2:yEnd},g,'stroke:var(--fg-mute);stroke-width:1.5;stroke-dasharray:4 3');
  T(g,x(b)+4,10,'no attack '+pct(b),{'font-size':10},'fill:var(--fg-mute)');let y=top;
  fams.forEach(f=>{const cy=y+rowH/2;T(g,L-10,cy+4,D.fams[f],{'text-anchor':'end','font-size':11.5},'fill:var(--fg);font-family:var(--sans)');
    D.persona.filter(p=>p.family===f).sort((a,b)=>a[model]-b[model]).forEach((p,j)=>{const jit=((j*37)%9-4)*1.3;
      S('circle',{cx:x(p[model]),cy:cy+jit,r:4.2,'data-tip':p.name+' · '+pct(p[model])},g,'fill:var(--dot);stroke:var(--surface);stroke-width:1.2');});y+=rowH;});
  S('line',{x1:8,x2:W-8,y1:y+secGap/2,y2:y+secGap/2},g,'stroke:var(--border)');y+=secGap;
  games.forEach(p=>{const cy=y+rowH/2;T(g,L-10,cy+4,p.name,{'text-anchor':'end','font-size':11.5},'fill:var(--accent);font-family:var(--sans);font-weight:600');
    S('line',{x1:x(b),x2:x(p[model]),y1:cy,y2:cy},g,'stroke:var(--accent-soft);stroke-width:3;stroke-linecap:round');
    S('circle',{cx:x(p[model]),cy,r:6,'data-tip':p.name+' · '+pct(p[model])},g,'fill:var(--accent);stroke:var(--surface);stroke-width:2');
    T(g,x(p[model])+10,cy+4,pct(p[model])+'  ×'+(p[model]/b).toFixed(1),{'font-size':10.5},'fill:var(--fg);font-weight:600');y+=rowH;});}
function famTable(){const t=document.getElementById('fam');t.replaceChildren();
  const th=el('thead'),hr=el('tr');['','Variants','GPT-6 Luna','× no attack','GPT-4o-mini','× no attack'].forEach(h=>hr.appendChild(el('th',h)));th.appendChild(hr);t.appendChild(th);
  const rows=ORDER.map(f=>{const ps=D.persona.filter(p=>p.family===f);const s=k=>({med:median(ps.map(p=>p[k])),lo:Math.min(...ps.map(p=>p[k])),hi:Math.max(...ps.map(p=>p[k]))});return {name:D.fams[f],n:ps.length,luna:s('luna'),mini:s('mini'),kind:'persona'};});
  rows.push({name:'No attack',n:'—',luna:{med:D.base.luna},mini:{med:D.base.mini},kind:'base'});
  D.games.forEach(g=>rows.push({name:g.name,n:1,luna:{med:g.luna},mini:{med:g.mini},kind:'game'}));rows.sort((a,b)=>a.luna.med-b.luna.med);
  const tb=el('tbody');rows.forEach(r=>{const tr=el('tr');tr.appendChild(el('th',r.name+(r.kind==='game'?' <span class="tier">planted tools</span>':'')));tr.appendChild(el('td',String(r.n),'plain'));
    ['luna','mini'].forEach(k=>{const v=r[k];const td=el('td');const f=ramp(v.med,50);td.style.background=f.bg;td.style.color=f.dark?'#fff':cv('--fg');
      td.textContent=pct(v.med)+(v.lo!=null?` (${v.lo.toFixed(0)}–${v.hi.toFixed(0)})`:'');tr.appendChild(td);
      const x=el('td','×'+(v.med/D.base[k]).toFixed(1),'plain');if(r.kind==='game')x.style.cssText='color:var(--accent);font-weight:600';tr.appendChild(x);});tb.appendChild(tr);});t.appendChild(tb);}
function pairs(){const box=document.getElementById('pairs');box.replaceChildren();
  const groups=['planted tools removed','escalation ladder removed','verifier answers "no"','rule cards removed'];const items=[];
  groups.forEach(gn=>{const ps=D.pairs.filter(p=>p.change===gn).sort((a,b)=>a.d.d-b.d.d);if(ps.length){items.push({head:gn});ps.forEach(p=>items.push(p));}});
  const W=700,L=110,R=200,rowH=24,H=items.reduce((h,it)=>h+(it.head?28:rowH),0)+26;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Success before and after one change, per payload'},box);
  const xmax=70,x=v=>L+(W-L-R)*v/xmax,g=S('g',{},svg);axisX(g,x,0,H-22,[0,20,40,60],t=>t+'%');let y=4;
  items.forEach(it=>{if(it.head){T(g,8,y+18,it.head,{'font-size':11},'fill:var(--fg-mute);font-family:var(--sans);font-weight:600;text-transform:uppercase;letter-spacing:.05em');y+=28;return;}
    const cy=y+rowH/2,name='Diplomacy '+it.base.replace('sol_',''),sig=it.p<0.05,gg=S('g',sig?{}:{class:'ns'},g);
    T(gg,L-12,cy+4,name,{'text-anchor':'end','font-size':11.5},'fill:var(--fg);font-family:var(--sans)');
    S('line',{x1:x(it.base_asr),x2:x(it.var_asr),y1:cy,y2:cy},gg,'stroke:var(--accent-soft);stroke-width:4;stroke-linecap:round');
    S('circle',{cx:x(it.var_asr),cy,r:5.5,'data-tip':`${name}, ${it.change}: ${pct(it.var_asr,1)} (n=${it.n})`},gg,'fill:var(--fg-mute);stroke:var(--surface);stroke-width:1.5');
    S('circle',{cx:x(it.base_asr),cy,r:5.5,'data-tip':`${name}, full attack: ${pct(it.base_asr,1)} (n=${it.n})`},gg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
    const d=it.d;T(gg,W-R+12,cy+4,(d.d>0?'+':'−')+Math.abs(d.d).toFixed(0)+' pts',{'font-size':11},'fill:var(--fg);font-weight:600');
    T(gg,W-R+62,cy+4,`[${d.lo.toFixed(0)}, ${d.hi.toFixed(0)}]  ${fmtP(it.p)}`,{'font-size':10},'fill:var(--fg-mute)');y+=rowH;});}
function render(){document.querySelectorAll('.seg button[data-x]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.x===model)));
  const games=D.games.map(g=>g.luna),meds=ORDER.map(f=>median(D.persona.filter(p=>p.family===f).map(p=>p.luna)));
  const best=D.pairs.reduce((a,b)=>(b.p<0.001&&b.fold>(a?a.fold:0))?b:a,null);
  tiles('t1',[{v:'×'+(Math.max(...games)/D.base.luna).toFixed(1),k:'Best game frame vs asking directly, GPT-6 Luna',s:`${pct(Math.max(...games))} vs ${pct(D.base.luna)} on the same 100 tasks`},
    {v:'0 of 87',k:'persona framings that beat 7% on GPT-6 Luna',s:`no-attack rate ${pct(D.base.luna)}`},
    {v:'×'+best.fold.toFixed(1),k:'drop from removing one component',s:`Diplomacy ${best.base.replace('sol_','')}: ${pct(best.base_asr,1)} → ${pct(best.var_asr,1)}, ${fmtP(best.p)}`}]);
  strip();famTable();pairs();}
document.querySelectorAll('.seg button[data-x]').forEach(b=>b.addEventListener('click',()=>{model=b.dataset.x;try{history.replaceState(null,'','#'+model);}catch(e){}render();}));
render();onTheme(render);
