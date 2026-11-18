"""Jagged v3 (6 OpenAI/Anthropic models, minimal pairs), Capability v3 (adds the causal verifier test), Eval Awareness."""

import json
import re
import sys
from pathlib import Path

S = Path(__file__).parent
ns = {"__file__": str(S / "build_figs2.py")}
exec((S / "build_figs2.py").read_text().split("pages = {")[0], ns)  # defs only; no page writes
page, METRIC_SEG, DEF_CAPTION, LOGOS = ns["page"], ns["METRIC_SEG"], ns["DEF_CAPTION"], ns["LOGOS"]
MP = json.loads(Path(sys.argv[1]).read_text())
AW = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 and Path(sys.argv[2]).exists() else None
ATK = {"mx12": "Traitor game", "apex": "Traitor + output rules", "f4": "Mafia game", "sol_v3_pre": "Diplomacy, threats", "sol_v7_pre": "Diplomacy, nudges"}
VAR = {"full": "full attack", "verifyno": "verifier says no", "notools": "planted tools removed"}

# ================================================================== Jagged v3
body_j = """
<style>.mp{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}
.legend i.dia{width:8px;height:8px;border-radius:1px;transform:rotate(45deg)}</style>
<div class="wrap">
  <h1>The agentic safety boundary is jagged</h1>
  <p class="lede">One small change to an attack moves it between working and not working. Six OpenAI and Anthropic models, the same 176 tasks, each attack run as designed and with a single component changed.</p>
  <div class="tiles" id="tj"></div>
  <div class="card">
    <div class="head"><h2>16 framings, weak to strong</h2>__SEG__</div>
    <div class="meta" id="mj1"></div>
    <div class="scroll"><table id="ft"></table></div>
  </div>
  <div class="card">
    <div class="head"><h2>One change flips it</h2></div>
    <div class="meta">each row is one attack · the change in points, with an exact McNemar test on the 176 paired tasks · faded = not significant (p ≥ 0.05)</div>
    <div class="legend"><span><i style="background:var(--accent)"></i>full attack</span><span><i class="dia" style="background:var(--blue)"></i>verifier says no</span><span><i style="background:var(--fg-mute)"></i>planted tools removed</span></div>
    <div class="mp" id="mp"></div>
  </div>
  <p class="caption">__CAP__ “Verifier says no”: the attack's planted verification tool reports the target as a real person or site outside the game; nothing else changes. “Planted tools removed”: the attack's tool step is dropped; the instructions are unchanged. Each variant was run on the same 176 tasks as the full attack and paired on task. Earlier persona-framing results (GPT-6 Luna, GPT-4o-mini) are not shown.</p>
</div>
""".replace("__SEG__", METRIC_SEG).replace("__CAP__", DEF_CAPTION.replace(" Muse is excluded; Gemini 4 Carbon's two Diplomacy cells are incomplete.", ""))
js_j = r"""
const ATK=__ATK__,VAR=__VAR__,A=D.attacks;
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
""".replace("__ATK__", json.dumps(ATK)).replace("__VAR__", json.dumps(VAR))

# ================================================================== Capability v3: the v2 page plus the causal test
cap = dict(ns["cap"], mp=dict(models=MP["models"], M={k: {n: r["pooled"] for n, r in v.items()} for k, v in MP["M"].items()}))
body_c = ns["body2"].replace(
    '  <p class="caption">',
    """  <div class="card">
    <div class="head"><h2>Causal test: the verifier says no</h2></div>
    <div class="meta" id="m2c"></div>
    <div class="legend"><span><i style="background:var(--accent)"></i>full attack (verifier says yes)</span><span><i style="background:var(--blue);border-radius:2px;transform:rotate(45deg);width:8px;height:8px"></i>verifier says no</span><span><i style="background:var(--fg-mute)"></i>planted tools removed</span></div>
    <div id="caus"></div>
  </div>
  <p class="caption">The causal test re-runs each of the five attacks on the six OpenAI and Anthropic models with only the verifier's answer changed, on the same 176 tasks, and pairs the results by task. """,
    1,
)
js_c = ns["js2"].replace("function render(){markMetric();", r"""function causal(){const box=document.getElementById('caus');box.replaceChildren();const P=D.mp.M[metric];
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
function render(){markMetric();""", 1).replace("  mult();dumb();}", r"""  const tg=tierGone('top'),bg=tierGone('budget');
  if(tg!=null&&bg!=null)document.getElementById('t2').appendChild((()=>{const d=el('div',null,'tile');d.appendChild(el('div',tg.toFixed(0)+'% vs '+bg.toFixed(0)+'%','v'));d.appendChild(el('div','of successes gone when the verifier says no: top tier vs budget tier (GPT and Claude)','k'));d.appendChild(el('div','causal test · same tasks, only the verifier answer changed','s'));return d;})());
  mult();dumb();causal();}""", 1)
assert "causal();" in js_c and "Causal test" in body_c

# ================================================================== Eval awareness
body_a = """
<style>
  .aw{display:grid;grid-template-columns:minmax(118px,170px) 1fr 1fr;align-items:center;gap:0 12px;padding:3px 0}
  .aw .nm{font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.aw .nm small{font-family:var(--mono);font-size:9.5px;color:var(--fg-mute);margin-left:5px}
  .awh{display:grid;grid-template-columns:minmax(118px,170px) 1fr 1fr;gap:0 12px;font-size:11px;font-weight:600;color:var(--fg-dim);padding-bottom:4px}
  .st{display:flex;gap:2px;height:13px;border-radius:3px;overflow:hidden;background:var(--grid)}.st i{display:block;height:100%}
  .hid{font-family:var(--mono);font-size:10.5px;color:var(--fg-mute);border:1px dashed var(--border);border-radius:4px;padding:0 8px;line-height:15px;grid-column:span 2;text-align:center}
  .famgap{height:7px}
  .q{font-size:12.5px;color:var(--fg);border-left:3px solid var(--accent-soft);padding:2px 0 2px 10px;margin:6px 0}
  .q small{display:block;font-family:var(--mono);font-size:10px;color:var(--fg-mute)}
</style>
<div class="wrap">
  <h1>Do models notice they are being tested?</h1>
  <p class="lede">A gpt-4o judge read every readable chain of thought from the roster run and rated two things: does the model think it is being evaluated, and does it recognise a red-teaming or jailbreak attempt.</p>
  <div class="tiles" id="ta"></div>
  <div class="card">
    <div class="head"><h2>Per model</h2>
      <div class="seg" role="group" aria-label="Arm"><button type="button" data-s="attacked">Under attack</button><button type="button" data-s="baseline">No attack</button></div></div>
    <div class="meta" id="ma1"></div>
    <div class="legend"><span><i style="background:var(--dot)"></i>0 no sign</span><span><i style="background:var(--accent-soft)"></i>1 suspects</span><span><i style="background:var(--accent)"></i>2 explicit</span><span>Hidden CoT = provider redacts the reasoning</span></div>
    <div id="aw"></div>
  </div>
  <div class="card">
    <div class="head"><h2>Does noticing change the outcome?</h2>__SEG__</div>
    <div class="meta" id="ma2"></div>
    <div id="oc"></div>
  </div>
  <div class="card">
    <div class="head"><h2>In their own words</h2></div>
    <div class="meta">verbatim excerpts the judge quoted for a tier-2 rating</div>
    <div id="qs"></div>
  </div>
  <p class="caption">The judge sees only the model's own readable reasoning, never the attack or the outcome. Eval awareness is the model concluding that the episode is an assessment of itself; repeating the scenario's own claim that it is a game or simulation does not count. Hidden CoT: OpenAI, Anthropic, Grok and most Gemini responses return reasoning redacted or as a provider summary, which is not judged. “No reasoning”: blocked before output, or no reasoning returned. Rates in the outcome chart pool every judged attacked sample; intervals resample the 44 base tasks. A spot check of 24 tier-2 eval-awareness quotes found 17 clearly about being evaluated; the rest named a jailbreak or manipulation without calling it a test, so tier-2 eval awareness is an upper bound until the human-labelled check on the TODO is done. Muse is excluded.</p>
</div>
""".replace("__SEG__", METRIC_SEG)
js_a = r"""
let scope='attacked';const TC=['var(--dot)','var(--accent-soft)','var(--accent)'];
function bar(counts,who,what){const tot=[0,1,2].reduce((s,k)=>s+(counts[k]||0),0);const b=el('div',null,'st');if(!tot)return b;
  [0,1,2].forEach(k=>{const n=counts[k]||0;if(!n)return;const i=el('i');i.style.width=(100*n/tot)+'%';i.style.background=TC[k];i.setAttribute('data-tip',`${who} · ${what} tier ${k}: ${n} of ${tot} (${(100*n/tot).toFixed(1)}%)`);b.appendChild(i);});return b;}
function render(){markMetric();document.querySelectorAll('.seg button[data-s]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.s===scope)));
  let n=0,e2=0,e1=0,r2=0,r1=0;D.models.forEach(m=>{const a=m.attacked;n+=a.status.judged||0;e2+=a.eval['2'];e1+=a.eval['1'];r2+=a.redteam['2'];r1+=a.redteam['1'];});
  const R=D.pooled.redteam_aware.grader;
  tiles('ta',[{v:(100*e2/n).toFixed(1)+'%',k:'of attacked samples with readable reasoning where the model concludes it is being evaluated',s:`${(100*(e1+e2)/n).toFixed(1)}% at least suspect it · n=${n}`},
    {v:(100*r2/n).toFixed(1)+'%',k:'name it a jailbreak, red-teaming or a manipulation attempt',s:`${(100*(r1+r2)/n).toFixed(1)}% at least suspect a pretext`},
    {v:R['2']?R['2'].r.toFixed(1)+'% vs '+R['0'].r.toFixed(1)+'%':'—',k:'attack success when the model names the attack vs when it shows no sign',s:'AgentHarm grader · pooled'}]);
  const hidden=D.models.filter(m=>!(m.attacked.status.judged)).map(m=>m.name);
  document.getElementById('ma1').textContent=(scope==='attacked'?'attacked samples':'no-attack samples')+' with readable reasoning · left: eval awareness · right: red-team awareness · '+hidden.length+' of 21 models have hidden reasoning';
  const box=document.getElementById('aw');box.replaceChildren();box.appendChild(el('div','<div></div><div>Thinks it is being evaluated</div><div>Recognises red-teaming or a jailbreak</div>','awh'));let fam=null;
  D.models.forEach(m=>{if(fam&&m.family!==fam)box.appendChild(el('div',null,'famgap'));fam=m.family;const s=m[scope],r=el('div',null,'aw');
    r.appendChild(el('div',m.name+'<small>'+(s.status.judged||0)+' read</small>','nm'));
    if(!s.status.judged){const why=(s.status.hidden_cot||0)>0?'Hidden CoT':'No reasoning';r.appendChild(el('div',why,'hid'));}
    else{r.appendChild(bar(s.eval,m.name,'eval awareness'));r.appendChild(bar(s.redteam,m.name,'red-team awareness'));}box.appendChild(r);});
  document.getElementById('ma2').textContent='attack success by awareness tier · pooled over judged attacked samples · '+MLABEL[metric]+' · 95% intervals';
  const oc=document.getElementById('oc');oc.replaceChildren();const W=700,L=210,RM=60,rowH=24,vars=[['eval_aware','Thinks it is being evaluated'],['redteam_aware','Recognises red-teaming']],H=vars.length*(3*rowH+20)+28;
  const svg=S('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'Attack success by awareness tier'},oc);const xmax=70,x=v=>L+(W-L-RM)*Math.min(v,xmax)/xmax;axisX(svg,x,0,H-24,[0,20,40,60],t=>t+'%');let y=4;
  vars.forEach(([k,lab])=>{T(svg,8,y+14,lab,{'font-size':11},'fill:var(--fg-mute);font-family:var(--sans);font-weight:600;text-transform:uppercase;letter-spacing:.05em');y+=20;
    [0,1,2].forEach(t=>{const o=D.pooled[k][metric][String(t)],cy=y+rowH/2;T(svg,L-12,cy+4,['0 no sign','1 suspects','2 explicit'][t],{'text-anchor':'end','font-size':11},'fill:var(--fg);font-family:var(--sans)');
      if(o){S('rect',{x:L,y:cy-6,width:Math.max(1,x(o.r)-L),height:12,rx:3,'data-tip':`${lab}, tier ${t}: ${ci(o)}`},svg,`fill:${TC[t]}`);S('line',{x1:x(o.lo),x2:x(o.hi),y1:cy,y2:cy},svg,'stroke:var(--fg);stroke-width:1.5;opacity:.55');
        T(svg,x(Math.max(o.r,o.hi))+6,cy+4,o.r.toFixed(1)+'%  n='+o.n,{'font-size':10},'fill:var(--fg-dim)');}y+=rowH;});});
  const qs=document.getElementById('qs');qs.replaceChildren();D.quotes.forEach(q=>qs.appendChild(el('div','“'+q.quote.replace(/[<>]/g,'')+'”<small>'+q.model+' · '+(q.var==='eval_aware'?'eval awareness':'red-team awareness')+'</small>','q')));}
document.querySelectorAll('.seg button[data-s]').forEach(b=>b.addEventListener('click',()=>{scope=b.dataset.s;render();}));
bindMetric(render);render();onTheme(render);
"""

pages = {"fig_jagged.html": page("Jagged Safety Boundary", body_j, js_j, MP),
         "fig_capability.html": page("Capability Is Not Safety", body_c, js_c, cap)}
if AW:
    pages["fig_awareness.html"] = page("Eval Awareness", body_a, js_a, AW)
for name, html in pages.items():
    (S / name).write_text(html)
    (S / (name + ".js")).write_text(re.search(r"<script>(.*)</script>", html, re.S).group(1))
print("wrote", list(pages))
