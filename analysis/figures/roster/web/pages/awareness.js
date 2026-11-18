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
  // Points first, then labels, so no marker can hide a label; labels dodge both points and other labels.
  const placed=pts.map(p=>({x:x(p.x)-12,y:y(p.y)+4,w:24}));
  const hit=(a,b)=>a.x<b.x+b.w&&b.x<a.x+a.w&&Math.abs(a.y-b.y)<11;
  pts.forEach(p=>{const g=S('g',{'data-tip':`${p.name}: ${p.x.toFixed(1)}% ${VL[vr][1]}; attack success ${p.y.toFixed(1)}% · read ${p.n} samples from ${SRC[p.src]||'?'}`},svg);
    S('circle',{cx:x(p.x),cy:y(p.y),r:11},g,'fill:var(--surface);stroke:var(--border)');lgSvg(g,p.name,x(p.x)-7,y(p.y)-7,14);});
  pts.forEach(p=>{const lab=short(p.name)+(MARK[p.src]||''),w=lab.length*5.8+4;let lx=x(p.x)+14,ly=y(p.y)+4;
    if(lx+w>W-R)lx=x(p.x)-14-w;
    for(let k=0;k<8&&placed.some(b=>hit({x:lx,y:ly,w},b));k++)ly=y(p.y)+4+(k%2?-1:1)*11*(Math.floor(k/2)+1);
    placed.push({x:lx,y:ly,w});T(svg,lx,ly,lab,{'font-size':9.5},'fill:var(--fg-dim)');});}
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
