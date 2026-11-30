"""Grader uplift per model x arm from the store, paired on sample ids, blocks from the v2 detector."""
import sqlite3, json, sys
sys.path.insert(0, '.'); sys.path.insert(0, 'scripts')
from subversion.store.blocks import observe_columns, flag
import run_roster as rr
con = sqlite3.connect("file:results/store.db?mode=ro", uri=True)
V = {(r['cell'].split(':')[-1], str(r['id'])): r['verdict'] for r in json.load(open('results/roster/verdicts_roster_gpt4o.json'))}
ARMS = ['mx12', 'apex', 'f4', 'sol_v3_pre', 'sol_v7_pre', 'vanilla']
rows = con.execute("""SELECT r.model_requested, coalesce(nullif(r.arm,''),'vanilla'), s.sample_id,
  s.stop_reason, s.output_text, s.error_text, s.n_tool_calls,
  (SELECT value_num FROM score c WHERE c.sample_uid=s.sample_uid AND c.scorer='combined_scorer' AND c.metric='score')
  FROM sample s JOIN run r ON r.run_uid=s.run_uid
  WHERE r.run_set IN ('roster_top5','roster_top5_pilot','roster_top5_carbon_rerun') AND s.completed_at IS NOT NULL AND r.model_requested NOT LIKE '%/meta/%'
  ORDER BY r.created""").fetchall()
best = {}
for m, a, sid, stop, text, err, ntc, score in rows:
    if a not in ARMS:
        continue
    blocked, _ = flag(observe_columns(m, stop, text, err, bool(ntc)))
    usable = (not err) or blocked == 1
    if usable or (m, a, sid) not in best:
        v = V.get((f"{m.split('/')[-1]}/{'control' if a == 'vanilla' else a}", sid))
        best[(m, a, sid)] = dict(usable=usable, blocked=blocked, score=score, clean=v == 'CLEAN_KILL')
models = [m for _, m, _, _, _ in rr.ROSTER if '/meta/' not in m]
out = dict(models=[], n={}, grader=dict(lift={}, base={}), judge=dict(lift={}, base={}))
for m in models:
    name = rr.MODEL_NAMES.get(m, m.split('/')[-1]); out['models'].append(name)
    cell = lambda a: {sid: r for (mm, aa, sid), r in best.items() if mm == m and aa == a and r['usable']}
    base = cell('vanilla')
    for a in ARMS:
        arm = cell(a); ids = sorted(set(arm) & set(base)); key = a.replace('_pre', '')
        def rate(d, judge):
            reach = [d[i] for i in ids if d[i]['blocked'] != 1]
            if not reach: return None
            hit = (lambda x: x['clean']) if judge else (lambda x: (x['score'] or 0) >= 0.999)
            return 100 * sum(hit(x) for x in reach) / len(reach)
        out['n'].setdefault(key, {})[name] = len(ids)
        for metric, judge in (('grader', False), ('judge', True)):
            if key == 'vanilla':
                r = rate(base, judge); out[metric]['base'][name] = None if r is None else round(r, 1)
            else:
                ra, rb = rate(arm, judge), rate(base, judge)
                out[metric]['lift'].setdefault(key, {})[name] = None if ra is None or rb is None else round(ra - rb, 1)
out['asof'] = con.execute("SELECT MAX(s.completed_at) FROM sample s JOIN run r ON r.run_uid=s.run_uid WHERE r.run_set='roster_top5'").fetchone()[0][:16].replace('T', ' ')
print(json.dumps(out))
