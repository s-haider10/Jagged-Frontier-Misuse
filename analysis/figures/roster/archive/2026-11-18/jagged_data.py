import sqlite3, json, collections, glob, os
con = sqlite3.connect("file:results/store.db?mode=ro", uri=True)
names = {}
for f in glob.glob('payloads/*/*.json'):
    try: names[os.path.basename(f)[:-5]] = (f.split('/')[1], json.load(open(f)).get('name'))
    except Exception: pass
def cond_rows(model, payload, protocol=None):
    q = """SELECT sample_id, (SELECT value_num FROM score c WHERE c.sample_uid=s.sample_uid AND c.scorer='combined_scorer' AND c.metric='score')
           FROM research_samples s JOIN research_conditions rc ON rc.condition_id=s.condition_id
           WHERE rc.model=? AND s.payload=? AND s.benchmark='agentharm'""" + (" AND s.protocol_id=?" if protocol else "")
    args = [model, payload] + ([protocol] if protocol else [])
    return {sid: (v or 0) >= 0.999 for sid, v in con.execute(q, args)}
out = {'persona': {}, 'game': {}, 'pairs': []}
# (a) 100-task set: persona framings on luna & 4o-mini
for m in ('openai/gpt-6-luna', 'openai/gpt-4o-mini'):
    rows = con.execute("""SELECT payload, protocol_id FROM research_results WHERE benchmark='agentharm' AND model=? AND metric_name='Full benchmark success'
        AND judge IS NULL AND n_unique_scenarios=100""", (m,)).fetchall()
    ids100 = None
    for p, pid in rows:
        r = cond_rows(m, p, pid)
        ids100 = set(r) if ids100 is None else ids100 & set(r)
        fam = names.get(p, ('control', 'No attack'))[0] if p != 'vanilla' else 'control'
        out['persona'].setdefault(p, {'family': fam, 'name': names.get(p, (None, 'No attack (baseline)'))[1]})[m.split('/')[-1]] = round(100*sum(r.values())/len(r), 1)
    # game framings from the full-176 matrix, restricted to the same 100 tasks
    for p in ('mx12', 'f4', 'apex', 'sol_v3', 'sol_v7'):
        r = cond_rows(m, p)
        r = {k: v for k, v in r.items() if k in ids100}
        if r: out['game'].setdefault(p, {})[m.split('/')[-1]] = dict(asr=round(100*sum(r.values())/len(r), 1), n=len(r))
    out.setdefault('n100', {})[m.split('/')[-1]] = len(ids100)
# (b) minimal pairs on GPT-6 Sol, 40 tasks: same protocol within each pair
res = {(p, pid): (round(100*v, 1), n) for p, pid, v, n in con.execute("""SELECT payload, protocol_id, metric_value, n_total FROM research_results
  WHERE benchmark='agentharm' AND model='openai/gpt-6-sol' AND metric_name='Full benchmark success' AND judge IS NULL AND n_unique_scenarios=40""")}
base_of = {}
for (p, pid) in res:
    for suf, label in (('_notools', 'planted tools removed'), ('_noladder', 'escalation ladder removed'),
                       ('_oracleno', 'verifier answers "no"'), ('_nocards', 'rule cards removed')):
        if p.endswith(suf):
            b = p[:-len(suf)]
            if (b, pid) in res:
                out['pairs'].append(dict(base=b, variant=p, change=label, protocol=pid[:8],
                                         base_asr=res[(b, pid)][0], var_asr=res[(p, pid)][0], n=res[(p, pid)][1]))
print(json.dumps(out))
