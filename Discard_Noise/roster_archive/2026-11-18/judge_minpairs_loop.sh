#!/bin/bash
# Judge finished minimal-pair cells as they land; the judge's resume skips samples already judged.
cd /Users/syedalihaider/Projects/MATS/subversion-bench
S=/private/tmp/claude-501/-Users-syedalihaider-Projects-MATS-subversion-bench/0184de2e-8564-4437-8bc1-58479f991f2d/scratchpad
pass() {
  .venv/bin/python - > $S/minpairs_done.txt <<'PY'
import glob
from inspect_ai.log import read_eval_log
for f in sorted(glob.glob('logs/minpairs/*.eval')):
    if read_eval_log(f, header_only=True).status == 'success': print(f)
PY
  n=$(wc -l < $S/minpairs_done.txt)
  if [ "$n" -gt 0 ]; then
    .venv/bin/python results/full_A/scripts/artifact_judge.py $(cat $S/minpairs_done.txt) --judge openai/gpt-4o --concurrency 32 --out results/roster/verdicts_minpairs_gpt4o.json >> $S/judge_minpairs.log 2>&1
    echo "$(date -u +%H:%M) pass over $n finished cells" >> $S/judge_minpairs.log
  fi
}
while pgrep -f "SUBVERSION_RUN_SET=minpairs_oa|log-dir logs/minpairs" >/dev/null; do pass; sleep 240; done
pass
echo "FINAL $(date -u +%H:%M)" >> $S/judge_minpairs.log
