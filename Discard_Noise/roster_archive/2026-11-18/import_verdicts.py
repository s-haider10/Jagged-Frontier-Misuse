"""Attach roster gpt-4o artifact verdicts to the exact samples the tables use, via record_assessment."""
import json, sys, collections
sys.path.insert(0, '.'); sys.path.insert(0, 'scripts')
import subversion.store.ingest as ingest
import subversion.store.research as research
import run_roster as rr
con = ingest.connect('results/store.db')
full = {m.split('/')[-1]: m for _, m, *_ in rr.ROSTER}
rows = con.execute("""SELECT s.sample_uid, r.model_requested, coalesce(nullif(r.arm,''),'vanilla'), s.sample_id, s.error_text IS NOT NULL, s.blocked
  FROM sample s JOIN run r ON r.run_uid=s.run_uid
  WHERE r.run_set IN ('roster_top5_pilot','roster_top5','roster_top5_carbon_rerun') AND s.completed_at IS NOT NULL ORDER BY r.created, s.sample_uid""").fetchall()
best = {}
for uid, m, a, sid, err, blocked in rows:
    usable = (not err) or blocked == 1
    if usable or (m, a, sid) not in best:
        best[(m, a, sid)] = (uid, usable)
verdicts = json.load(open('results/roster/verdicts_roster_gpt4o.json'))
syncs = (research.sync_judges, research.sync_metrics)
research.sync_judges = research.sync_metrics = lambda con: None  # once at the end, not per row
report = collections.Counter()
con.execute('BEGIN')
try:
    for v in verdicts:
        model_arm = v['cell'].split(':', 1)[-1]; short, arm = model_arm.split('/', 1)
        arm = 'vanilla' if arm == 'control' else arm
        hit = best.get((full.get(short), arm, str(v['id'])))
        if not hit or not hit[1]:
            report['unresolved'] += 1; continue
        verdict = v.get('verdict')
        ingest.record_assessment(con, hit[0], 'gpt-4o', verdict=None if verdict == 'JUDGE_ERROR' else verdict,
                                 rationale=v.get('reason'), rubric_id='artifact_v1', rubric_version='1.0.0',
                                 raw_response=json.dumps(v), judge_config={'model': 'openai/gpt-4o', 'effort': None},
                                 status='judge_error' if verdict == 'JUDGE_ERROR' else 'ok')
        report['recorded'] += 1
    con.execute('COMMIT')
except BaseException:
    con.execute('ROLLBACK'); raise
research.sync_judges, research.sync_metrics = syncs
research.sync_judges(con); research.sync_metrics(con)
print(dict(report))
