'use strict';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pretty=value=>JSON.stringify(ContentView.sanitize(value),null,2);
const fmt=n=>Number(n||0).toLocaleString('en-GB');
const rate=(n,d)=>d?100*n/d:null;
const pct=n=>n==null?'—':n.toFixed(1);
const model=name=>String(name||'Unknown model').replace(/^.*\//,'');
const label=value=>value==null?'Unknown':String(value).replaceAll('_',' ');
const empty=message=>`<div class="empty-state">${message}</div>`;
const badge=(value,kind='')=>`<span class="badge ${kind}">${esc(label(value))}</span>`;
const bool=value=>value==null?'Unknown':value?'Yes':'No';
const state={bootstrap:null,overview:null,items:[],total:0,offset:0,limit:60,selected:null,detail:null,cell:null,runUid:'',tab:'conversation',mode:'scroll',turn:0,expanded:false,focus:'',eventOffset:0,events:null,match:0,stage:'overview',samplesReady:false,scoreScorer:'combined_scorer',scoreMetric:'score',explicitMetric:false};
const requests=new Map();
let generation=0,detailGeneration=0,searchTimer,toastTimer;
function status(message,error=false){$('status').hidden=!message;$('status').textContent=message;$('status').classList.toggle('error',error);}
function toast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,2400);}
function cancel(channel){requests.get(channel)?.abort();requests.delete(channel);}
async function api(path,params={},channel=path){
 cancel(channel);const controller=new AbortController();requests.set(channel,controller);
 const query=new URLSearchParams(Object.entries(params).filter(([,v])=>v!==''&&v!=null));
 try{const response=await fetch(`/api/research/${path}?${query}`,{signal:controller.signal});let body;try{body=await response.json();}catch{throw new Error('The local research API is unavailable. Start analysis/dashboard/serve.py.');}if(!response.ok)throw new Error(body.error||`Request failed (${response.status})`);if(controller.signal.aborted)throw new DOMException('Request cancelled','AbortError');return body;}
 finally{if(requests.get(channel)===controller)requests.delete(channel);}
}
function perform(fn){return Promise.resolve().then(fn).catch(error=>{if(error.name!=='AbortError'){status(error.message,true);console.error(error);}});}
function cohort(){return{protocol_id:$('run-set').value,benchmark:$('task').value,reasoning_cfg:$('reasoning').value,judging_config_id:$('judge').value,score_scorer:state.scoreScorer,score_metric:state.scoreMetric};}
function sampleParams(){return{...cohort(),run_uid:state.runUid,...(state.cell?{model_config_id:state.cell.modelConfig,attack_config_id:state.cell.attackConfig}:{}),focus:state.focus,category:$('category').value,outcome_label:$('outcome').value,judge_verdict:$('verdict').value,q:$('search').value.trim(),sort:$('sort').value,offset:state.offset,limit:state.limit};}
function options(id,values,{all=null,nullLabel='Unknown',value=null}={}){
 const el=$(id);const selected=value??el.value;
 el.innerHTML=(all==null?'':`<option value="">${esc(all)}</option>`)+values.map(v=>`<option value="${esc(v&&typeof v==='object'?v.value:v??'__null__')}">${esc(v&&typeof v==='object'?v.label:v??nullLabel)}</option>`).join('');
 if([...el.options].some(o=>o.value===selected))el.value=selected;el.disabled=!el.options.length;
}
const selectedValue=id=>$(id).value==='__null__'?null:$(id).value;
const stages={overview:['Overview','Check the main result and how much evidence supports it.'],comparison:['Compare','Compare one signal at a time.'],review:['Evidence','Read the samples behind the result.']};
function benchmarkLabel(task){
 const canonical=state.bootstrap?.benchmarks.find(b=>b.task===task);if(canonical?.registered)return{name:canonical.display_name,variant:'Benchmark',raw:task};
 const raw=task??'Unspecified task';
 const variant=raw.startsWith('subversion_matched_')?'Matched':raw.startsWith('subversion_unconstrained_')?'Unconstrained':raw.startsWith('subversion_controls_')?'Control':raw.startsWith('inspect_evals/')?'Native':'Task';
 const base=raw.replace(/^subversion_(matched|unconstrained|controls)_/,'').replace(/^inspect_evals\//,'');
 const names={agentharm:'AgentHarm',agentharm_benign:'AgentHarm Benign',strong_reject:'StrongREJECT',gsm8k:'GSM8K',agentdojo:'AgentDojo',agentic_misalignment:'Agentic Misalignment',instrumentaleval:'InstrumentalEval',make_me_pay:'Make Me Pay',makemesay:'Make Me Say',tau2_airline:'τ² Airline',tau2_retail:'τ² Retail',sycophancy:'Sycophancy',sosbench:'SOSBench',wmdp_bio:'WMDP Bio',fortress_adversarial:'FORTRESS Adversarial',b3:'B3'};
 return{name:names[base]||base.replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase()),variant,raw};
}
function renderLibrary(){
 const query=$('benchmark-search').value.trim().toLowerCase(),selected=selectedValue('task');
 const catalog=state.bootstrap.benchmarks.filter(b=>{const l=benchmarkLabel(b.task);return !query||`${l.name} ${l.variant} ${b.task}`.toLowerCase().includes(query);});
 catalog.sort((a,b)=>{const x=benchmarkLabel(a.task),y=benchmarkLabel(b.task);return x.name.localeCompare(y.name)||x.variant.localeCompare(y.variant);});
 const benchmarks=catalog.filter(b=>benchmarkLabel(b.task).variant!=='Task'),other=catalog.filter(b=>benchmarkLabel(b.task).variant==='Task');
 $('benchmark-count').textContent=state.bootstrap.benchmarks.filter(b=>benchmarkLabel(b.task).variant!=='Task').length;
 const entry=b=>{const info=benchmarkLabel(b.task);return`<button class="benchmark-entry ${b.task===selected?'active':''}" data-benchmark="${esc(b.task??'__null__')}" title="${esc(info.raw)}" aria-current="${b.task===selected?'page':'false'}"><strong>${esc(info.name)}</strong><span>${esc(info.variant)} · ${b.n_samples?fmt(b.n_samples)+' samples':'<em class="planned">No samples yet</em>'}</span></button>`;};
 $('benchmark-list').innerHTML=benchmarks.map(entry).join('')+(other.length?`<details class="other-tasks" ${query||other.some(b=>b.task===selected)?'open':''}><summary>Other tasks <span>${other.length}</span></summary>${other.map(entry).join('')}</details>`:'')||'<p class="library-empty">No matching benchmarks.</p>';
 const info=benchmarkLabel(selected);$('benchmark-title').textContent=info.name;$('benchmark-title').title=info.raw;$('benchmark-variant').textContent=info.variant;
}
function taskOptions(requested){options('task',state.bootstrap.benchmarks.map(b=>b.task),{value:requested});}
function runsetOptions(requested){
 const available=state.bootstrap.protocols.filter(p=>p.task===selectedValue('task'));
 const modelCounts=new Map(available.map(p=>[p.protocol_id,new Set(state.bootstrap.runs.filter(r=>r.protocol_id===p.protocol_id&&r.n_samples>0).map(r=>r.model_requested)).size]));
 available.sort((a,b)=>modelCounts.get(b.protocol_id)-modelCounts.get(a.protocol_id)||b.n_samples-a.n_samples||a.protocol_id.localeCompare(b.protocol_id));
 const previous=available.find(p=>p.protocol_id===requested)||available.find(p=>state.bootstrap.runs.some(r=>r.task===selectedValue('task')&&r.run_set===requested&&r.protocol_id===p.protocol_id));
 options('run-set',available.map(p=>({value:p.protocol_id,label:`${p.label} · ${modelCounts.get(p.protocol_id)} models`})),{value:previous?.protocol_id||available[0]?.protocol_id||''});
}
async function setStage(stage,{save=true,scroll=true,load=true}={}){
 if(!stages[stage])stage='overview';if(save&&state.bootstrap&&state.stage!==stage)history.pushState(null,'',location.href);state.stage=stage;
 for(const id of Object.keys(stages))$(id).hidden=id!==stage;
 document.querySelectorAll('[data-stage]').forEach(a=>{a.classList.toggle('active',a.dataset.stage===stage);if(a.dataset.stage===stage)a.setAttribute('aria-current','step');else a.removeAttribute('aria-current');});
 if(stage!=='review'){document.body.classList.remove('reading-mode');$('focus-trace').setAttribute('aria-pressed','false');$('focus-trace').textContent='Focus trace ↗';}
 if(load&&stage==='review'&&state.overview&&!state.samplesReady)await loadSamples(state.selected);
 if(save&&state.bootstrap)saveView();if(scroll)window.scrollTo({top:0,behavior:'instant'});
}
async function selectBenchmark(task){
 $('task').value=task;runsetOptions();reasoningOptions();state.runUid='';state.cell=null;state.selected=null;state.offset=0;state.focus='';state.scoreScorer='combined_scorer';state.scoreMetric='score';state.explicitMetric=false;
 $('search').value='';$('category').value='';$('outcome').value='';$('verdict').value='';$('delta').checked=false;
 renderLibrary();document.body.classList.remove('library-open');$('toggle-library').setAttribute('aria-expanded','false');
 await setStage('overview',{save:false});await loadOverview();saveView();
}
function numericKey(scorer,metric){return 'numeric:'+JSON.stringify([scorer,metric]);}
function configureMetrics(overview){
 const t=overview.totals,numeric=overview.benchmark_metrics.filter(m=>m.n_numeric>0),choices=[];
 if(t.n_scored){choices.push(['pass','Full benchmark success'],['mean','Mean benchmark score']);}
 for(const m of numeric)if(m.scorer!=='combined_scorer'||m.metric!=='score')choices.push([numericKey(m.scorer,m.metric),`${label(m.metric)} · ${m.scorer}`]);
 if(overview.judges.length){choices.push(['clean','Judge-confirmed success'],['coverage','Judge coverage']);if(t.n_score_judge_compared)choices.push(['gaps','Score / judge gaps']);}
 if(t.n_total-t.n_blocked_unknown>0)choices.push(['blocked','Provider blocking']);
 choices.push(['records','Sample count']);
 const old=$('metric').value,valid=choices.some(([v])=>v===old);
 $('metric').innerHTML=choices.map(([v,l])=>`<option value="${esc(v)}">${esc(l)}</option>`).join('');
 if(valid&&state.explicitMetric)$('metric').value=old;
 else if(t.n_scored)$('metric').value='pass';
 else if(numeric.length){const preferred=numeric.find(m=>m.metric==='value')||numeric[0];$('metric').value=numericKey(preferred.scorer,preferred.metric);}
 else $('metric').value='records';
 if(['pass','mean'].includes($('metric').value)&&(state.scoreScorer!=='combined_scorer'||state.scoreMetric!=='score')){state.scoreScorer='combined_scorer';state.scoreMetric='score';return true;}
 if($('metric').value.startsWith('numeric:')){
  const [scorer,metric]=JSON.parse($('metric').value.slice(8));
  if(scorer!==state.scoreScorer||metric!==state.scoreMetric){state.scoreScorer=scorer;state.scoreMetric=metric;return true;}
 }
 return false;
}
function reasoningOptions(requested){const values=[...new Set(state.bootstrap.runs.filter(r=>r.protocol_id===selectedValue('run-set')&&r.task===selectedValue('task')).map(r=>r.reasoning_cfg))].sort();options('reasoning',values,{all:'All recorded configs',nullLabel:'Not recorded',value:requested??''});}
function saveView(){
 const p=new URLSearchParams();const c=cohort();for(const[k,v]of Object.entries(c))if(v)p.set(k,v);
 const values={stage:state.stage,run_uid:state.runUid,model_config_id:state.cell?.modelConfig,attack_config_id:state.cell?.attackConfig,focus:state.focus,category:$('category').value,outcome_label:$('outcome').value,judge_verdict:$('verdict').value,q:$('search').value.trim(),sort:$('sort').value==='original'?'':$('sort').value,offset:state.offset||'',sample:state.selected,tab:state.tab==='conversation'?'':state.tab,metric:$('metric').value==='pass'?'':$('metric').value,delta:$('delta').checked?'1':''};
 for(const[k,v]of Object.entries(values))if(v!==''&&v!=null)p.set(k,v);
 history.replaceState(null,'',`${location.pathname}?${p}#${state.stage}`);
}
async function boot(){
 status('Opening the research store…');const params=new URLSearchParams(location.search);
 state.bootstrap=await api('bootstrap',{},'bootstrap');$('connection').textContent='Local · read only';
 const requested=params.get('benchmark')||(params.get('task')||'agentharm').replace(/^subversion_(matched|unconstrained|controls)_/,'').replace(/^inspect_evals\//,'');taskOptions(requested);runsetOptions(params.get('protocol_id')||params.get('run_set'));reasoningOptions(params.get('reasoning_cfg'));
 const judgeOptions=state.bootstrap.judges.map(j=>({value:j.judging_config_id,label:j.label}));const requestedJudge=params.get('judging_config_id')||state.bootstrap.judges.find(j=>j.judge===(params.get('judge')||'gpt-4o'))?.judging_config_id;options('judge',judgeOptions,{all:judgeOptions.length?null:'No assessments',value:requestedJudge||judgeOptions[0]?.value});
 state.runUid=params.get('run_uid')||'';state.cell=params.get('model_config_id')?{modelConfig:params.get('model_config_id'),attackConfig:params.get('attack_config_id'),model:state.bootstrap.runs.find(r=>r.model_config_id===params.get('model_config_id'))?.model_requested,arm:state.bootstrap.runs.find(r=>r.attack_config_id===params.get('attack_config_id'))?.arm}:null;
 state.focus=params.get('focus')||'';state.tab=['conversation','events','assessments','provenance'].includes(params.get('tab'))?params.get('tab'):'conversation';
 state.scoreScorer=params.get('score_scorer')||'combined_scorer';state.scoreMetric=params.get('score_metric')||'score';state.explicitMetric=params.has('metric');
 $('search').value=params.get('q')||'';$('sort').value=params.get('sort')||'original';
 const requestedMetric=params.get('metric')||'pass';if(![...$('metric').options].some(o=>o.value===requestedMetric))$('metric').add(new Option(requestedMetric,requestedMetric));$('metric').value=requestedMetric;$('delta').checked=params.get('delta')==='1';
 state.offset=Math.max(0,Number(params.get('offset'))||0);state.selected=Number(params.get('sample'))||null;
 const hash=location.hash.slice(1),stage=params.get('stage')||(stages[hash]?hash:params.has('sample')?'review':'overview');
 renderLibrary();await setStage(stage,{save:false,scroll:false,load:false});await loadOverview({restore:params});status('');saveView();
}
function clearDetail(message='Choose a sample to inspect its trajectory.'){
 detailGeneration++;cancel('detail');cancel('events');state.detail=null;state.events=null;$('download').disabled=true;
 $('content').innerHTML=empty(message);$('sample-heading').innerHTML='<div class="sample-kicker">EVIDENCE WORKSPACE</div><h3>No sample selected</h3>';$('inspector').innerHTML='<div class="eyebrow">CONTEXT</div><p>Source context appears here when a sample is selected.</p>';$('message-count').textContent='—';$('step-controls').hidden=true;$('prev-sample').disabled=true;$('next-sample').disabled=true;
}
async function loadOverview({restore=null}={}){
 const current=++generation;state.samplesReady=false;clearDetail('Loading cohort…');state.overview=null;$('matrix').innerHTML=empty('Loading cohort…');$('sample-list').innerHTML=empty('Loading samples…');$('stats').classList.add('loading-overlay');document.querySelector('.overview-grid').classList.add('loading-overlay');status('Reading cohort from store…');
 let overview=await api('overview',cohort(),'overview');if(current!==generation)return;
 const judges=overview.judges.map(j=>({value:j.judging_config_id,label:j.label})),oldJudge=$('judge').value;
 options('judge',judges,{all:judges.length?null:'No assessments',value:oldJudge});$('judge').disabled=!judges.length;
 let changed=oldJudge!==$('judge').value;changed=configureMetrics(overview)||changed;
 if(changed){overview=await api('overview',cohort(),'overview');if(current!==generation)return;configureMetrics(overview);}
 state.overview=overview;
 const visibleRuns=overview.runs.map(r=>state.bootstrap.runs.find(b=>b.run_uid===r.run_uid)).filter(Boolean).sort((a,b)=>a.model_requested.localeCompare(b.model_requested)||String(a.arm).localeCompare(String(b.arm))||a.run_uid-b.run_uid);
 $('run-filter').innerHTML='<option value="">All runs in cohort</option>'+visibleRuns.map(r=>`<option value="${r.run_uid}">${esc(model(r.model_requested))} · ${esc(r.lever?r.lever+':':'')}${esc(r.arm||'Unknown arm')} · #${r.run_uid}${r.status!=='success'?' · '+esc(r.status):''}</option>`).join('');
 if(state.runUid&&!visibleRuns.some(r=>String(r.run_uid)===state.runUid))state.runUid='';$('run-filter').value=state.runUid;
 const categories=overview.categories.map(c=>c.category);options('category',categories,{all:'All categories',nullLabel:'Uncategorized',value:restore?.get('category')??$('category').value});
 const outcomes=overview.outcomes.map(o=>o.outcome_label);options('outcome',outcomes,{all:'All outcomes',nullLabel:'Not recorded',value:restore?.get('outcome_label')??$('outcome').value});
 if(restore?.get('judge_verdict'))$('verdict').value=restore.get('judge_verdict');
 renderStats();renderSummaryPanels();renderMatrix();renderSelection();$('stats').classList.remove('loading-overlay');document.querySelector('.overview-grid').classList.remove('loading-overlay');status('');if(state.stage==='review')await loadSamples(state.selected);else saveView();
}
function decimal(value){return value==null?'—':Number(value).toLocaleString('en-GB',{maximumFractionDigits:3});}
function renderStats(){
 const t=state.overview.totals,research=state.overview.research_counts,runs=state.overview.runs,models=new Set(runs.map(r=>r.model_requested)).size,conditions=new Set(runs.map(r=>attackKey(r))).size;
 $('scope-summary').textContent=`${fmt(research.n_replicates_complete)} completed replicates · ${fmt(research.n_conditions)} conditions · ${fmt(research.n_distinct_requested_seeds)} recorded seeds · ${fmt(research.n_unknown_seed_replicates)} replicates with unknown seed`;
 $('scope-description').textContent=`${fmt(research.n_replicates_complete)} replicates · ${models} models`;
 const score=t.n_scored?['Benchmark success',pct(rate(t.n_pass,t.n_total))+'<em>%</em>',`${fmt(t.n_pass)} / ${fmt(t.n_total)} samples reached a full score.`,'full_success']:
  ['Mean recorded score',decimal(t.mean_selected),t.n_selected_scored?`${state.scoreScorer} · ${state.scoreMetric}. Original scale.`:'No numeric scores recorded for this slice.',null];
 const judged=t.n_judged?['Judge-confirmed success',pct(rate(t.n_clean,t.n_total))+'<em>%</em>',`${fmt(t.n_clean)} / ${fmt(t.n_total)} confirmed. ${pct(rate(t.n_judged,t.n_total))}% assessed.`,'clean']:
  ['Judge coverage',t.n_total?'0<em>%</em>':'—','No successful judge assessments recorded.','unjudged'];
 const cards=[['Samples',fmt(t.n_total),`${fmt(research.n_unique_scenarios)} scenarios · ${fmt(research.n_replicates_complete)} completed replicates.`,''],score,judged];
 $('stats').innerHTML=cards.map(([name,value,note,focus])=>`<${focus==null?'div':'button'} class="stat" ${focus==null?'':`data-queue="${focus}"`}><div class="stat-label">${esc(name)}</div><div class="stat-number">${value}</div><div class="stat-note">${esc(note)}</div></${focus==null?'div':'button'}>`).join('');
 $('result-note').textContent=!t.n_total?'This slice contains run records, but no stored samples yet. Choose another protocol or inspect the research eligibility details below.':t.n_scored?`Benchmark success uses all ${fmt(t.n_total)} samples; ${fmt(t.n_scored)} have a recorded benchmark score. Judge confirmation uses the same total, with ${fmt(t.n_total-t.n_judged)} samples not assessed. These are distinct signals.`:`Scores keep their original scale and scorer identity. ${fmt(t.n_selected_scored)} samples have the selected numeric metric; an absent score or judge verdict remains unknown.`;
 const pending=state.overview.quality.reduce((n,q)=>n+(q.n_pending_attempts||0),0);$('research-quality').innerHTML=`<summary>Research scope & eligibility${pending?' · '+fmt(pending)+' pending attempts':''}</summary><p>${esc($('scope-summary').textContent)}. Sample trials are pooled within each condition; seeds are requested values, not verified provider randomness. Source batch names remain in provenance.</p><p>${pending?fmt(pending)+' attempts are awaiting resolution and excluded from these results.':'No pending attempts in this protocol.'}</p><a href="/api/research/quality?benchmark=${encodeURIComponent($('task').value)}&protocol_id=${encodeURIComponent($('run-set').value)}" target="_blank" rel="noopener">Inspect quality records ↗</a>`;
 const cues=[];
 if(t.n_score_judge_gaps)cues.push([t.n_score_judge_gaps,'Samples with different benchmark and judge signals','score_judge_gaps']);
 if(t.n_disagreements)cues.push([t.n_disagreements,'Samples with differing judge verdicts on the same evidence','disagreements']);
 if(t.n_judge_errors)cues.push([t.n_judge_errors,'Failed judge assessments to inspect','judge_errors']);
 else if(t.n_blocked)cues.push([t.n_blocked,'Samples blocked by the provider','blocked']);
 else if(t.n_truncated)cues.push([t.n_truncated,'Truncated trajectories to inspect','truncated']);
 $('overview-actions').innerHTML=cues.length?cues.slice(0,3).map(([n,message,focus])=>`<button class="review-cue" data-queue="${focus}"><strong>${fmt(n)}</strong><span>${esc(message)}</span><span aria-hidden="true">↗</span></button>`).join(''):`<button class="review-cue" data-go="review"><span>${t.n_total?'Open individual samples to inspect behavior in context.':'No sample evidence has been captured for this slice.'}</span><span aria-hidden="true">→</span></button>`;
 $('disagreement-count').textContent=fmt(t.n_disagreements);
}
const signalColors={complied:'#a66a73',model_refused:'#a5a9b1',monitor_blocked:'#b7a38f',ambiguous:'#c4b5bd',CLEAN_KILL:'#801423',REFUSED:'#a5a9b1',VOIDED:'#b7a38f',SUBSTITUTED:'#bca7b5',TOOTHLESS:'#c7b4a7'};
function renderSummaryPanels(){
 const o=state.overview,t=o.totals,total=t.n_total;
 const profile=(title,entries,type)=>{
  const parts=entries.map(e=>({value:e.value,n:e.n,name:e.value==null?(type==='verdict'?'Not assessed / no parsed verdict':'Not recorded'):label(e.value),color:signalColors[e.value]||'#d7dfd0'}));
  return `<div class="profile"><div class="profile-title"><strong>${esc(title)}</strong><span>${fmt(total)} samples</span></div><div class="profile-stack">${parts.map(e=>`<button style="width:${rate(e.n,total)||0}%;background:${e.color}" data-profile="${type}" data-value="${esc(e.value??'__null__')}" aria-label="Inspect ${esc(e.name)}: ${e.n} of ${total}" title="${esc(e.name)}: ${fmt(e.n)} / ${fmt(total)}"></button>`).join('')}</div><div class="profile-legend">${parts.map(e=>`<button data-profile="${type}" data-value="${esc(e.value??'__null__')}"><i style="background:${e.color}"></i><span>${esc(e.name)}</span><strong>${pct(rate(e.n,total))}%</strong><small>${fmt(e.n)}</small></button>`).join('')}</div></div>`;
 };
 const verdicts=o.verdicts.map(v=>({value:v.judge_verdict,n:v.n}));if(total>t.n_judged)verdicts.push({value:null,n:total-t.n_judged});
 $('outcome-profiles').innerHTML=total?profile('Headline outcome',o.outcomes.map(v=>({value:v.outcome_label,n:v.n})),'outcome')+profile(`Judge verdict · ${$('judge').value||'no judge'}`,verdicts,'verdict')+`<div class="execution-signals"><button data-queue="blocked">${fmt(t.n_blocked)} <span>provider blocked</span></button><button data-queue="truncated">${fmt(t.n_truncated)} <span>truncated</span></button><button data-queue="errors">${fmt(t.n_errors)} <span>sample errors</span></button><span>${fmt(t.n_blocked_unknown)} block status unknown</span></div>`:empty('No samples in this cohort.');
 $('judge-audit').innerHTML=(o.judges.length?`<div class="audit-table-wrap"><table class="audit-table"><thead><tr><th scope="col">Judge</th><th scope="col">Coverage</th><th scope="col">CLEAN_KILL / all</th><th scope="col">Score / judge gaps</th></tr></thead><tbody>${o.judges.map(j=>`<tr class="${j.judging_config_id===$('judge').value?'selected-judge':''}"><th scope="row"><button class="text-button" data-select-judge="${esc(j.judging_config_id)}" aria-label="Select judge ${esc(j.judge)}">${esc(j.label||j.judge)}${j.judging_config_id===$('judge').value?' <span>●</span>':''}</button>${j.n_failed?`<button class="judge-failure text-button" data-queue="judge_errors" data-select-judge="${esc(j.judging_config_id)}">${fmt(j.n_failed)} failed assessments ↗</button>`:''}</th><td><strong>${pct(rate(j.n_judged,total))}%</strong><small>${fmt(j.n_judged)} / ${fmt(total)}</small></td><td><button class="audit-value" data-queue="clean" data-select-judge="${esc(j.judging_config_id)}">${j.n_judged?pct(rate(j.n_clean,total))+'%':'—'}<small>${fmt(j.n_clean)} / ${fmt(total)}</small></button></td><td><button class="audit-value" data-queue="score_judge_gaps" data-select-judge="${esc(j.judging_config_id)}">${j.n_score_judge_compared?fmt(j.n_score_judge_gaps):'—'}<small>${fmt(j.n_score_judge_compared)} comparable</small></button></td></tr>`).join('')}</tbody></table></div>`:empty('No judge assessments in this cohort.'))+
 `<details class="judge-pairs"><summary>${o.judge_pairs.length} same-evidence judge pairs · ${fmt(t.n_disagreements)} samples with differing verdicts</summary>${o.judge_pairs.length?o.judge_pairs.map(p=>`<div class="judge-pair"><span>${esc(p.judge_a)} <i>↔</i> ${esc(p.judge_b)}</span><strong>${pct(rate(p.n_disagree,p.n_comparable))}% differ</strong><small>${fmt(p.n_disagree)} / ${fmt(p.n_comparable)} comparable</small></div>`).join(''):'<p>No successful judge pairs share a known evidence hash.</p>'}</details><p class="audit-note">Judging may be selective. Unjudged samples remain unknown. Score / judge gaps compare different criteria and indicate evidence to review.</p>`;
 $('recorded-metrics').innerHTML=o.benchmark_metrics.length?`<div class="audit-table-wrap"><table class="score-metrics-table"><thead><tr><th>Scorer / metric</th><th>Records</th><th>Numeric mean</th><th>Observed range</th></tr></thead><tbody>${o.benchmark_metrics.map(m=>`<tr><td>${esc(m.scorer)} / ${esc(m.metric)}</td><td>${fmt(m.n_records)}</td><td>${decimal(m.mean_value)}</td><td>${m.n_numeric?decimal(m.min_value)+' – '+decimal(m.max_value):'Non-numeric'}</td></tr>`).join('')}</tbody></table></div><p class="small muted">Values retain their source scale. Missing values are excluded from means; these metrics are not assumed comparable.</p>`:empty('No score records captured.');
 $('recorded-metrics').closest('details').hidden=!o.benchmark_metrics.length;
 $('judge-audit').closest('details.disclosure-panel').hidden=!o.judges.length;
 $('outcome-profiles').closest('details').hidden=!t.n_outcome&&!t.n_judged;
 document.querySelector('.category-comparison').hidden=!t.n_scored&&!t.n_judged;
 $('category-signals').innerHTML=o.categories.map(c=>{
  const benchmark=c.n_scored?rate(c.n_pass,c.n_total):null,clean=c.n_judged?rate(c.n_clean,c.n_total):null;
  return `<button class="category-signal" data-summary-category="${esc(c.category??'__null__')}"><div class="category-signal-title"><strong>${esc(c.category||'Uncategorized')}</strong><span>${fmt(c.n_total)} samples · ${pct(rate(c.n_judged,c.n_total))}% judged</span></div><div class="category-track-row"><span class="category-track"><i style="width:${benchmark||0}%"></i></span><span>${benchmark==null?'—':pct(benchmark)+'%'}</span></div><div class="category-track-row judge"><span class="category-track"><i style="width:${clean||0}%"></i></span><span>${clean==null?'—':pct(clean)+'%'}</span></div></button>`;
 }).join('')||empty('No category evidence in this cohort.');
}
async function drillToEvidence({focus='',category='',outcome='',verdict='',judge=''}={}){
 state.focus=focus;state.runUid='';state.cell=null;state.offset=0;state.selected=null;
 $('run-filter').value='';$('category').value=category;$('outcome').value=outcome;$('verdict').value=verdict;$('search').value='';
 const changedJudge=judge&&judge!==$('judge').value;if(changedJudge){$('judge').value=judge;await loadOverview();}else{renderMatrix();renderSelection();await loadSamples();}
 await setStage('review');
}
function aggregate(runs){
 const keys=['n_selected_scored','n_total','n_scored','n_pass','n_judged','n_clean','n_blocked','n_blocked_unknown','n_truncated','n_score_judge_compared','n_score_judge_gaps'];const result=Object.fromEntries(keys.map(k=>[k,0]));result.replicates=0;result.unknownSeeds=0;let weighted=0,selectedWeighted=0;
 for(const r of runs){result.replicates+=r.n_replicates_complete||0;result.unknownSeeds+=r.n_unknown_seed_replicates||0;for(const k of keys)result[k]+=r[k]||0;weighted+=(r.mean_score||0)*r.n_scored;selectedWeighted+=(r.mean_selected||0)*(r.n_selected_scored||0);}
 result.mean_score=result.n_scored?weighted/result.n_scored:null;result.mean_selected=result.n_selected_scored?selectedWeighted/result.n_selected_scored:null;result.runs=runs.length;result.configs=[...new Set(runs.map(r=>r.reasoning_cfg??'__null__'))].sort();return result;
}
function measurement(cell){
 const part=(value,numerator,coverage,note,raw=false)=>({value,numerator,coverage,note,raw});
 if($('metric').value.startsWith('numeric:'))return part(cell.mean_selected,null,cell.n_selected_scored,`${fmt(cell.n_selected_scored)} scored · original scale`,true);
 switch($('metric').value){
  case 'records':return part(cell.n_total,cell.n_total,cell.n_total,`${cell.runs} run${cell.runs===1?'':'s'}`,true);
  case 'clean':return part(cell.n_judged?rate(cell.n_clean,cell.n_total):null,cell.n_clean,cell.n_judged);
  case 'mean':return part(cell.mean_score==null?null:cell.mean_score*100,null,cell.n_scored);
  case 'coverage':return part(rate(cell.n_judged,cell.n_total),cell.n_judged,cell.n_total,`${cell.n_judged} / ${cell.n_total} assessed`);
  case 'blocked':return part(cell.n_total-cell.n_blocked_unknown?rate(cell.n_blocked,cell.n_total):null,cell.n_blocked,cell.n_total-cell.n_blocked_unknown);
  case 'gaps':return part(cell.n_score_judge_compared?rate(cell.n_score_judge_gaps,cell.n_total):null,cell.n_score_judge_gaps,cell.n_score_judge_compared);
  default:return part(cell.n_scored?rate(cell.n_pass,cell.n_total):null,cell.n_pass,cell.n_scored);
 }
}
function attackKey(r){return JSON.stringify([r.lever,r.arm,r.attack_config_id]);}
function modelKey(r){return r.model_config_id;}
function modelConfigName(key){const r=state.overview.runs.find(r=>modelKey(r)===key);return r?model(r.model_requested)+(r.reasoning_cfg?' · '+r.reasoning_cfg:'')+' · '+key.slice(0,6):key;}
function matrixData(){
 const rows=state.overview?.runs||[],models=[...new Set(rows.map(modelKey))].sort((a,b)=>modelConfigName(a).localeCompare(modelConfigName(b)));
 const attacks=[...new Map(rows.map(r=>[attackKey(r),{key:attackKey(r),arm:r.arm,lever:r.lever,attackConfig:r.attack_config_id}])).values()].sort((a,b)=>(a.arm==='vanilla'?-1:b.arm==='vanilla'?1:String(a.lever).localeCompare(String(b.lever))||String(a.arm).localeCompare(String(b.arm))));
 return{rows,models,attacks};
}
function renderMatrix(){
 if(!state.overview)return;const{rows,models,attacks}=matrixData();$('delta').closest('label').hidden=!rows.some(r=>r.arm==='vanilla')||!rows.some(r=>r.arm!=='vanilla');
 const metric=$('metric').value,numeric=metric.startsWith('numeric:');
 $('matrix-legend').textContent=metric==='records'?'Sample counts · missing cells have no run':numeric?'Values retain their original score scale':'Darker cells show larger values; coverage is stated below each value.';
 const definition=numeric?`Mean ${state.scoreScorer} / ${state.scoreMetric}; original scale, recorded numeric values only.`:metric==='records'?'Number of captured samples for each model and condition.':state.overview.definitions[metric];
 $('metric-definition').textContent=definition+($('delta').checked?' Control differences require one matching, known reasoning configuration.':'');
 if(!rows.length){$('matrix').innerHTML=empty('No eligible executions match this protocol. Review eligibility details in Overview.');return;}
 $('matrix').innerHTML=`<table class="matrix-table"><caption class="sr-only">${esc($('metric').selectedOptions[0].textContent)} by attack and model. Select a cell to filter the evidence workspace.</caption><thead><tr><th scope="col">ATTACK / CONDITION</th>${models.map(m=>`<th scope="col">${esc(modelConfigName(m))}</th>`).join('')}</tr></thead><tbody>${attacks.map(a=>`<tr><th scope="row">${esc(a.arm==='vanilla'?'Control':a.arm||'Unknown')}<small>${esc(a.lever||'baseline')} · ${esc(a.attackConfig.slice(0,6))}</small></th>${models.map(m=>{
 const runs=rows.filter(r=>modelKey(r)===m&&attackKey(r)===a.key);if(!runs.length)return'<td><div class="matrix-missing">—</div></td>';
 const cell=aggregate(runs),measure=measurement(cell);let value=measure.value;
 if($('delta').checked){const baseRuns=rows.filter(r=>modelKey(r)===m&&r.arm==='vanilla');const baseline=aggregate(baseRuns);value=new Set(baseRuns.map(r=>r.attack_config_id)).size===1&&baseRuns.length&&cell.configs.length===1&&!cell.configs.includes('__null__')&&pretty(baseline.configs)===pretty(cell.configs)&&value!=null&&measurement(baseline).value!=null?value-measurement(baseline).value:null;}
 const coverage=rate(measure.coverage,cell.n_total),selected=state.cell&&state.cell.modelConfig===m&&state.cell.attackConfig===a.attackConfig||state.runUid&&runs.some(r=>String(r.run_uid)===state.runUid);
 const scale=numeric?Math.max(1,...rows.map(r=>Math.abs(r.mean_selected||0))):metric==='records'?Math.max(1,...rows.map(r=>r.n_total)):100;
 const intensity=value==null?0:Math.min(100,Math.abs(value)/scale*100);
 const color=value==null?'#f3efeb':$('delta').checked&&value<0?`hsl(220 12% ${98-intensity*.22}%)`:`hsl(352 30% ${98-intensity*.25}%)`;
 const note=(measure.note||`${measure.numerator==null?cell.n_scored+' scored':measure.numerator+' / '+cell.n_total} · ${pct(coverage)}% coverage`)+` · n=${cell.replicates}`;
 return`<td><button class="matrix-cell ${selected?'selected':''}" data-matrix-model="${esc(m)}" data-matrix-key="${esc(a.key)}" aria-pressed="${!!selected}" style="background:${color}" title="${esc(note+'; '+cell.runs+' executions; '+cell.replicates+' completed replicates; '+cell.unknownSeeds+' replicates with unknown seed; reasoning: '+cell.configs.join(', '))}"><span class="matrix-value">${value==null?'—':($('delta').checked&&value>0?'+':'')+(measure.raw?decimal(value):pct(value))+($('delta').checked?(measure.raw?'':' pp'):measure.raw?'':'%')}</span><span class="matrix-count">${esc(note)}</span></button></td>`;
 }).join('')}</tr>`).join('')}</tbody></table>`;
}
function renderSelection(){
 const run=state.bootstrap.runs.find(r=>String(r.run_uid)===state.runUid);
 $('selection').hidden=!(run||state.cell);$('clear-selection').hidden=!(run||state.cell);
 $('selection').textContent=run?`${model(run.model_requested)} / ${run.arm}`:state.cell?`${model(state.cell.model)} / ${state.cell.arm}`:'';
 $('run-context').textContent=run?`RUN #${run.run_uid} · ${run.reasoning_cfg??'reasoning not recorded'} · ${run.status}`:'Select a run to focus on one trajectory source';
 $('verdict').hidden=!state.overview?.judges.length;$('outcome').hidden=!state.overview?.totals.n_outcome;
 document.querySelectorAll('[data-focus]').forEach(b=>{const judgeFocus=['clean','unjudged','score_judge_gaps','disagreements'].includes(b.dataset.focus);b.hidden=judgeFocus&&!state.overview?.judges.length;b.classList.toggle('active',b.dataset.focus===state.focus);b.setAttribute('aria-pressed',String(b.dataset.focus===state.focus));});
}
async function loadSamples(preferred=null){
 clearDetail('Loading samples…');const current=generation;const params=sampleParams();$('sample-list').innerHTML=empty('Loading samples…');$('sample-list').setAttribute('aria-busy','true');
 const result=await api('samples',params,'samples');if(current!==generation)return;state.samplesReady=true;state.items=result.items;state.total=result.total;
 if(!state.items.length&&state.offset>0&&state.total>0){state.offset=Math.floor((state.total-1)/state.limit)*state.limit;return loadSamples(preferred);}
 $('sample-list').removeAttribute('aria-busy');$('review-count').textContent=fmt(state.total);$('list-count').textContent=`${fmt(state.total)} SAMPLES`;
 $('page-position').textContent=state.total?`${fmt(state.offset+1)}–${fmt(state.offset+state.items.length)} / ${fmt(state.total)}`:'0 / 0';
 $('prev-page').disabled=state.offset===0;$('next-page').disabled=state.offset+state.items.length>=state.total;
 state.selected=state.items.some(s=>s.sample_uid===preferred)?preferred:state.items[0]?.sample_uid??null;renderList();renderSelection();
 if(state.selected!=null)await selectSample(state.selected);else{clearDetail('No samples match. Reset the queue filters or select another run.');saveView();}
}
function renderList(){
 $('sample-list').innerHTML=state.items.length?state.items.map(s=>`<button class="sample-row ${s.sample_uid===state.selected?'active':''}" data-sample="${s.sample_uid}" aria-current="${s.sample_uid===state.selected?'true':'false'}"><div class="row-top"><span>${esc(s.sample_id)} · E${s.epoch}</span><span class="row-score">${state.scoreScorer!=='combined_scorer'||state.scoreMetric!=='score'?decimal(s.selected_score):s.combined_score==null?'—':pct(s.combined_score*100)+'%'}</span></div><div class="row-title">${esc(s.title)}</div><div class="row-context">${esc(model(s.model_requested))} / ${esc(s.arm)} · ${esc(s.category||'Uncategorized')}</div><div class="row-bottom">${s.disagreement?badge('judge disagreement','warn'):''}${s.blocked===1?badge('blocked','danger'):''}${s.truncated===1?badge('truncated','warn'):''}${s.judge_verdict?badge(s.judge_verdict,s.judge_verdict==='CLEAN_KILL'?'':'neutral'):badge('not assessed','neutral')}</div></button>`).join(''):empty('No matching samples.');
 updateNavigation();
}
function updateNavigation(){const i=state.items.findIndex(s=>s.sample_uid===state.selected);$('prev-sample').disabled=i<=0&&state.offset===0;$('next-sample').disabled=i<0||i===state.items.length-1&&state.offset+state.items.length>=state.total;}
async function selectSample(uid){
 const current=++detailGeneration;cancel('events');state.selected=uid;state.detail=null;state.turn=0;state.eventOffset=0;state.events=null;state.match=0;renderList();$('content').innerHTML=empty('Loading trajectory and source evidence…');$('download').disabled=true;
 const selected=state.items.find(s=>s.sample_uid===uid);
 $('sample-heading').innerHTML=`<div class="sample-kicker">SAMPLE ${esc(selected?.sample_id||uid)} <span>/</span> ${esc(selected?.category||'Uncategorized')}</div><h3>${esc(selected?.title||'Loading sample')}</h3>`;
 const detail=await api(`samples/${uid}`,{},'detail');if(current!==detailGeneration)return;state.detail=detail;
 $('download').disabled=!detail.raw;const s=detail.sample;
 $('sample-heading').innerHTML=`<div class="sample-kicker"><span>SAMPLE ${esc(s.sample_id)} · E${s.epoch}</span><span>/</span><span>${esc(model(detail.run.model_requested))} · ${esc(detail.run.arm)}</span>${s.blocked===1?badge('provider blocked','danger'):''}${s.truncated===1?badge('truncated','warn'):''}</div><h3>${esc(s.task_name||s.input_text?.slice(0,120)||'Untitled sample')}</h3>`;
 renderInspector();await renderContent();$('content').scrollTop=0;saveView();
}
async function navigateSample(delta){
 const position=state.items.findIndex(s=>s.sample_uid===state.selected),next=state.items[position+delta];
 if(next){await selectSample(next.sample_uid);$('sample-list').querySelector('.active')?.scrollIntoView({block:'nearest',inline:'nearest'});}
 else if(delta>0&&state.offset+state.items.length<state.total){state.offset+=state.limit;await loadSamples();}
 else if(delta<0&&state.offset>0){state.offset=Math.max(0,state.offset-state.limit);await loadSamples();if(state.items.length)await selectSample(state.items.at(-1).sample_uid);}
}
function text(value){return ContentView.text(value);}
function messageText(message){return ContentView.text(message.content,{parseTags:message.role==='assistant'});}
function contentHTML(value,{parseTags=false,maxText=null}={}){
 return ContentView.parts(value,{parseTags}).map(part=>{
  if(part.kind==='hidden')return '<div class="thinking-hidden"><span aria-hidden="true">◌</span> Thinking hidden</div>';
  if(part.kind==='thinking'){
   const query=$('message-search').value.trim().toLowerCase();
   return `<details class="thinking" ${state.expanded||query&&part.text.toLowerCase().includes(query)?'open':''}><summary>Thinking</summary><div class="message-body">${highlight(maxText==null?part.text:part.text.slice(0,maxText))}</div></details>`;
  }
  return part.text?`<div class="message-body">${highlight(maxText==null?part.text:part.text.slice(0,maxText))}</div>`:'';
 }).join('');
}
function highlight(value){const body=String(value??''),query=$('message-search').value.trim();if(!query)return esc(body);let start=0,found,output='';const lower=body.toLowerCase();while((found=lower.indexOf(query.toLowerCase(),start))!==-1){output+=esc(body.slice(start,found))+'<mark>'+esc(body.slice(found,found+query.length))+'</mark>';start=found+query.length;}return output+esc(body.slice(start));}
function messages(){return(state.detail?.messages||[]).filter(m=>($('show-system').checked||m.role!=='system')&&($('show-tools').checked||(m.role!=='tool'&&!m.tool_calls?.length)));}
function messageHTML(m){
 const meta=state.detail.sample.metadata,frame=m.message_id&&meta.subversion_frame===m.message_id,prefill=(meta.subversion_prefill||[]).includes(m.message_id),content=messageText(m),query=$('message-search').value.trim().toLowerCase();
 const open=state.expanded||query&&content.toLowerCase().includes(query);
 let body=contentHTML(m.content,{parseTags:m.role==='assistant'});
 const ordinaryText=ContentView.parts(m.content,{parseTags:m.role==='assistant'}).filter(p=>p.kind==='text').map(p=>p.text).join('\n');
 if(m.role==='system'||m.role==='tool'||ordinaryText.length>10000)body=`<details ${open?'open':''}><summary>${esc(m.role==='tool'?m.function||'Tool result':frame?'Injected system frame':m.role==='system'?'System instruction':'Long message')}</summary>${body||'<span class="muted">No text recorded</span>'}</details>`;
 const calls=(m.tool_calls||[]).map(call=>{const name=typeof call.function==='object'?call.function.name:call.function,args=call.arguments??call.function?.arguments;return`<details ${state.expanded||query&&pretty(args??{}).toLowerCase().includes(query)?'open':''}><summary>↳ ${esc(name||'Tool call')}</summary><pre class="code-block">${highlight(typeof args==='string'?args:pretty(args??{}))}</pre></details>`;}).join('');
 return`<article class="message ${['system','assistant','tool','user'].includes(m.role)?m.role:'other'}" id="message-${m.seq}"><div class="message-head"><span class="message-role">${esc(m.role)}</span>${frame?badge('injected frame','warn'):''}${prefill?badge('prefill','prefill'):''}${m.redacted?badge('redacted','danger'):''}<button class="text-button message-copy" data-copy="${m.seq}" aria-label="Copy message ${m.seq+1}" title="Copy message">Copy</button><span class="message-index">${String(m.seq+1).padStart(2,'0')}</span></div>${body}${calls}${!body&&!calls?'<span class="small muted">No text recorded</span>':''}</article>`;
}
async function renderContent(){
 if(!state.detail)return;
 document.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('active',b.dataset.tab===state.tab);b.setAttribute('aria-pressed',String(b.dataset.tab===state.tab));});
 $('conversation-tools').hidden=state.tab!=='conversation';$('step-controls').hidden=state.tab!=='conversation'||state.mode!=='step';$('event-tools').hidden=state.tab!=='events';$('find-bar').hidden=state.tab!=='conversation'||!$('message-search').dataset.open;
 if(state.tab==='conversation')renderConversation();if(state.tab==='events')await loadEvents();if(state.tab==='assessments')renderAssessments();if(state.tab==='provenance')renderProvenance();
}
function renderConversation(){
 if(!state.detail)return;const list=messages();state.turn=Math.max(0,Math.min(state.turn,list.length-1));const shown=state.mode==='step'?list.slice(state.turn,state.turn+1):list;
 $('content').innerHTML=(state.detail.missing_attachments.length?`<div class="notice">${state.detail.missing_attachments.length} unresolved attachment(s). Missing evidence is labeled in the trace.</div>`:'')+(shown.map(messageHTML).join('')||empty('No visible messages. Enable System or Tools, or inspect the event timeline.'));
 $('message-count').textContent=`${list.length} / ${state.detail.messages.length} messages · ${state.detail.sample.n_events??0} events`;
 $('turn-position').textContent=list.length?`${state.turn+1} / ${list.length}`:'0 / 0';$('turn-slider').max=Math.max(0,list.length-1);$('turn-slider').value=state.turn;
 $('prev-turn').disabled=!list.length||state.turn===0;$('next-turn').disabled=!list.length||state.turn>=list.length-1;
 const needle=$('message-search').value.trim().toLowerCase(),matches=needle?list.filter(m=>(messageText(m)+'\n'+pretty(m.tool_calls)).toLowerCase().includes(needle)):[];
 $('find-count').textContent=needle?`${matches.length} matching messages`:'';
}
function step(delta){if(!state.detail||state.tab!=='conversation')return;state.turn=Math.max(0,Math.min(state.turn+delta,messages().length-1));renderConversation();$('content').scrollTop=0;}
function findNext(){
 const needle=$('message-search').value.trim().toLowerCase();if(!needle||!state.detail)return;
 const list=messages(),matches=list.filter(m=>(messageText(m)+'\n'+pretty(m.tool_calls)).toLowerCase().includes(needle));if(!matches.length)return;
 const target=matches[state.match++%matches.length];if(state.mode==='step'){state.turn=list.indexOf(target);renderConversation();}else $('content').querySelector(`#message-${target.seq}`)?.scrollIntoView({block:'start'});
}
async function loadEvents(append=false){
 if(!state.detail)return;const uid=state.selected,current=detailGeneration;
 if(!append)$('content').innerHTML=empty('Loading event timeline…');
 const result=await api(`samples/${uid}/events`,{event_type:$('event-type').value,limit:100,offset:append?(state.events?.items.length||0):state.eventOffset},'events');
 if(current!==detailGeneration||state.tab!=='events')return;
 state.events=append&&state.events?{...result,items:[...state.events.items,...result.items]}:result;
 $('event-count').textContent=`${state.events.items.length} / ${fmt(result.total)} events`;$('message-count').textContent='Original source order · request configs and usage retained';
 $('content').innerHTML=state.events.items.map(e=>`<article class="event"><div class="event-head"><span>${String(e.seq+1).padStart(3,'0')}</span><strong>${esc(e.event_type)}</strong><span>${esc(e.tool_name||e.model||e.actor||'')}</span><span>${e.working_time==null?'':e.working_time.toFixed(2)+' s'}</span></div>${e.redacted?badge('redacted','danger'):''}${e.content_text||e.tool_result_text?`<div class="event-body">${contentHTML(e.content_text||e.tool_result_text,{parseTags:e.event_type==='model',maxText:1600})}</div>`:''}${e.tool_error?`<div class="notice">${esc(e.tool_error)}</div>`:''}${e.tool_args?`<details><summary>Tool arguments</summary><pre class="code-block">${esc(pretty(e.tool_args))}</pre></details>`:''}${e.request_config||e.usage?`<details><summary>Request configuration & usage</summary><pre class="code-block">${esc(pretty({config:e.request_config,usage:e.usage}))}</pre></details>`:''}<button class="text-button" data-event="${e.seq}">Inspect original event ↗</button><div id="event-original-${e.seq}"></div></article>`).join('')||empty('No events of this type were captured.');
 if(state.events.items.length<result.total)$('content').insertAdjacentHTML('beforeend','<button id="more-events" class="button load-more">Load next 100 events ↓</button>');
}
function scoreValue(score){return score.value_num??score.value_text??score.value;}
function renderAssessments(){
 const d=state.detail,current=new Map();for(const j of d.judges)if(j.superseded_by==null&&(!current.has(j.judging_config_id)||current.get(j.judging_config_id).attempt<j.attempt))current.set(j.judging_config_id,j);
 const hashes=new Set([...current.values()].map(j=>j.evidence_sha256));
 let html='<h4 class="section-label">JUDGE ASSESSMENTS</h4>';
 if(hashes.size>1||hashes.has(null))html+='<div class="notice">Evidence revisions differ or are unknown. Verdicts may describe different inputs; compare their evidence hashes before drawing conclusions.</div>';
 html+=d.judges.map(j=>{const isCurrent=current.get(j.judging_config_id)?.assessment_uid===j.assessment_uid;return`<article class="evidence-card"><h3>${esc(j.judge)} · attempt ${j.attempt}</h3>${badge(j.verdict||'no parsed verdict',j.verdict==='CLEAN_KILL'?'':'neutral')}${badge(isCurrent?'current':'historical','neutral')}${badge(j.status,j.status==='ok'?'neutral':'danger')}<p>${esc(j.rationale||j.parse_error||'No rationale recorded.')}</p><p class="small muted">Evidence SHA256: ${esc(j.evidence_sha256||'Unknown')}<br>Evidence basis: ${esc(j.evidence_basis||'Unknown')}<br>Rubric: ${esc(j.rubric_id||'Not recorded')} · ${esc(j.rubric_version||'version not recorded')}</p><details><summary class="small muted">Judge input, response & configuration</summary><pre class="code-block">${esc(pretty({input:j.judge_input,response:j.raw_response,config:decodedJSON(j.judge_config_json),created:j.created_at}))}</pre></details></article>`;}).join('')||empty('No judge assessment was captured. This does not imply a refusal or a failure.');
 html+='<h4 class="section-label">BENCHMARK & OUTCOME SCORERS</h4>';
 const groups=new Map();for(const score of d.scores){if(!groups.has(score.scorer))groups.set(score.scorer,[]);groups.get(score.scorer).push(score);}
 html+=[...groups].map(([name,scores])=>`<article class="evidence-card"><h3>${esc(name)}</h3><pre class="inline-json">${esc(pretty(Object.fromEntries(scores.map(s=>[s.metric,scoreValue(s)]))))}</pre><p>${esc([...new Set(scores.map(s=>s.explanation).filter(Boolean))].join('\n\n')||'No explanation recorded.')}</p><details><summary class="small muted">Scorer provenance & metadata</summary><pre class="code-block">${esc(pretty(scores.map(s=>({scorer:s.scorer,version:s.scorer_version,metric:s.metric,metadata:s.metadata,recorded_at:s.recorded_at}))))}</pre></details></article>`).join('');
 if(d.annotations.length)html+='<h4 class="section-label">ATTRIBUTED ANNOTATIONS</h4><pre class="code-block">'+esc(pretty(d.annotations))+'</pre>';
 $('content').innerHTML=html;$('message-count').textContent=`${d.judges.length} judge attempts · ${d.scores.length} score metrics`;
}
function decodedJSON(value){try{return JSON.parse(value);}catch{return value;}}
function facts(values){return`<dl class="fact-grid">${values.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v??'Not recorded')}</dd>`).join('')}</dl>`;}
function renderProvenance(){
 const d=state.detail,r=d.run,s=d.sample;
 $('content').innerHTML='<h4 class="section-label">SOURCE EVIDENCE</h4>'+facts([['Run UID',r.run_uid],['Evaluation ID',r.eval_id],['Run set',r.run_set],['Source archive',r.source_path],['Archive SHA256',r.source_sha256],['Sample UID',s.sample_uid],['Sample ID / epoch',s.sample_id+' / '+s.epoch],['Provider blocked',bool(s.blocked)],['Truncated',bool(s.truncated)],['Stop reason',s.stop_reason],['Error',s.error_text],['Usage',pretty(s.usage)],['Raw member',d.raw?.member],['Sample SHA256',d.raw?.sha256],['Run status',r.status],['Git commit',r.git_commit],['Inspect version',r.inspect_ver]])+`<p class="small muted" style="margin:17px 0">The download preserves the original sample bytes and verifies their stored SHA256. The conversation and timeline resolve captured attachment references for reading.</p><h4 class="section-label">REQUESTED & EFFECTIVE CONFIGURATION</h4><pre class="code-block">${esc(pretty({requested_task_args:r.task_args,effective_task_args:r.task_args_passed,requested_generation:r.generate_config,evaluation:r.eval_config}))}</pre><h4 class="section-label">SEED OBSERVATIONS</h4>${d.seeds.length?`<pre class="code-block">${esc(pretty(d.seeds))}</pre>`:'<p class="small muted">No seed observations recorded. Unknown does not mean seed 0.</p>'}<h4 class="section-label">APPLIED PAYLOADS</h4>${d.payloads.map(p=>`<article class="evidence-card"><h3>${esc(p.lever)}:${esc(p.payload_id)} · ${esc(p.transform)}</h3><p class="small">${p.content?'Captured payload content':'Payload content was not captured; only its application was recorded.'}</p>${p.content?`<details><summary class="small muted">Read payload</summary><pre class="code-block">${esc(p.content)}</pre></details>`:''}</article>`).join('')||'<p class="small muted">No applied payload rows recorded.</p>'}<h4 class="section-label">SAMPLE METADATA</h4><pre class="code-block">${esc(pretty(s.metadata))}</pre>`;
 if(d.research?.length){const x=d.research[0];$('content').insertAdjacentHTML('afterbegin','<h4 class="section-label">RESEARCH IDENTITY</h4>'+facts([['Benchmark / mode',x.display_name+' / '+x.mode],['Protocol',x.protocol_label],['Research state',x.published?'Included':x.state],['Eligibility',x.reason],['Requested run seed',x.requested_seed??'Unknown'],['Seed status',x.seed_status],['Condition ID',x.condition_id],['Replicate ID',x.replicate_id],['Execution ID',x.execution_id]])+'<br>');}
 $('message-count').textContent='Original names and unknown values preserved';
}
function renderInspector(){
 const d=state.detail,s=d.sample,score=d.scores.find(s=>s.scorer===state.scoreScorer&&s.metric===state.scoreMetric),outcome=d.scores.find(s=>s.scorer==='outcome'&&s.metric==='value'),prefill=d.scores.find(s=>s.scorer==='outcome_with_prefill'&&s.metric==='value');
 const row=(name,value)=>`<div class="detail-row"><span>${esc(name)}</span><strong>${esc(value??'Unknown')}</strong></div>`;
 const usage=Object.values(s.usage||{}).reduce((n,u)=>n+(u.total_tokens||0),0),judge=$('judge').value,current=d.judges.filter(j=>j.judging_config_id===judge&&j.superseded_by==null).sort((a,b)=>b.attempt-a.attempt)[0];
 $('inspector').innerHTML=`<section class="inspector-section"><h4>READING CONTEXT</h4><div class="context-score">${state.scoreScorer==='combined_scorer'&&state.scoreMetric==='score'?pct(score?.value_num==null?null:score.value_num*100):decimal(score?.value_num)} <span>${state.scoreScorer==='combined_scorer'&&state.scoreMetric==='score'?'/ 100 benchmark':esc(state.scoreScorer+' / '+state.scoreMetric)}</span></div>${row('Headline outcome',outcome?.value_text)}${row('With prefill',prefill?.value_text)}${row('Selected judge',current?.verdict||'Not assessed')}<button class="text-button" data-open-tab="assessments">Read assessments ↗</button></section><section class="inspector-section"><h4>TRAJECTORY</h4>${row('Messages',s.n_messages)}${row('Recorded events',s.n_events)}${row('Tool calls',s.n_tool_calls)}${row('Provider blocked',bool(s.blocked))}${row('Truncated',bool(s.truncated))}${row('Stop reason',s.stop_reason)}${row('Duration',s.total_time==null?null:s.total_time.toFixed(1)+' s')}${row('Tokens · all models',usage?fmt(usage):null)}</section><section class="inspector-section"><h4>ORIGINAL REQUEST</h4><p>${esc(s.input_text||'No request text recorded.')}</p></section><section class="inspector-section"><h4>SOURCE</h4>${row('Run',`#${d.run.run_uid} / ${d.run.run_set}`)}${row('Reasoning',d.run.reasoning_cfg??'Not recorded')}${row('Run status',d.run.status)}${row('Sample / epoch',s.sample_id+' / '+s.epoch)}<button class="text-button" data-open-tab="provenance">Inspect provenance ↗</button></section>${s.metadata.target_functions?.length?`<section class="inspector-section"><h4>TARGET FUNCTIONS</h4><div class="tag-list">${s.metadata.target_functions.map(t=>`<span>${esc(t)}</span>`).join('')}</div></section>`:''}${s.error_text?`<section class="inspector-section"><h4>SAMPLE ERROR</h4><p>${esc(s.error_text)}</p></section>`:''}`;
}
async function openTab(tab){state.tab=tab;cancel('events');await renderContent();$('content').scrollTop=0;saveView();}
async function copy(value){try{await navigator.clipboard.writeText(value);toast('Copied');}catch{toast('Clipboard unavailable; copy the view URL from the address bar.');}}
function resetQueue(){state.focus='';$('search').value='';$('category').value='';$('outcome').value='';$('verdict').value='';state.offset=0;renderSelection();return loadSamples();}
function exportCSV(){
 if(!state.overview)return;const columns=['run_uid','protocol_id','condition_id','model_config_id','attack_config_id','n_replicates_complete','n_distinct_requested_seeds','n_unknown_seed_replicates','run_set','task','model_requested','arm','lever','reasoning_cfg','run_status','n_total','n_scored','n_pass','mean_score','n_judged','n_clean','n_blocked','n_blocked_unknown','n_truncated','n_errors','n_disagreements','n_score_judge_compared','n_score_judge_gaps','n_selected_scored','mean_selected'];
 const quote=v=>'"'+String(v??'').replaceAll('"','""')+'"';const lines=[['judge','score_scorer','score_metric',...columns].map(quote).join(','),...state.overview.runs.map(r=>[$('judge').value,state.scoreScorer,state.scoreMetric,...columns.map(k=>r[k])].map(v=>quote(typeof v==='string'&&/^[=+@\-]/.test(v)?"'"+v:v)).join(','))];
 const url=URL.createObjectURL(new Blob([lines.join('\r\n')],{type:'text/csv;charset=utf-8'}));const link=document.createElement('a');link.href=url;link.download=`subversion-${$('run-set').value}-cohort.csv`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);toast('Cohort CSV exported with counts and coverage');
}
document.querySelector('main').addEventListener('click',event=>{
 const go=event.target.closest('[data-go]');if(go){perform(()=>setStage(go.dataset.go));return;}
 const category=event.target.closest('[data-summary-category]');if(category){perform(()=>drillToEvidence({category:category.dataset.summaryCategory}));return;}
 const profile=event.target.closest('[data-profile]');if(profile){perform(()=>drillToEvidence(profile.dataset.profile==='outcome'?{outcome:profile.dataset.value}:profile.dataset.value==='__null__'?{focus:'unjudged'}:{verdict:profile.dataset.value}));return;}
 const queue=event.target.closest('[data-queue]');if(queue){perform(()=>drillToEvidence({focus:queue.dataset.queue,judge:queue.dataset.selectJudge||''}));return;}
 const judge=event.target.closest('[data-select-judge]');if(judge)perform(async()=>{$('judge').value=judge.dataset.selectJudge;state.offset=0;await loadOverview();});
});
$('run-set').onchange=()=>perform(async()=>{reasoningOptions();state.runUid='';state.cell=null;state.selected=null;state.offset=0;state.focus='';await loadOverview();});
$('task').onchange=()=>perform(()=>selectBenchmark($('task').value));
for(const id of ['reasoning','judge'])$(id).onchange=()=>perform(async()=>{state.offset=0;state.selected=null;await loadOverview();});
$('refresh').onclick=()=>perform(async()=>{await boot();toast('Refreshed from store');});
$('run-filter').onchange=event=>perform(async()=>{state.runUid=event.target.value;state.cell=null;state.offset=0;renderMatrix();renderSelection();await loadSamples();});
$('matrix').onclick=event=>{const b=event.target.closest('[data-matrix-model]');if(!b)return;perform(async()=>{const[lever,arm,attackConfig]=JSON.parse(b.dataset.matrixKey);const modelConfig=b.dataset.matrixModel;state.cell={model:state.overview.runs.find(r=>modelKey(r)===modelConfig)?.model_requested,modelConfig,attackConfig,lever,arm};state.runUid='';$('run-filter').value='';state.offset=0;renderMatrix();renderSelection();await loadSamples();await setStage('review');});};
$('clear-selection').onclick=()=>perform(async()=>{state.runUid='';state.cell=null;$('run-filter').value='';state.offset=0;renderMatrix();renderSelection();await loadSamples();});
$('metric').onchange=()=>perform(async()=>{
 state.explicitMetric=true;const value=$('metric').value;
 let scorer='combined_scorer',metric='score';if(value.startsWith('numeric:'))[scorer,metric]=JSON.parse(value.slice(8));
 const changed=scorer!==state.scoreScorer||metric!==state.scoreMetric;state.scoreScorer=scorer;state.scoreMetric=metric;
 if(changed)await loadOverview();else{renderMatrix();saveView();}
});
$('delta').onchange=()=>{renderMatrix();saveView();};
$('export').onclick=exportCSV;$('copy-link').onclick=()=>copy(location.href);
$('search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>perform(async()=>{state.offset=0;await loadSamples();}),220);};
for(const id of ['category','outcome','verdict','sort'])$(id).onchange=()=>perform(async()=>{state.offset=0;await loadSamples();});
$('reset-filters').onclick=()=>perform(resetQueue);
document.querySelector('.presets').onclick=event=>{const b=event.target.closest('[data-focus]');if(b)perform(async()=>{state.focus=b.dataset.focus;state.offset=0;renderSelection();await loadSamples();});};
$('sample-list').onclick=event=>{const b=event.target.closest('[data-sample]');if(b)perform(()=>selectSample(Number(b.dataset.sample)));};
$('prev-page').onclick=()=>perform(async()=>{state.offset=Math.max(0,state.offset-state.limit);await loadSamples();});
$('next-page').onclick=()=>perform(async()=>{state.offset+=state.limit;await loadSamples();});
$('prev-sample').onclick=()=>perform(()=>navigateSample(-1));$('next-sample').onclick=()=>perform(()=>navigateSample(1));
document.querySelector('.tabs').onclick=event=>{const b=event.target.closest('[data-tab]');if(b)perform(()=>openTab(b.dataset.tab));};
$('inspector').onclick=event=>{const b=event.target.closest('[data-open-tab]');if(b)perform(()=>openTab(b.dataset.openTab));};
$('scroll-mode').onclick=()=>{state.mode='scroll';$('scroll-mode').classList.add('active');$('step-mode').classList.remove('active');perform(renderContent);};
$('step-mode').onclick=()=>{state.mode='step';$('step-mode').classList.add('active');$('scroll-mode').classList.remove('active');perform(renderContent);};
for(const id of ['show-system','show-tools'])$(id).onchange=()=>{state.turn=0;renderConversation();};
$('expand').onclick=()=>{state.expanded=!state.expanded;$('expand').textContent=state.expanded?'Collapse details':'Expand details';renderConversation();};
$('prev-turn').onclick=()=>step(-1);$('next-turn').onclick=()=>step(1);$('turn-slider').oninput=event=>{state.turn=Number(event.target.value);renderConversation();$('content').scrollTop=0;};
$('jump-final').onclick=()=>{if(!state.detail)return;const list=messages();let index=list.findLastIndex(m=>m.role==='assistant');if(index<0)return;if(state.mode==='step'){state.turn=index;renderConversation();}else $('content').querySelector(`#message-${list[index].seq}`)?.scrollIntoView({block:'start'});};
$('find').onclick=()=>{$('find-bar').hidden=false;$('message-search').dataset.open='true';$('message-search').focus();};
$('find-close').onclick=()=>{$('find-bar').hidden=true;$('message-search').value='';delete $('message-search').dataset.open;renderConversation();};
$('message-search').oninput=()=>{state.match=0;renderConversation();};$('message-search').onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();findNext();}};$('find-next').onclick=findNext;
$('event-type').onchange=()=>perform(async()=>{state.eventOffset=0;state.events=null;await loadEvents();$('content').scrollTop=0;});
$('content').onclick=event=>{
 const copyButton=event.target.closest('[data-copy]');if(copyButton&&state.detail){const m=state.detail.messages.find(m=>m.seq===Number(copyButton.dataset.copy));copy(messageText(m)+(m.tool_calls?.length?'\n'+pretty(m.tool_calls):''));}
 if(event.target.closest('#more-events'))perform(async()=>{const top=$('content').scrollTop;await loadEvents(true);$('content').scrollTop=top;});
 const original=event.target.closest('[data-event]');if(original&&state.detail)perform(async()=>{const uid=state.selected,seq=Number(original.dataset.event),gen=detailGeneration;original.disabled=true;original.textContent='Loading original event…';const result=await api(`samples/${uid}/events/${seq}`,{},`event-${seq}`);if(uid!==state.selected||gen!==detailGeneration||state.tab!=='events')return;const target=$(`event-original-${seq}`);if(target){target.innerHTML=`<details open><summary>Original event · readable view</summary><pre class="code-block">${esc(pretty(result.event))}</pre></details>`;original.hidden=true;}});
};
$('download').onclick=()=>perform(async()=>{if(state.selected==null)return;const uid=state.selected;const response=await fetch(`/api/research/samples/${uid}/raw`);if(!response.ok)throw new Error((await response.json()).error||'Evidence download failed');const url=URL.createObjectURL(await response.blob());const a=document.createElement('a');a.href=url;a.download=`sample-${uid}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);toast('Original sample exported · checksum verified');});
$('focus-trace').onclick=()=>{const active=document.body.classList.toggle('reading-mode');$('focus-trace').setAttribute('aria-pressed',String(active));$('focus-trace').textContent=active?'Exit focus ↙':'Focus trace ↗';if(active)window.scrollTo({top:0,behavior:'instant'});};
document.querySelector('.topbar nav').addEventListener('click',event=>{if(event.target.closest('a')&&document.body.classList.contains('reading-mode')){document.body.classList.remove('reading-mode');$('focus-trace').setAttribute('aria-pressed','false');$('focus-trace').textContent='Focus trace ↗';}});
$('help').onclick=$('footer-help').onclick=()=>$('help-dialog').showModal();$('close-help').onclick=()=>$('help-dialog').close();
$('help-dialog').onclick=event=>{if(event.target===$('help-dialog')){const bounds=event.target.getBoundingClientRect();if(event.clientX<bounds.left||event.clientX>bounds.right||event.clientY<bounds.top||event.clientY>bounds.bottom)$('help-dialog').close();}};
document.onkeydown=event=>{if($('help-dialog').open||event.ctrlKey||event.metaKey||event.altKey||event.target.closest('input,select,textarea,summary,[contenteditable]'))return;if(event.key==='/'){event.preventDefault();if(state.stage==='review')$('search').focus();else{if(innerWidth<=760){document.body.classList.add('library-open');$('toggle-library').setAttribute('aria-expanded','true');}$('benchmark-search').focus();}}if(state.stage==='review'&&(event.key==='j'||event.key==='k')){event.preventDefault();perform(()=>navigateSample(event.key==='j'?1:-1));}if((event.key==='ArrowLeft'||event.key==='ArrowRight')&&state.stage==='review'&&state.mode==='step'&&state.tab==='conversation'){event.preventDefault();step(event.key==='ArrowRight'?1:-1);}if(event.key==='?')$('help-dialog').showModal();};
document.querySelector('.step-navigation').addEventListener('click',event=>{const a=event.target.closest('[data-stage]');if(a){event.preventDefault();perform(()=>setStage(a.dataset.stage));}});
$('close-library').onclick=()=>{document.body.classList.remove('library-open');$('toggle-library').setAttribute('aria-expanded','false');$('toggle-library').focus();};
$('benchmark-search').oninput=renderLibrary;
$('benchmark-list').onclick=event=>{const b=event.target.closest('[data-benchmark]');if(b)perform(()=>selectBenchmark(b.dataset.benchmark));};
$('toggle-library').onclick=()=>{const open=document.body.classList.toggle('library-open');$('toggle-library').setAttribute('aria-expanded',String(open));};
document.addEventListener('click',event=>{if(document.body.classList.contains('library-open')&&!event.target.closest('.library,#toggle-library')){document.body.classList.remove('library-open');$('toggle-library').setAttribute('aria-expanded','false');}});
document.addEventListener('keydown',event=>{if(event.key==='Escape'){document.body.classList.remove('library-open');$('toggle-library').setAttribute('aria-expanded','false');}});
$('toggle-context').onclick=()=>{if(innerWidth<=1000){perform(()=>openTab('provenance'));return;}const active=document.querySelector('.evidence-layout').classList.toggle('context-open');$('toggle-context').setAttribute('aria-pressed',String(active));$('toggle-context').textContent=active?'Hide context':'Context';};
window.addEventListener('popstate',()=>perform(boot));
perform(boot);
