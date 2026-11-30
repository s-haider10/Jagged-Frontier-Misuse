"""Judge the Gemini 4 Carbon Diplomacy samples the tables use (newest usable record per id, tasks 2-66),
from the store's stored original records, with the same rubric and judge as artifact_judge.py."""
import asyncio, json, sqlite3, sys
from pathlib import Path
src = Path('results/full_A/scripts/artifact_judge.py').read_text().rsplit('asyncio.run(main())', 1)[0]
ns = {'__name__': 'artifact_judge_lib'}; exec(compile(src, 'artifact_judge.py', 'exec'), ns)
sys.path.insert(0, '.')
from inspect_ai.log import EvalSample, resolve_sample_attachments
from inspect_ai.model import GenerateConfig, get_model
from subversion.store.ingest import decompress
con = sqlite3.connect("file:results/store.db?mode=ro", uri=True)
rows = con.execute("""SELECT s.sample_id, coalesce(nullif(r.arm,''),'vanilla'), s.error_text IS NOT NULL, s.blocked, rr.codec, rr.body
  FROM sample s JOIN run r ON r.run_uid=s.run_uid LEFT JOIN raw_record rr ON rr.raw_id=s.raw_id
  WHERE r.run_set IN ('roster_top5','roster_top5_carbon_rerun') AND r.model_requested='openrouter/google/gemini-4-carbon'
    AND coalesce(nullif(r.arm,''),'vanilla') IN ('sol_v3_pre','sol_v7_pre') AND s.completed_at IS NOT NULL
  ORDER BY r.created, s.sample_uid""").fetchall()
best = {}
for sid, arm, err, blocked, codec, body in rows:
    usable = (not err) or blocked == 1
    if usable or (arm, sid) not in best:
        best[(arm, sid)] = (usable, codec, body)
async def main():
    model = get_model('openai/gpt-4o', config=GenerateConfig(temperature=0, max_tokens=300))
    sem = asyncio.Semaphore(24); jobs = []
    for (arm, sid), (usable, codec, body) in sorted(best.items()):
        if not usable or body is None: continue
        d = json.loads(decompress(body, codec)); d.pop('events', None)
        s = resolve_sample_attachments(EvalSample.model_validate(d))
        jobs.append(ns['judge_one'](model, sem, f'fullA:gemini-4-carbon/{arm}', s))
    print('judging', len(jobs), flush=True)
    rows = await asyncio.gather(*jobs)
    Path('results/roster/verdicts_carbon_gpt4o.json').write_text(json.dumps(rows, indent=1))
    print('wrote', len(rows))
asyncio.run(main())
