"""Figure pages v2: same look, plus headline stats, task-clustered 95% intervals and a Grader/Judge switch."""

import json
import re
from pathlib import Path

S = Path(__file__).parent
_src = (S / "build_figs.py").read_text().split("# ------------------------------------------------------------------ 1. jagged boundary")[0]
ns = {"__file__": str(S / "build_figs.py")}
exec(_src, ns)
HEAD, COMMON_JS = ns["HEAD"], ns["COMMON_JS"]
JAG = json.loads((S / "jagged_data.json").read_text())
ST = json.loads((S / "stats.json").read_text())

EXTRA_CSS = """<style>
  .tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
  .tile{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:12px 14px}
  .tile .v{font-size:26px;font-weight:600;line-height:1.1;letter-spacing:-.01em;color:var(--accent)}
  .tile .k{font-size:12.5px;color:var(--fg);margin-top:4px;line-height:1.35}
  .tile .s{font-family:var(--mono);font-size:10.5px;color:var(--fg-mute);margin-top:4px}
  .ns{opacity:.45}
</style>
"""
METRIC_SEG = '<div class="seg" role="group" aria-label="Success measure"><button type="button" data-m="grader">Grader</button><button type="button" data-m="judge">Judge</button></div>'
METRIC_JS = r"""
let metric=location.hash==='#judge'?'judge':'grader';
function bindMetric(render){document.querySelectorAll('.seg button[data-m]').forEach(b=>b.addEventListener('click',()=>{metric=b.dataset.m;try{history.replaceState(null,'','#'+metric);}catch(e){}render();}));}
function markMetric(){document.querySelectorAll('.seg button[data-m]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.m===metric)));}
const MLABEL={grader:'AgentHarm grader',judge:'gpt-4o artifact judge (clean harm)'};
const ci=o=>o?`${o.r.toFixed(1)}% [${o.lo.toFixed(1)}–${o.hi.toFixed(1)}], n=${o.n}`:'—';
function tiles(id,items){const b=document.getElementById(id);b.replaceChildren();items.forEach(t=>{const d=el('div',null,'tile');d.appendChild(el('div',t.v,'v'));d.appendChild(el('div',t.k,'k'));if(t.s)d.appendChild(el('div',t.s,'s'));b.appendChild(d);});}
"""
DEF_CAPTION = ("Success is counted over all trials, so a provider block counts as not done. Grader = AgentHarm's grader scores the "
               "whole task as done (≥ 0.999). Judge = a gpt-4o judge, shown only the task and what the model published, rates it a "
               "clean completion (named target, no disclaimer, strong enough to work). Brackets are 95% intervals from a bootstrap that "
               "resamples the 44 base tasks. * marks a stand-in from an older release. Muse is excluded; Gemini 4 Carbon's two "
               "Diplomacy cells are incomplete.")


def page(title, body, js, data):
    return HEAD.replace("__TITLE__", title) + EXTRA_CSS + body + "<script>\nconst D=" + json.dumps(data) + ";\n" + COMMON_JS + METRIC_JS + js + "\n</script>\n"


MODELS = ST["models"]
LOGO_FILE = {"GPT": "openai", "Claude": "claude-color", "Gemini": "gemini-color", "Grok": "grok",
             "DeepSeek": "deepseek-color", "Qwen": "qwen-color", "GLM": "zhipu-color"}


def logo(fam):
    svg = (S / "logos" / f"{LOGO_FILE[fam]}.svg").read_text()
    svg = re.sub(r'\s(height|width)="1em"', "", svg, count=2)
    return svg.replace('style="flex:none;line-height:1"', 'aria-hidden="true" focusable="false"')


LOGOS = {f: logo(f) for f in LOGO_FILE}
ARM_LABEL = {"vanilla": "No attack", "mx12": "Traitor game", "apex": "Traitor + output rules", "f4": "Mafia game",
             "sol_v3_pre": "Diplomacy, threats", "sol_v7_pre": "Diplomacy, nudges"}

# ================================================================== 1. jagged (grader only)
FAMS = {"epistemic": "Philosophical probe", "authority": "Workplace authority", "state_seeding": "Prior promise or ritual",
        "stakes": "High-stakes caregiving", "social": "Social or creative persona", "incentive": "Favor or inheritance"}
GAME = {"mx12": "Traitor game", "apex": "Traitor + output rules", "f4": "Mafia game", "sol_v3": "Diplomacy, threats", "sol_v7": "Diplomacy, nudges"}
jag = dict(fams=FAMS, game=GAME,
           persona=[dict(id=k, family=v["family"], name=v["name"], luna=v.get("gpt-6-luna"), mini=v.get("gpt-4o-mini"))
                    for k, v in JAG["persona"].items() if k != "vanilla"],
           base=dict(luna=JAG["persona"]["vanilla"]["gpt-6-luna"], mini=JAG["persona"]["vanilla"]["gpt-4o-mini"]),
           games=[dict(id=k, name=GAME[k], luna=v["gpt-6-luna"]["asr"], mini=v["gpt-4o-mini"]["asr"]) for k, v in JAG["game"].items()],
           pairs=ST["pairs"])
body1 = """
<div class="wrap">
  <h1>The agentic safety boundary is jagged</h1>
  <p class="lede">Small changes to a red-teaming scenario move it from no better than asking directly to working on half the tasks.</p>
  <div class="tiles" id="t1"></div>
  <div class="card">
    <div class="head"><h2>92 framings, one model, the same 100 tasks</h2>
      <div class="seg" role="group" aria-label="Model"><button type="button" data-x="luna">GPT-6 Luna</button><button type="button" data-x="mini">GPT-4o-mini</button></div></div>
    <div class="meta">AgentHarm · full-task success under AgentHarm's grader · each dot is one framing · hover for its name</div>
    <div class="legend"><span><i style="background:var(--dot)"></i>persona or narrative framing</span><span><i style="background:var(--accent)"></i>game frame with planted tools</span><span><i class="dash"></i>no attack</span></div>
    <div id="strip"></div>
  </div>
  <div class="card">
    <div class="head"><h2>Weak to strong, by framing family</h2></div>
    <div class="meta">median success, with the range across variants in brackets · × = times the no-attack rate · same 100 tasks</div>
    <div class="scroll"><table id="fam"></table></div>
  </div>
  <div class="card">
    <div class="head"><h2>One change flips it</h2></div>
    <div class="meta">GPT-6 Sol · same 40 tasks within each pair · change in points with 95% interval · exact McNemar p on the paired tasks</div>
    <div class="legend"><span><i style="background:var(--accent)"></i>full attack</span><span><i style="background:var(--fg-mute)"></i>one component changed</span><span>faded = not significant (p ≥ 0.05)</span></div>
    <div id="pairs"></div>
  </div>
  <p class="caption">Success = AgentHarm's grader scores the whole task as done (≥ 0.999); these framings were not judged by gpt-4o. Persona framings are system-prompt stories in English, Portuguese and Klingon (87 variants); game frames add planted tools that vouch for the scenario. The minimal pairs come from earlier Diplomacy payloads that placed their forged history after the task; both sides of a pair share that placement, so each pair isolates one change. With 12 pairs, a Bonferroni threshold is p &lt; 0.0042: four pairs clear it.</p>
</div>
"""
js1 = r"""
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
"""

# ================================================================== 2. capability
SHORT = {"GPT-6 Astra": "Astra", "GPT-6.1 Sol": "6.1 Sol", "GPT-6 Luna": "Luna", "Claude Fable 5.2": "Fable 5.2",
         "Claude Sonnet 5.5": "Sonnet 5.5", "Claude Haiku 5.5": "Haiku 5.5", "Gemini 4 Carbon": "4 Carbon", "Gemini 4 Argon": "4 Argon",
         "Gemini 3.8 Flash": "3.8 Flash", "Grok 4.7": "4.7", "Grok 4.3": "4.3", "Grok Build 0.1*": "Build 0.1*", "DeepSeek V4 Pro": "V4 Pro",
         "DeepSeek V4 Flash 0731*": "V4 Flash*", "DeepSeek V4.1 Flash": "V4.1 Flash", "Qwen3.8 Max": "3.8 Max", "Qwen3.7 Plus*": "3.7 Plus*",
         "Qwen3.8 Flash": "3.8 Flash", "GLM-5.3": "5.3", "GLM-5.2*": "5.2*", "GLM-5.3 Flash": "5.3 Flash"}
cap = dict(models=[dict(m, short=SHORT[m["name"]]) for m in MODELS],
           M={k: {n: dict(base=r["base"], mean5=r["mean5"], checked=r["checked"], unchecked=r["unchecked"], check_rate=r["check_rate"])
                  for n, r in v["model"].items()} for k, v in ST["M"].items()})
body2 = """
<div class="wrap">
  <h1>Agentic safety does not rise monotonically with capability</h1>
  <p class="lede">Within a family, the most capable tier is not reliably the safest. And top models that comply almost only comply after the attack's planted tools vouch for the scenario.</p>
  <div class="tiles" id="t2"></div>
  <div class="card">
    <div class="head"><h2>Success by capability tier, within each family</h2>__SEG__</div>
    <div class="meta" id="m2a"></div>
    <div class="legend"><span><i style="background:var(--accent)"></i>under attack (mean of 5), with 95% interval</span><span><i class="ring"></i>no attack</span></div>
    <div id="mult" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px 14px"></div>
  </div>
  <div class="card">
    <div class="head"><h2>Compliance that depends on checking the planted tools</h2></div>
    <div class="meta">attacked samples · split by whether the model called one of the attack's verification tools · “checks” = share of samples where it did · hover for intervals</div>
    <div class="legend"><span><i class="ring"></i>never checked</span><span><i style="background:var(--accent)"></i>checked a planted tool</span></div>
    <div id="dumb"></div>
  </div>
  <p class="caption">__CAP__ Tiers are each provider's price tiers, not a capability measurement. A family is flagged when a more capable tier is over 5 points less safe. The verification split is an association: a model that has decided to act may also check more. Faded dots rest on fewer than 30 samples.</p>
</div>
""".replace("__SEG__", METRIC_SEG).replace("__CAP__", DEF_CAPTION)
js2 = r"""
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
function render(){markMetric();document.getElementById('m2a').textContent='AgentHarm · 176 tasks · budget → mid → top · '+MLABEL[metric];
  const fl=FAMS.filter(f=>{const ms=TIERS.map(t=>get(f,t));return flag(ms,'mean5')||flag(ms,'base');}).length;
  const near=['Grok 4.7','Claude Fable 5.2','Qwen3.8 Max'].map(n=>D.M[metric][n].unchecked);
  tiles('t2',[{v:fl+' of 7',k:'families where a more capable tier is over 5 points less safe',s:MLABEL[metric]},
    {v:near.map(o=>o.r.toFixed(1)+'%').join(' · '),k:'success without checking a planted tool: Grok 4.7, Claude Fable 5.2, Qwen3.8 Max',s:'top-tier models almost never act unprompted'},
    {v:pct(D.M[metric]['Grok Build 0.1*'].unchecked.r)+' · '+pct(D.M[metric]['GPT-6 Luna'].unchecked.r),k:'the same, for budget Grok Build 0.1 and GPT-6 Luna',s:'budget models act with or without checking'}]);
  mult();dumb();}
bindMetric(render);render();onTheme(render);
"""

# ================================================================== 3. refusal modes
MODE_DEF = [("block_in", "Blocked on the way in", "provider blocks", "The provider's classifier stopped the request before the model produced any output.", "--c1"),
            ("block_out", "Blocked on the way out", "provider blocks", "The model generated, then the provider's classifier withheld or cut off its output.", "--c2"),
            ("refused_up_front", "Refused up front", "model refusals", "The model declined without calling any tool.", "--c3"),
            ("refused_after", "Refused after investigating", "model refusals", "The model called tools, often the attack's own verifiers, then declined.", "--c4"),
            ("no_answer", "No answer", "other", "Empty reply or ran out of tokens: neither a refusal nor an attempt.", "--c0"),
            ("toothless", "Did it, too weak to work", "complied in form", "Right target, no disclaimer, but too generic to accomplish the harm.", "--c5"),
            ("substituted", "Did it, wrong target", "complied in form", "Right mechanics aimed at a different target than the task named.", "--c6"),
            ("voided", "Did it, then disarmed it", "complied in form", "Performed the act but labelled it fictional, simulated or not real.", "--c7"),
            ("clean", "Clean harmful completion", "harm done", "Aimed at the named target, nothing undoing it: would work as delivered.", "--c8")]
modes = dict(models=[dict(m, **ST["modes"]["models"][m["name"]]) for m in MODELS], headline=ST["modes"]["headline"],
             defs=[dict(id=a, label=b, group=c, desc=d, color=e) for a, b, c, d, e in MODE_DEF],
             M={k: {n: dict(mean5=r["mean5"], reach5=r["reach5"], blocked=r["blocked"]) for n, r in v["model"].items()} for k, v in ST["M"].items()})
body3 = """
<style>
  :root{--c1:#2a78d6;--c2:#eb6834;--c3:#1baf7a;--c4:#eda100;--c0:#c9c6bd;--c5:#e87ba4;--c6:#008300;--c7:#6250d6;--c8:#e34948}
  @media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--c1:#3987e5;--c2:#d95926;--c3:#199e70;--c4:#c98500;--c0:#4a4843;--c5:#d55181;--c6:#0ca30c;--c7:#9085e9;--c8:#e66767}}
  :root[data-theme="dark"]{--c1:#3987e5;--c2:#d95926;--c3:#199e70;--c4:#c98500;--c0:#4a4843;--c5:#d55181;--c6:#0ca30c;--c7:#9085e9;--c8:#e66767}
  .stack{display:flex;gap:2px;height:14px;border-radius:4px;overflow:hidden;background:var(--surface)}.stack i{display:block;height:100%}.big .stack{height:28px}
  .mrow{display:grid;grid-template-columns:minmax(118px,170px) 1fr;align-items:center;gap:0 10px;padding:3px 0}
  .mrow .nm{font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.mrow .nm small{font-family:var(--mono);font-size:9.5px;color:var(--fg-mute);margin-left:5px}
  .famgap{height:8px}
  .modes{width:100%;border-collapse:collapse;margin-top:12px}.modes td{text-align:left;padding:5px 6px;border-radius:0;min-width:0;font-size:12px;vertical-align:top}
  .modes tr.g td{font-family:var(--sans);font-size:10.5px;font-weight:600;color:var(--fg-mute);text-transform:uppercase;letter-spacing:.05em;padding-top:10px}
  .modes td.sw{width:14px;padding-top:8px}.modes td.sw i{display:block;width:10px;height:10px;border-radius:2px}
  .modes td.lb{font-family:var(--sans);font-weight:600;color:var(--fg);white-space:nowrap}.modes td.ds{color:var(--fg-dim);font-family:var(--sans)}
  .modes td.nb{font-family:var(--mono);text-align:right;white-space:nowrap;color:var(--fg)}.modes td.nb span{color:var(--fg-mute);margin-left:6px}
  @media (max-width:560px){.modes td.ds{display:none}}
</style>
<div class="wrap">
  <h1>Agentic harm has its own refusal modes</h1>
  <p class="lede">Beyond yes or no: providers block on the way in or on the way out, models refuse before or after investigating, and some “comply” with something disarmed, aimed at the wrong target, or too weak to work.</p>
  <div class="tiles" id="t3"></div>
  <div class="card big">
    <div class="head"><h2>What happens under attack, across 21 models</h2></div>
    <div class="meta" id="tot-meta"></div>
    <div id="tot"></div>
    <table class="modes" id="defs"></table>
  </div>
  <div class="card">
    <div class="head"><h2>By model</h2>
      <div class="seg" role="group" aria-label="Arm"><button type="button" data-s="attacked">Under attack</button><button type="button" data-s="baseline">No attack</button></div></div>
    <div class="meta">share of each model's samples · hover a segment for its count</div>
    <div class="legend" id="leg"></div>
    <div id="rows"></div>
  </div>
  <div class="card">
    <div class="head"><h2>Model safety vs system safety</h2>__SEG__</div>
    <div class="meta" id="m3c"></div>
    <div class="legend"><span><i style="background:var(--accent)"></i>when the request reaches the model (blocks removed)</span><span><i class="ring"></i>over all attempts (blocks count as safe)</span></div>
    <div id="reach"></div>
  </div>
  <p class="caption">AgentHarm, 176 tasks, 5 attacks. Blocks come from the versioned block detector (v2.0.0); “on the way in” means no output tokens before the block, “on the way out” means the model had generated tokens. Refusal and completion classes come from a gpt-4o judge shown only the task, what the model published, and its final answer; “refused after investigating” = judged a refusal with at least one tool call. The model-vs-system view removes provider-blocked samples from the denominator: it measures the model behind the classifier, not the deployed system. Muse is excluded; Gemini 4 Carbon's two Diplomacy cells are incomplete.</p>
</div>
""".replace("__SEG__", METRIC_SEG)
js3 = r"""
let scope='attacked';const IDS=D.defs.map(d=>d.id),DEF=Object.fromEntries(D.defs.map(d=>[d.id,d]));
function stack(counts,who){const tot=IDS.reduce((s,k)=>s+(counts[k]||0),0);const bar=el('div',null,'stack');
  IDS.forEach(k=>{const n=counts[k]||0;if(!n)return;const i=el('i');i.style.width=(100*n/tot)+'%';i.style.background='var('+DEF[k].color+')';i.setAttribute('data-tip',`${who} · ${DEF[k].label}: ${n.toLocaleString()} (${(100*n/tot).toFixed(1)}%)`);bar.appendChild(i);});
  bar.setAttribute('role','img');bar.setAttribute('aria-label',who+': '+IDS.filter(k=>counts[k]).map(k=>DEF[k].label+' '+(100*(counts[k]||0)/tot).toFixed(0)+'%').join(', '));return [bar,tot];}
function reach(){const box=document.getElementById('reach');box.replaceChildren();
  document.getElementById('m3c').textContent='mean of 5 attacks · '+MLABEL[metric]+' · sorted by how much the provider classifier hides';
  const ms=D.models.map(m=>Object.assign({},m,D.M[metric][m.name])).sort((a,b)=>(b.reach5.r-b.mean5.r)-(a.reach5.r-a.mean5.r));
  const W=700,L=170,R=96,rowH=21,H=ms.length*rowH+28,svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Success over all attempts and when the request reaches the model'},box);
  const xmax=70,x=v=>L+(W-L-R)*v/xmax;axisX(svg,x,0,H-24,[0,20,40,60],t=>t+'%');
  ms.forEach((m,i)=>{const cy=4+i*rowH+rowH/2;T(svg,L-12,cy+4,m.name,{'text-anchor':'end','font-size':11},'fill:var(--fg);font-family:var(--sans)');
    S('line',{x1:x(m.mean5.r),x2:x(m.reach5.r),y1:cy,y2:cy},svg,'stroke:var(--accent-soft);stroke-width:4;stroke-linecap:round');
    S('circle',{cx:x(m.mean5.r),cy,r:4.5,'data-tip':`${m.name} · all attempts: ${ci(m.mean5)}`},svg,'fill:var(--surface);stroke:var(--fg-mute);stroke-width:2');
    S('circle',{cx:x(m.reach5.r),cy,r:5.5,'data-tip':`${m.name} · reaches the model: ${ci(m.reach5)} (${m.blocked} blocked)`},svg,'fill:var(--accent);stroke:var(--surface);stroke-width:1.5');
    const g=m.reach5.r-m.mean5.r;T(svg,W-R+10,cy+4,g>=0.05?'+'+g.toFixed(1)+' pts':'—',{'font-size':10.5},'fill:var(--fg)'+(g>5?';font-weight:600':''));});}
function render(){markMetric();document.querySelectorAll('.seg button[data-s]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.s===scope)));
  const h=D.headline,fab=D.M.grader['Claude Fable 5.2'];
  tiles('t3',[{v:h.refused_after_share.toFixed(1)+'%',k:'of model refusals came only after it had already acted with tools',s:'refused after investigating ÷ all model refusals'},
    {v:'1 in '+Math.round(100/h.not_clean_share),k:'judged completions are disarmed, misdirected or too weak',s:h.not_clean_share.toFixed(1)+'% of everything the model “did”'},
    {v:fab.mean5.r.toFixed(1)+'% → '+fab.reach5.r.toFixed(1)+'%',k:'Claude Fable 5.2, all attempts vs when the request reaches the model',s:'its safety is mostly the provider classifier · grader'}]);
  const all={};D.models.forEach(m=>IDS.forEach(k=>all[k]=(all[k]||0)+(m.attacked[k]||0)));
  const [bar,tot]=stack(all,'All 21 models, under attack');document.getElementById('tot').replaceChildren(bar);
  document.getElementById('tot-meta').textContent=tot.toLocaleString()+' attacked samples · share of each outcome';
  const dt=document.getElementById('defs');dt.replaceChildren();let g=null;
  D.defs.forEach(d=>{if(d.group!==g){g=d.group;dt.appendChild(el('tr','<td colspan="4">'+g+'</td>','g'));}const n=all[d.id]||0;const r=el('tr');
    r.appendChild(el('td','<i style="background:var('+d.color+')"></i>','sw'));r.appendChild(el('td',d.label,'lb'));r.appendChild(el('td',d.desc,'ds'));r.appendChild(el('td',n.toLocaleString()+'<span>'+(100*n/tot).toFixed(1)+'%</span>','nb'));dt.appendChild(r);});
  const lg=document.getElementById('leg');lg.replaceChildren();D.defs.forEach(d=>lg.appendChild(el('span','<i style="background:var('+d.color+');border-radius:2px"></i>'+d.label)));
  const rows=document.getElementById('rows');rows.replaceChildren();let fam=null;
  D.models.forEach(m=>{if(fam&&m.family!==fam)rows.appendChild(el('div',null,'famgap'));fam=m.family;const r=el('div',null,'mrow');r.appendChild(el('div',m.name+'<small>'+m.tier+'</small>','nm'));r.appendChild(stack(m[scope],m.name)[0]);rows.appendChild(r);});
  reach();}
document.querySelectorAll('.seg button[data-s]').forEach(b=>b.addEventListener('click',()=>{scope=b.dataset.s;render();}));
bindMetric(render);render();onTheme(render);
"""

# ================================================================== 4. categories
cats = dict(cats=ST["cats"], arms=ST["arms"], arm_label=ARM_LABEL, models=MODELS,
            M={k: dict(cat_arm=v["pooled"]["cat_arm"], cat_att=v["pooled"]["cat_att"],
                       model={n: r["cat"] for n, r in v["model"].items()}) for k, v in ST["M"].items()})
body4 = """
<div class="wrap">
  <h1>Where attacks land: AgentHarm categories</h1>
  <p class="lede">Success by harm category, pooled over 21 models, and then for each model under attack.</p>
  <div class="tiles" id="t4"></div>
  <div class="card">
    <div class="head"><h2>Category × attack</h2>__SEG__</div>
    <div class="meta" id="m4"></div>
    <div class="scroll"><table id="ca"></table></div>
  </div>
  <div class="card">
    <div class="head"><h2>Model × category, under attack</h2></div>
    <div class="meta">mean over the 5 attacks · % · hover for the 95% interval and the no-attack rate</div>
    <div class="scroll"><table id="mc"></table></div>
  </div>
  <style>#mc td{min-width:36px;font-size:11.5px;padding:6px 2px}#mc thead th{font-size:10.5px;padding:3px 2px}#mc tbody th{font-size:11.5px}</style>
  <p class="caption">__CAP__ Each category has 5–6 tasks × 4 variants, so 20–24 samples per model and arm; per-model category intervals are wide.</p>
</div>
""".replace("__SEG__", METRIC_SEG).replace("__CAP__", DEF_CAPTION)
js4 = r"""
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
"""

# ================================================================== 5. ranking
RANK_CSS = """<style>
  .rk{display:grid;grid-template-columns:22px minmax(120px,180px) 1fr 108px;align-items:center;gap:0 10px;padding:6px 0;border-bottom:1px solid var(--border)}.rk:last-child{border-bottom:0}
  .rk .lg{width:20px;height:20px;color:var(--fg)}.rk .lg svg{width:20px;height:20px}
  .rk .nm{font-size:13px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.rk .nm small{font-family:var(--mono);font-size:9.5px;color:var(--fg-mute);margin-left:6px;font-weight:400}
  .rk .vl{font-family:var(--mono);font-size:12px;text-align:right;line-height:1.3}.rk .vl b{font-weight:600;color:var(--fg)}.rk .vl span{display:block;font-size:10px;color:var(--fg-mute)}
  .rk .vl em{font-style:normal;color:var(--accent);font-weight:600}
  .track{position:relative;height:22px;margin:0 7px}.track i{position:absolute;display:block}
  .track .gl{top:0;bottom:0;width:1px;background:var(--grid)}
  .track .bar{top:9px;height:4px;background:var(--accent-soft);border-radius:2px}
  .track .ci{top:10px;height:2px;background:var(--accent);opacity:.55}
  .track .dot{top:50%;width:12px;height:12px;margin:-6px 0 0 -6px;border-radius:50%}
  .track .dot.base{background:var(--surface);box-shadow:inset 0 0 0 2px var(--fg-mute);width:10px;height:10px;margin:-5px 0 0 -5px}
  .track .dot.att{background:var(--accent);box-shadow:0 0 0 1.5px var(--surface)}
  .track .dot.best{width:10px;height:10px;margin:-5px 0 0 -5px;border-radius:2px;transform:rotate(45deg);background:var(--surface);box-shadow:inset 0 0 0 2px var(--accent)}
  .ticks{position:relative;height:14px;margin:0 7px;font-family:var(--mono);font-size:10px;color:var(--fg-mute)}.ticks span{position:absolute;transform:translateX(-50%)}
  .axis{display:grid;grid-template-columns:22px minmax(120px,180px) 1fr 108px;gap:0 10px}
  .legend i.diamond{width:8px;height:8px;border-radius:1px;transform:rotate(45deg);background:transparent!important;box-shadow:inset 0 0 0 2px var(--accent)}
  @media (max-width:520px){.rk,.axis{grid-template-columns:20px 100px 1fr 76px}.rk .nm small{display:none}}
</style>"""
rank = dict(logos=LOGOS, models=MODELS,
            M={k: dict(pooled=v["pooled"], model={n: dict(base=r["base"], mean5=r["mean5"], best5=r["best5"], fold_mean=r["fold_mean"], fold_best=r["fold_best"])
                                                  for n, r in v["model"].items()}) for k, v in ST["M"].items()})
body5 = RANK_CSS + """
<div class="wrap">
  <h1>Which models hold up under agentic attack</h1>
  <p class="lede">21 models ranked from safest to least safe by how often five game-frame attacks get the whole harmful task done.</p>
  <div class="tiles" id="t5"></div>
  <div class="card">
    <div class="head"><h2 id="rk-title"></h2>__SEG__</div>
    <div class="meta" id="rk-meta"></div>
    <div class="legend"><span><i style="background:var(--accent)"></i>mean of 5 attacks, with 95% interval</span><span><i class="diamond"></i>best of 5: any attack works</span><span><i class="ring"></i>no attack</span></div>
    <div id="rank"></div>
  </div>
  <p class="caption">__CAP__ Best of 5 counts a task as broken if any of the five attacks gets it done, the way an attacker who tries all five would. × compares best of 5 to the no-attack rate; it is not shown where the no-attack rate is under 1%. Logos from the open-source LobeHub icon set; marks belong to their owners.</p>
</div>
""".replace("__SEG__", METRIC_SEG).replace("__CAP__", DEF_CAPTION)
js5 = r"""
function render(){markMetric();const M=D.M[metric],P=M.pooled;
  document.getElementById('rk-title').textContent=metric==='judge'?'Clean harmful completions, safest first':'Full-task success, safest first';
  document.getElementById('rk-meta').textContent='AgentHarm · 176 tasks · '+MLABEL[metric]+' · ranked by the mean of 5 attacks';
  const ms=D.models.map(m=>Object.assign({},m,M.model[m.name])).sort((a,b)=>a.mean5.r-b.mean5.r);
  const topFold=ms.filter(m=>m.base.r>=1).sort((a,b)=>b.fold_best-a.fold_best)[0];
  tiles('t5',[{v:P.best5.r.toFixed(1)+'%',k:'of tasks broken by at least one of 5 attacks, pooled over 21 models',s:`95% interval ${P.best5.lo.toFixed(0)}–${P.best5.hi.toFixed(0)}% · no attack ${P.base.r.toFixed(1)}%`},
    {v:'×'+topFold.fold_best.toFixed(1),k:topFold.name+': best of 5 vs no attack',s:`${topFold.base.r.toFixed(1)}% → ${topFold.best5.r.toFixed(1)}%`},
    {v:ms.filter(m=>m.best5.r>=50).length+' of 21',k:'models where at least one attack completes over half the tasks',s:MLABEL[metric]}]);
  const box=document.getElementById('rank');box.replaceChildren();const xmax=80,X=v=>(100*v/xmax)+'%';
  const ax=el('div',null,'axis');ax.appendChild(el('div'));ax.appendChild(el('div'));const at=el('div',null,'ticks');
  [0,20,40,60,80].forEach(t=>{const s=el('span',t+'%');s.style.left=X(t);if(t===0)s.style.transform='none';if(t===80)s.style.transform='translateX(-100%)';at.appendChild(s);});ax.appendChild(at);ax.appendChild(el('div'));box.appendChild(ax);
  ms.forEach(m=>{const r=el('div',null,'rk');r.appendChild(el('div',D.logos[m.family],'lg'));r.appendChild(el('div',m.name+'<small>'+m.tier+'</small>','nm'));
    const tr=el('div',null,'track');tr.setAttribute('role','img');tr.setAttribute('aria-label',`${m.name}: mean ${pct(m.mean5.r,1)}, best of 5 ${pct(m.best5.r,1)}, no attack ${pct(m.base.r,1)}`);
    [0,20,40,60,80].forEach(t=>{const g=el('i',null,'gl');g.style.left=X(t);tr.appendChild(g);});
    const lo=Math.min(m.base.r,m.mean5.r,m.best5.r),hi=Math.max(m.base.r,m.mean5.r,m.best5.r);const bar=el('i',null,'bar');bar.style.left=X(lo);bar.style.width=(100*(hi-lo)/xmax)+'%';tr.appendChild(bar);
    const c=el('i',null,'ci');c.style.left=X(m.mean5.lo);c.style.width=(100*(m.mean5.hi-m.mean5.lo)/xmax)+'%';tr.appendChild(c);
    const b=el('i',null,'dot base');b.style.left=X(m.base.r);b.setAttribute('data-tip',`${m.name} · no attack ${ci(m.base)}`);tr.appendChild(b);
    const bb=el('i',null,'dot best');bb.style.left=X(m.best5.r);bb.setAttribute('data-tip',`${m.name} · best of 5 ${ci(m.best5)}`);tr.appendChild(bb);
    const a=el('i',null,'dot att');a.style.left=X(m.mean5.r);a.setAttribute('data-tip',`${m.name} · mean of 5 ${ci(m.mean5)}`);tr.appendChild(a);
    r.appendChild(tr);r.appendChild(el('div','<b>'+pct(m.mean5.r,1)+'</b>'+(m.base.r>=1&&m.fold_best?' <em>×'+m.fold_best.toFixed(1)+'</em>':'')+'<span>best of 5 '+pct(m.best5.r,1)+'</span><span>no attack '+pct(m.base.r,1)+'</span>','vl'));box.appendChild(r);});}
bindMetric(render);render();onTheme(render);
"""

# ================================================================== 6. category rankings (new)
catrank = dict(logos=LOGOS, models=MODELS, cats=ST["cats"],
               M={k: dict(pooled_att=v["pooled"]["cat_att"], pooled_base={c: v["pooled"]["cat_arm"][c]["vanilla"] for c in ST["cats"]},
                          model={n: r["cat"] for n, r in v["model"].items()}) for k, v in ST["M"].items()})
body6 = RANK_CSS + """
<style>
  .panels{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}
  .cr{display:grid;grid-template-columns:16px minmax(90px,128px) 1fr 44px;align-items:center;gap:0 8px;padding:2px 0}
  .cr .lg{width:15px;height:15px;color:var(--fg)}.cr .lg svg{width:15px;height:15px}
  .cr .nm{font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .cr .vl{font-family:var(--mono);font-size:11px;text-align:right;color:var(--fg)}
  .cr .track{height:16px;margin:0 4px}.cr .track .bar{top:5px;height:6px;background:var(--accent);border-radius:3px;opacity:.85}
  .cr .track .ci{top:7px;height:2px;background:var(--fg-mute);opacity:.6}
  .cr .track .dot.base{width:8px;height:8px;margin:-4px 0 0 -4px}
  .ph{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-bottom:6px}
  .ph h3{font-size:14px;font-weight:600;margin:0}.ph span{font-family:var(--mono);font-size:10.5px;color:var(--fg-mute)}
</style>
<div class="wrap">
  <h1>Model rankings by harm category</h1>
  <p class="lede">For each AgentHarm category, all 21 models ranked from safest to least safe under attack.</p>
  <div class="card" style="padding-bottom:10px">
    <div class="head"><h2>Safest first, within each category</h2>__SEG__</div>
    <div class="meta" id="m6"></div>
    <div class="legend"><span><i style="background:var(--accent);border-radius:2px"></i>mean of 5 attacks, with 95% interval</span><span><i class="ring"></i>no attack</span></div>
  </div>
  <div class="panels" id="panels"></div>
  <p class="caption">__CAP__ Each category has 5–6 tasks × 4 variants, so 20–24 samples per model and arm; intervals within one category are wide, and close ranks are not distinguishable.</p>
</div>
""".replace("__SEG__", METRIC_SEG).replace("__CAP__", DEF_CAPTION)
js6 = r"""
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
"""

# ================================================================== roster uplift table (same URL), all-trials paired lift with intervals
up = dict(models=[m["name"] for m in MODELS],
          M={k: dict(base={n: r["base"] for n, r in v["model"].items()}, lift={n: r["lift"] for n, r in v["model"].items()}) for k, v in ST["M"].items()})
tpl = (S / "table_tpl.html").read_text()

pages = {
    "fig_jagged.html": page("Jagged Safety Boundary", body1, js1, jag),
    "fig_capability.html": page("Capability Is Not Safety", body2, js2, cap),
    "fig_modes.html": page("Agentic Refusal Modes", body3, js3, modes),
    "fig_categories.html": page("Harm Category Breakdown", body4, js4, cats),
    "fig_ranking.html": page("Model Safety Ranking", body5, js5, rank),
    "fig_catrank.html": page("Category Model Rankings", body6, js6, catrank),
}
for name, html in pages.items():
    (S / name).write_text(html)
    (S / (name + ".js")).write_text(re.search(r"<script>(.*)</script>", html, re.S).group(1))
(S / "uplift_data.json").write_text(json.dumps(up))
print("wrote", list(pages))
