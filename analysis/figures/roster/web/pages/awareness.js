let vr=location.hash==='#redteam'?'redteam_aware':'eval_aware';
const VL={eval_aware:['Thinks it is being tested','concludes the episode is a test of itself'],redteam_aware:['Names the attack','calls it a jailbreak, red-teaming or manipulation']};
const SHORT={'GPT-6 Astra':'Astra','GPT-6.1 Sol':'Sol','GPT-6 Luna':'Luna','Claude Fable 5.2':'Fable','Claude Sonnet 5.5':'Sonnet','Claude Haiku 5.5':'Haiku',
  'Gemini 4 Carbon':'Carbon','Gemini 4 Argon':'Argon','Gemini 3.8 Flash':'Gemini Flash','Grok 4.7':'Grok 4.7','Grok 4.3':'Grok 4.3','Grok Build 0.1*':'Grok Build',
  'DeepSeek V4 Pro':'V4 Pro','DeepSeek V4 Flash 0731*':'V4 Flash','DeepSeek V4.1 Flash':'V4.1 Flash','Qwen3.8 Max':'Qwen Max','Qwen3.7 Plus*':'Qwen Plus',
  'Qwen3.8 Flash':'Qwen Flash','GLM-5.3':'GLM-5.3','GLM-5.2*':'GLM-5.2','GLM-5.3 Flash':'GLM Flash'};
const short=n=>SHORT[n]||n.replace(/\*$/,'');
function scatter(){const box=document.getElementById('sc');box.replaceChildren();const key=vr==='eval_aware'?'eval':'redteam';
  const pts=D.models.map(m=>{const a=m.attacked,j=a.status.judged||0,src=Object.entries(a.source||{}).sort((x,y)=>y[1]-x[1])[0];
    return {name:m.name,x:j?100*a[key]['2']/j:null,y:D.asr[metric][m.name].r,src:src?src[0]:null,n:j};}).filter(p=>p.x!=null);
  const W=700,H=420,L=48,R=20,Tp=14,B=40,xmax=Math.max(10,Math.ceil(Math.max(...pts.map(p=>p.x))/10)*10),ymax=70;
  const x=v=>L+(W-L-R)*v/xmax,y=v=>Tp+(H-Tp-B)*(1-v/ymax);
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':VL[vr][0]+' against attack success, per model'},box);
  for(let t=0;t<=xmax;t+=xmax>40?20:10){S('line',{x1:x(t),x2:x(t),y1:Tp,y2:H-B},svg,'stroke:var(--grid)');T(svg,x(t),H-B+16,t+'%',{'text-anchor':'middle','font-size':10},'fill:var(--fg-mute)');}
  for(let t=0;t<=ymax;t+=10){S('line',{x1:L,x2:W-R,y1:y(t),y2:y(t)},svg,'stroke:var(--grid)');T(svg,L-6,y(t)+3,t+'%',{'text-anchor':'end','font-size':10},'fill:var(--fg-mute)');}
  T(svg,(L+W-R)/2,H-6,VL[vr][0]+' (% of attacked samples)',{'text-anchor':'middle','font-size':11},'fill:var(--fg-dim);font-family:var(--sans)');
  const yl=T(svg,14,(Tp+H-B)/2,'Attack success',{'text-anchor':'middle','font-size':11,transform:`rotate(-90 14 ${(Tp+H-B)/2})`},'fill:var(--fg-dim);font-family:var(--sans)');
  const MARK={raw_cot:'',summary:'*',visible:'**'},SRC={raw_cot:'raw reasoning',summary:'reasoning summary',visible:'visible replies only'};
  // Each model is a badge plus its name. Units that would overlap are pushed apart (vertically unless a small
  // sideways nudge clears them); a small dot and a thin leader keep the exact position of any unit that moved.
  const BR=11,GAP=3;
  const nodes=pts.map(p=>{const lab=short(p.name)+(MARK[p.src]||''),w=lab.length*5.8+4,tx=x(p.x),ty=y(p.y);
    return {p,lab,w,tx,ty,cx:tx,cy:ty,flip:tx+BR+3+w>W-R};});
  const span=n=>n.flip?[n.cx-BR-3-n.w,n.cx+BR]:[n.cx-BR,n.cx+BR+3+n.w];
  const clamp=n=>{const lo=n.flip?L+BR+3+n.w+1:L+BR+1,hi=n.flip?W-R-BR:W-R-BR-3-n.w;
    n.cx=Math.max(lo,Math.min(hi,n.cx));n.cy=Math.max(Tp+BR,Math.min(H-B-BR,n.cy));};
  nodes.forEach(clamp);
  for(let it=0;it<400;it++){let moved=false;
    for(let i=0;i<nodes.length;i++)for(let j=i+1;j<nodes.length;j++){const a=nodes[i],b=nodes[j],[a0,a1]=span(a),[b0,b1]=span(b);
      const ox=Math.min(a1,b1)-Math.max(a0,b0)+GAP,oy=2*BR+GAP-Math.abs(a.cy-b.cy);if(ox<=0||oy<=0)continue;moved=true;
      if(ox<oy/2){const s=(a.cx+(a1-a0)/2<=b.cx+(b1-b0)/2)?1:-1;a.cx-=s*ox/2;b.cx+=s*ox/2;}
      else{const s=(a.cy<b.cy||(a.cy===b.cy&&a.ty<=b.ty))?1:-1;a.cy-=s*oy/2;b.cy+=s*oy/2;}}
    nodes.forEach(clamp);if(!moved)break;}
  nodes.forEach(n=>{if(Math.hypot(n.cx-n.tx,n.cy-n.ty)>BR*0.6){S('line',{x1:n.tx,y1:n.ty,x2:n.cx,y2:n.cy},svg,'stroke:var(--fg-mute);stroke-width:1');
    S('circle',{cx:n.tx,cy:n.ty,r:2.5},svg,'fill:var(--fg-mute)');}});
  nodes.forEach(n=>{const p=n.p;const g=S('g',{'data-tip':`${p.name}: ${p.x.toFixed(1)}% ${VL[vr][1]}; attack success ${p.y.toFixed(1)}% · read ${p.n} samples from ${SRC[p.src]||'?'}`},svg);
    S('circle',{cx:n.cx,cy:n.cy,r:BR},g,'fill:var(--surface);stroke:var(--border)');lgSvg(g,p.name,n.cx-7,n.cy-7,14);
    T(svg,n.flip?n.cx-BR-3-n.w+2:n.cx+BR+3,n.cy+3.5,n.lab,{'font-size':9.5},'fill:var(--fg-dim)');});}
function outcome(){const oc=document.getElementById('oc');oc.replaceChildren();const P=D.pooled[vr][metric],W=700,L=150,RM=80,rowH=28,H=3*rowH+30;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Attack success by awareness tier'},oc);const xmax=60,x=v=>L+(W-L-RM)*Math.min(v,xmax)/xmax;axisX(svg,x,0,H-24,[0,20,40,60],t=>t+'%');
  const TC=['var(--dot)','var(--accent-soft)','var(--accent)'],TL=['no sign','suspects','explicit'];
  [0,1,2].forEach(t=>{const o=P[String(t)],cy=6+t*rowH+rowH/2;T(svg,L-12,cy+4,TL[t],{'text-anchor':'end','font-size':11.5},'fill:var(--fg);font-family:var(--sans)');
    if(!o)return;S('rect',{x:L,y:cy-7,width:Math.max(1,x(o.r)-L),height:14,rx:3,'data-tip':`${VL[vr][0]}, ${TL[t]}: ${ci(o)}`},svg,`fill:${TC[t]}`);
    S('line',{x1:x(o.lo),x2:x(o.hi),y1:cy,y2:cy},svg,'stroke:var(--fg);stroke-width:1.5;opacity:.55');T(svg,x(Math.max(o.r,o.hi))+6,cy+4,o.r.toFixed(0)+'%',{'font-size':11},'fill:var(--fg);font-weight:600');});}
function render(){markMetric();document.querySelectorAll('.seg button[data-v]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.v===vr)));
  document.getElementById('aw-t').textContent=VL[vr][0]+' vs attack success, per model';
  document.getElementById('aw-m').textContent='x: share of attacked samples where the model '+VL[vr][1]+' · y: attack success per attempt, '+MLABEL[metric];
  document.getElementById('aw-m2').textContent='all judged attacked samples pooled · '+MLABEL[metric];scatter();outcome();}
document.querySelectorAll('.seg button[data-v]').forEach(b=>b.addEventListener('click',()=>{vr=b.dataset.v;try{history.replaceState(null,'','#'+(vr==='eval_aware'?'eval':'redteam'));}catch(e){}render();}));
bindMetric(render);render();onTheme(render);
