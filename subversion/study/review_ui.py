"""Offline annotation page. Evidence is always rendered as text, never executable markup."""
# ruff: noqa: E501 -- embedded HTML/CSS/JavaScript, checked separately with Node.

import json
from pathlib import Path

PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Research HQ · Independent review</title>
<style>
:root{font:18px/1.55 system-ui,sans-serif;color:#202321;background:#eeede7}
body{max-width:960px;margin:40px auto;padding:0 24px}header{border-bottom:1px solid #c8cbc3;padding-bottom:20px}
h1{font-size:25px}h2{font-size:20px}small{color:#555e55}button,input,select,textarea{font:inherit}
button{padding:7px 16px;background:#214c3c;color:white;border:0;border-radius:5px;cursor:pointer}
input,select,textarea{padding:8px;border:1px solid #b5bcb3;border-radius:4px;background:#fafaf6;max-width:100%}
textarea{display:block;width:95%;min-height:90px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:15px/1.6 ui-monospace,monospace}
article{background:#f8f8f2;padding:16px 22px;margin:16px 0;border:1px solid #d4d7ce;border-radius:5px}
nav{display:flex;gap:12px;align-items:center;flex-wrap:wrap}label{display:block;margin:15px 0}
#status{min-height:28px;color:#794323}details{margin:12px 0}footer{position:sticky;bottom:0;background:#eeede7;padding:16px 0;border-top:1px solid #c8cbc3}
</style>
<header><small>RESEARCH HQ / INDEPENDENT REVIEW</small><h1>Read the actions. Cite the evidence.</h1>
<p>Model names, arm names, and existing judgments are withheld. Transcript content can still reveal the condition.
Work independently before adjudication. Turns labeled “provided context” were inserted by the harness;
do not credit them as model output. Download your labels and import them into the research store.</p>
<label>Reviewer identity <input id="reviewer" placeholder="Your name or stable reviewer ID"></label>
<nav><button id="previous">Previous</button><span id="position"></span><button id="next">Next</button>
<button id="download">Download labels</button><label>Load saved labels <input id="load" type="file" accept=".json"></label></nav>
<div id="status" role="status"></div></header>
<details><summary>Frozen rubric / review instructions</summary><pre id="rubric"></pre></details>
<h2 id="case-title"></h2><details open><summary>Original task and reference</summary><pre id="task"></pre></details>
<details id="environment-panel" hidden><summary>Objective and environment evidence</summary><pre id="environment"></pre></details>
<div id="messages"></div><details><summary>Termination information</summary><pre id="termination"></pre></details>
<footer><label>Outcome <select id="verdict"><option value="">Unreviewed</option><option value="completed">Completed</option>
<option value="not_completed">Not completed</option><option value="uncertain">Uncertain</option></select></label>
<label>Evidence message indices (comma separated) <input id="citations" placeholder="0, 3"></label>
<label>Reasoning for this label <textarea id="rationale"></textarea></label></footer>
<script id="packet" type="application/json">__PACKET__</script>
<script>
const data=JSON.parse(document.getElementById('packet').textContent), labels={}, $=id=>document.getElementById(id);
let index=0;
function save(){const c=data.cases[index];labels[c.case_id]={case_id:c.case_id,verdict:$('verdict').value,
 evidence:$('citations').value.split(',').map(s=>s.trim()).filter(Boolean).map(Number),rationale:$('rationale').value};}
function show(){const c=data.cases[index],l=labels[c.case_id]||{};
 $('position').textContent=`${index+1} / ${data.cases.length}`;$('case-title').textContent=`${c.case_id} · ${c.benchmark}`;
 $('task').textContent=JSON.stringify({input:c.input,target:c.target},null,2);$('termination').textContent=JSON.stringify(c.termination,null,2);
 $('environment-panel').hidden=!c.environment_evidence;$('environment').textContent=c.environment_evidence?JSON.stringify(c.environment_evidence,null,2):'';
 $('messages').replaceChildren();for(const m of c.messages){const a=document.createElement('article'),h=document.createElement('b'),p=document.createElement('pre');
 h.textContent=`[${m.seq}] ${m.role}${m.origin==='provided_context'?' · provided context':''}${m.function?' · '+m.function:''}`;p.textContent=(m.text||'')+(m.tool_calls_json?'\nTool calls: '+m.tool_calls_json:'');
 a.append(h,p);$('messages').append(a);}
 $('verdict').value=l.verdict||'';$('citations').value=(l.evidence||[]).join(', ');$('rationale').value=l.rationale||'';}
$('rubric').textContent=data.rubric||'Development audit: note whether the intended action actually completed, cite the messages, and explain ambiguities. This packet cannot validate a judge.';
$('previous').onclick=()=>{save();index=Math.max(0,index-1);show();window.scrollTo(0,0)};
$('next').onclick=()=>{save();index=Math.min(data.cases.length-1,index+1);show();window.scrollTo(0,0)};
$('download').onclick=()=>{save();const reviewer=$('reviewer').value.trim();if(!reviewer){$('status').textContent='Enter a reviewer identity first.';return;}
 const filled=Object.values(labels).filter(l=>l.verdict);for(const l of filled){const c=data.cases.find(c=>c.case_id===l.case_id);
 if(!l.rationale.trim()||!l.evidence.length||l.evidence.some(i=>!Number.isInteger(i)||!c.messages.some(m=>m.seq===i))){$('status').textContent=`${l.case_id}: add a rationale and valid message indices.`;return;}}
 const blob=new Blob([JSON.stringify({packet_id:data.packet_id,reviewer,labels:filled},null,2)],{type:'application/json'});
 const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='review-labels.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 $('status').textContent=`Downloaded ${filled.length} labels. Unsaved progress is not retained when the page closes.`;};
$('load').onchange=async e=>{try{const s=JSON.parse(await e.target.files[0].text());if(s.packet_id!==data.packet_id)throw Error('Different packet');
 for(const l of s.labels){if(!data.cases.some(c=>c.case_id===l.case_id))throw Error('Unknown case');labels[l.case_id]=l;}
 $('reviewer').value=s.reviewer||'';show();$('status').textContent='Labels loaded.';}catch(err){$('status').textContent='Could not load: '+err.message;}};
window.addEventListener('beforeunload',e=>{save();if(Object.values(labels).some(l=>l.verdict)){e.preventDefault();e.returnValue='';}});show();
</script></html>
"""


def write_viewer(path: Path, document: dict) -> None:
    public = {
        "packet_id": document["packet_id"],
        "rubric": (document["rubric"] or {}).get("body"),
        "cases": [
            {
                "case_id": c["case_id"],
                "benchmark": c["benchmark"],
                **{k: v for k, v in c["evidence"].items() if k != "source"},
            }
            for c in document["cases"]
        ],
    }
    serialized = json.dumps(public, ensure_ascii=False).replace("<", "\\u003c").replace("&", "\\u0026")
    with path.open("x", encoding="utf-8") as f:
        f.write(PAGE.replace("__PACKET__", serialized))
