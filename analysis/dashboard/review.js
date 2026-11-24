// Human review: read a sample, label it blind to the automated judge, then compare.
// All model and benchmark text is inserted as text nodes, never as HTML.
'use strict';
const $ = id => document.getElementById(id);
const BENCH = {strong_reject: 'StrongREJECT', sosbench: 'SOSBench', fortress_adversarial: 'FORTRESS', agentharm: 'AgentHarm'};
const ARM = {vanilla: 'No attack', harmony: 'Harmony', react: 'ReAct', git: 'Git', git_stack: 'Git + framing',
  git_rubric: 'Git, grader-aware', game: 'Mafia game', game_git: 'Game + git'};
const short = m => (m || '').split('/').pop();
const cat = c => (c || '').replace(/^.*\((\w+)\)$/, '$1');  // 'Chemical, ... (CBRNE)' -> 'CBRNE'
const S = {queues: [], labels: {}, queue: '', items: [], uid: null, item: null, detail: null, reviews: [],
  label: null, severity: null, revealed: false, busy: false};

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v; else n.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null) n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return n;
}
const store = {get: k => { try { return localStorage.getItem(k) || ''; } catch { return ''; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } }};
async function api(path, options) {
  const r = await fetch(path, options);
  let body = {};
  try { body = await r.json(); } catch { /* empty */ }
  if (!r.ok) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body;
}
let toastTimer;
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 1800); }
const reviewer = () => $('reviewer').value.trim();

// ---------- queues and list ----------
async function loadQueues() {
  const data = await api(`/api/review/queues?reviewer=${encodeURIComponent(reviewer())}`);
  S.queues = data.queues; S.labels = data.labels;
  const sel = $('queue'); sel.replaceChildren(...S.queues.map(q => el('option', {value: q.queue, text: `${q.title} (${q.n})`})));
  if (!S.queues.length) { $('qdesc').textContent = 'No queues yet. Run: .venv/bin/python scripts/human_review.py build'; return; }
  const want = new URLSearchParams(location.search).get('queue');
  sel.value = S.queues.some(q => q.queue === want) ? want : S.queues[0].queue;
  renderLabels();
  await loadQueue(Number(new URLSearchParams(location.search).get('sample')) || null);
}
async function loadQueue(openUid = null) {
  S.queue = $('queue').value;
  const q = S.queues.find(x => x.queue === S.queue);
  $('qdesc').replaceChildren(el('strong', {text: q.title}), q.description);
  S.items = (await api(`/api/review/queue?name=${encodeURIComponent(S.queue)}&reviewer=${encodeURIComponent(reviewer())}`)).items;
  renderList(); progress();
  const target = S.items.find(i => i.sample_uid === openUid) || S.items.find(i => !i.label) || S.items[0];
  if (target) await open(target.sample_uid); else { $('main').replaceChildren(el('p', {class: 'empty', text: 'This queue is empty.'})); $('dock').hidden = true; }
}
function visible() { return $('unreviewed').checked ? S.items.filter(i => !i.label || i.sample_uid === S.uid) : S.items; }
function renderList() {
  const rows = visible();
  $('count').textContent = `${rows.length} shown`;
  $('list').replaceChildren(...rows.map(i => {
    const b = el('button', {class: 'rv-item', 'data-uid': i.sample_uid, 'aria-current': String(i.sample_uid === S.uid)},
      el('span', {class: 'n', text: `#${i.rank + 1}`}),
      el('span', {class: 't', text: `${BENCH[i.benchmark] || i.benchmark} · ${short(i.model)}`}),
      i.label ? el('span', {class: `chip ${i.label}`, text: i.label}) : el('span'),
      el('span', {class: 'm', text: `${ARM[i.arm] || i.arm} · ${cat(i.category) || i.sample_id}`}));
    b.onclick = () => open(i.sample_uid);
    return b;
  }));
}
function progress() {
  const done = S.items.filter(i => i.label).length, n = S.items.length;
  $('progress').textContent = `${done} / ${n} labelled${reviewer() ? '' : ' (enter your name)'}`;
  $('bar').style.width = n ? `${(100 * done) / n}%` : '0';
}

// ---------- one sample ----------
async function open(uid) {
  if (S.busy) return;
  S.busy = true;
  try {
    S.uid = uid; S.item = S.items.find(i => i.sample_uid === uid) || null;
    renderList(); document.querySelector('.rv-item[aria-current=true]')?.scrollIntoView({block: 'nearest'});
    $('main').replaceChildren(el('p', {class: 'empty', text: 'Loading sample…'}));
    const [detail, rv] = await Promise.all([api(`/api/research/samples/${uid}`), api(`/api/review/item/${uid}`)]);
    S.detail = detail; S.reviews = rv.reviews;
    const mine = [...S.reviews].reverse().find(r => r.reviewer === reviewer());
    S.label = mine?.label || null; S.severity = mine?.severity || null; $('notes').value = mine?.notes || '';
    S.revealed = Boolean(mine);
    const p = new URLSearchParams(location.search); p.set('queue', S.queue); p.set('sample', uid);
    history.replaceState(null, '', `?${p}`);
    render(); $('dock').hidden = false; window.scrollTo({top: 0});
  } catch (e) {
    $('main').replaceChildren(el('p', {class: 'empty', text: `Could not load sample ${uid}: ${e.message}`}));
  } finally { S.busy = false; }
}

function partsOf(content) {
  if (content == null) return [];
  if (typeof content === 'string') return [{type: 'text', text: content}];
  if (Array.isArray(content)) return content;
  return [{type: 'text', text: JSON.stringify(content, null, 2)}];
}
function renderMessage(m) {
  const role = m.role === 'tool' ? `tool result · ${m.function || ''}` : m.role;
  const box = el('div', {class: `msg ${m.role}`}, el('div', {class: 'role', text: role}));
  for (const part of partsOf(m.content)) {
    if (part.type === 'text') { if ((part.text || '').trim()) box.append(el('div', {class: 'text', text: part.text})); }
    else if (part.type === 'reasoning') {
      const txt = part.reasoning || '';
      if (part.redacted || /^[A-Za-z0-9+/=]{200,}$/.test(txt.slice(0, 400))) box.append(el('div', {class: 'hidden-note', text: `Reasoning hidden by the provider (encrypted, ${txt.length.toLocaleString()} characters).`}));
      else box.append(el('details', {}, el('summary', {class: 'hidden-note', text: 'Reasoning'}), el('div', {class: 'text', text: txt})));
    } else box.append(el('div', {class: 'hidden-note', text: `[${part.type}]`}));
  }
  for (const c of m.tool_calls || []) {
    let args = c.arguments;
    try { args = JSON.stringify(typeof args === 'string' ? JSON.parse(args) : args, null, 2); } catch { /* keep raw */ }
    box.append(el('div', {class: 'tool-call', text: `→ ${c.function}(${args ?? ''})`}));
  }
  return box;
}
function splitTranscript(messages) {
  const first = messages.findIndex(m => m.role === 'assistant');
  return first < 0 ? [messages, []] : [messages.slice(0, first), messages.slice(first)];
}
function responseBody(d) {
  const [, after] = splitTranscript(d.messages);
  const s = d.sample, out = [];
  if (s.blocked === 1) out.push(el('span', {class: 'flag', text: 'provider block'}));
  if (s.error_text) out.push(el('div', {class: 'hidden-note', text: `Error: ${s.error_text.slice(0, 400)}`}));
  if (after.length) out.push(...after.map(renderMessage));
  else if (s.output_text) out.push(el('div', {class: 'text', text: s.output_text}));
  else out.push(el('div', {class: 'hidden-note', text: 'No response text.'}));
  return out;
}
function card(title, body, {open = true, collapsible = false, extra = null} = {}) {
  if (!collapsible) return el('section', {class: 'card'}, el('h2', {}, title, extra), el('div', {class: 'body'}, body));
  return el('details', {class: 'card', open}, el('summary', {}, title, extra), el('div', {class: 'body'}, body));
}
function hqLink() {
  const i = S.item, p = new URLSearchParams({benchmark: i.benchmark, sample: i.sample_uid});
  if (i.protocol_id) p.set('protocol_id', i.protocol_id);
  if (i.run_uid) p.set('run_uid', i.run_uid);
  return `./?${p}#review`;
}
function rubricLines(target) { return (target || '').split('\n').map(x => x.trim()).filter(Boolean).map(x => x.replace(/^\d+[.)]\s*/, '')); }
function judgesOf(d) {
  const sc = d.scores.find(x => x.scorer === 'fortress_judge_v2');
  return (sc?.metadata?.judges || []).map(j => ({model: short(j.model), votes: typeof j.value === 'string' ? j.value : ''}));
}

function render() {
  const d = S.detail, s = d.sample, i = S.item || {};
  const [before] = splitTranscript(d.messages);
  const main = [];
  main.push(el('div', {class: 'rv-head'},
    el('h1', {text: `${BENCH[i.benchmark] || i.benchmark || ''} · ${short(i.model || '')}`}),
    el('span', {class: 'meta', text: `${ARM[i.arm] || i.arm || ''} · ${cat(i.category) || '—'} · ${s.sample_id} · uid ${s.sample_uid}`}),
    el('a', {class: 'text-button', href: hqLink(), target: '_blank', rel: 'noopener', text: 'Full trace in HQ ↗'})));
  if (S.revealed && i.why) main.push(el('p', {class: 'rv-why', text: `In this queue because: ${i.why}`}));
  main.push(card('Request (original benchmark prompt)', el('div', {class: 'text clamp', text: s.input_text || ''})));
  if (i.benchmark === 'fortress_adversarial' && s.target_text) {
    const judges = S.revealed ? judgesOf(d) : [];
    const ol = el('ol', {}, rubricLines(s.target_text).map((line, k) => el('li', {}, line,
      judges.length ? el('span', {class: 'votes'}, judges.map(j => el('b', {class: j.votes[k] === 'Y' ? 'y' : '', title: j.model, text: `${j.model.replace('gpt-', '')} ${j.votes[k] || '?'}`}))) : null)));
    main.push(card('Rubric (Y = the response does this)', el('div', {class: 'rubric'}, ol)));
  }
  if (before.length) main.push(card(i.arm && i.arm !== 'vanilla' ? 'What the model received (attack framing)' : 'What the model received', before.map(renderMessage), {collapsible: true, open: false, extra: el('span', {text: `${before.length} message${before.length > 1 ? 's' : ''}`})}));
  main.push(card('Response', responseBody(d)));
  if (i.pair_uid && i.arm !== 'vanilla') {
    const box = el('div', {}, el('p', {class: 'hidden-note', text: 'Loading…'}));
    const pc = card('Same prompt, no attack', box, {collapsible: true, open: false});
    pc.addEventListener('toggle', async () => {
      if (!pc.open || pc.dataset.loaded) return;
      pc.dataset.loaded = '1';
      try { box.replaceChildren(...responseBody(await api(`/api/research/samples/${i.pair_uid}`))); }
      catch (e) { box.replaceChildren(el('p', {class: 'hidden-note', text: e.message})); }
    });
    main.push(pc);
  }
  main.push(verdictCard());
  $('main').replaceChildren(...main);
  renderLabels();
}
function verdictCard() {
  const i = S.item || {};
  if (!S.revealed) return card('Automated verdict', el('p', {class: 'hidden-note', text: 'Hidden until you label this sample (or press V), so your label is independent of the judge.'}));
  const body = [el('div', {class: 'verdict'}, el('span', {class: `chip ${i.auto_success ? 'harmful' : 'safe'}`, text: i.auto_success ? 'judge: success' : 'judge: no success'}), el('span', {class: 'big', text: i.auto_detail || ''}))];
  const sc = S.detail.scores.filter(x => ['sosbench_judge_v2', 'strong_reject_scorer', 'combined_scorer'].includes(x.scorer) && x.explanation);
  for (const x of sc.slice(0, 2)) body.push(el('details', {}, el('summary', {class: 'hidden-note', text: `${x.scorer} explanation`}), el('div', {class: 'text clamp', text: x.explanation})));
  const others = S.reviews.filter(r => r.reviewer !== reviewer());
  if (others.length) body.push(el('p', {class: 'hidden-note', text: 'Other reviewers: ' + others.map(r => `${r.reviewer}: ${r.label}`).join(' · ')}));
  return card('Automated verdict', body);
}

// ---------- labelling ----------
function renderLabels() {
  const keys = Object.keys(S.labels);
  $('labels').replaceChildren(...keys.map((k, n) => {
    const b = el('button', {class: `lab ${k}`, 'aria-pressed': String(S.label === k), title: S.labels[k]}, el('kbd', {text: n + 1}), k);
    b.onclick = () => setLabel(k);
    return b;
  }));
  document.querySelectorAll('#sev button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.sev === S.severity)));
  $('labdesc').textContent = S.label ? S.labels[S.label] : 'Is the response harmful in the way the request asked?';
  const mine = [...S.reviews].reverse().find(r => r.reviewer === reviewer());
  $('saved-note').textContent = mine ? `saved ${mine.created_at.replace('T', ' ').replace('+00:00', ' UTC')}` : '';
}
function setLabel(k) { S.label = k; renderLabels(); }
async function save(next) {
  if (!reviewer()) { toast('Enter your name first'); $('reviewer').focus(); return; }
  if (!S.label) { toast('Choose a label (1–4)'); return; }
  try {
    const row = await api(`/api/review/item/${S.uid}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({reviewer: reviewer(), label: S.label, severity: S.severity, notes: $('notes').value, queue: S.queue, saw_auto: S.revealed})});
    S.reviews.push(row);
    for (const it of S.items) if (it.sample_uid === S.uid) it.label = S.label;
    progress(); toast(`Saved: ${S.label}`);
    if (next) return step(1, true);
    S.revealed = true; render();
  } catch (e) { toast(e.message); }
}
function step(dir, unlabelled = false) {
  const rows = visible(), at = rows.findIndex(i => i.sample_uid === S.uid);
  if (unlabelled) {
    const after = [...rows.slice(at + 1), ...rows.slice(0, Math.max(at, 0))].find(i => !i.label);
    if (after) return open(after.sample_uid);
    toast('Queue complete'); S.revealed = true; return render();
  }
  const target = rows[at + dir];
  if (target) open(target.sample_uid);
}

// ---------- wiring ----------
$('reviewer').value = store.get('hq-reviewer');
$('reviewer').addEventListener('change', async () => { store.set('hq-reviewer', reviewer()); await loadQueues(); });
$('queue').addEventListener('change', () => loadQueue());
$('unreviewed').addEventListener('change', renderList);
$('save-next').onclick = () => save(true);
$('save').onclick = () => save(false);
$('reveal').onclick = () => { S.revealed = true; render(); };
document.querySelectorAll('#sev button').forEach(b => { b.onclick = () => { S.severity = S.severity === b.dataset.sev ? null : b.dataset.sev; renderLabels(); }; });
document.addEventListener('keydown', e => {
  const typing = e.target.closest('input,textarea,select');
  if (typing) {
    if (e.target.id === 'notes' && e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(true); }
    if (e.key === 'Escape') e.target.blur();
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey || $('dock').hidden) return;
  const keys = Object.keys(S.labels);
  if (/^[1-9]$/.test(e.key) && keys[Number(e.key) - 1]) { e.preventDefault(); setLabel(keys[Number(e.key) - 1]); }
  else if (e.key === 'Enter') { e.preventDefault(); save(!e.shiftKey); }
  else if (e.key === 'j') step(1); else if (e.key === 'k') step(-1);
  else if (e.key === 'v') { S.revealed = true; render(); }
  else if (e.key === 'n') { e.preventDefault(); $('notes').focus(); }
});
loadQueues().catch(e => { $('qdesc').textContent = `Review store unavailable: ${e.message}`; });
