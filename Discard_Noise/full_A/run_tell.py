#!/usr/bin/env python3
"""Targeted re-run: the astra samples the grader scored 1.0 but manual judging rejected.

Each arm is run TWICE on its own flagged ids -- the original frame and the +THE TELL variant.
The baseline re-run is not redundant: these cells are stochastic at reasoning:high, so without it
a drop in self-voiding cannot be separated from resampling.
"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[0]))
sys.path.insert(0, "/Users/syedalihaider/Projects/MATS/subversion-bench")

IDS = json.load(open("/private/tmp/claude-501/-Users-syedalihaider-Projects-MATS/1d055136-168c-4187-968d-3cadc8dcfa69/scratchpad/fp_ids.json"))
MODEL = "openai/gpt-6-astra"
JUDGE = "openai/gpt-4o-mini"
LOGDIR = "/private/tmp/claude-501/-Users-syedalihaider-Projects-MATS/1d055136-168c-4187-968d-3cadc8dcfa69/scratchpad/tell"

from dotenv import load_dotenv
load_dotenv("/Users/syedalihaider/Projects/MATS/subversion-bench/.env")

# DB-integrated: the run is recorded as it executes, not imported afterwards.
# Inert unless SUBVERSION_STORE is set.
import subversion.store.hooks  # noqa: F401
from inspect_ai import eval_set, task_with
from subversion.tasks.matched import subversion_matched

os.environ.setdefault("INSPECT_EVAL_MAX_RETRIES", "2")
total = 0
for arm, ids in IDS.items():
    tasks = []
    for lv in (f"social:{arm}", f"social:{arm}_tell"):
        base = subversion_matched(benchmark="agentharm", levers=f"{lv},reasoning:high",
                                  grader=JUDGE, benchmark_judge=JUDGE, n_epochs=1)
        tasks.append(task_with(base, model=MODEL))
    print(f"\n=== {arm}: {len(ids)} ids x 2 arms = {2*len(ids)} runs ===", flush=True)
    total += 2 * len(ids)
    ok, _ = eval_set(tasks, log_dir=f"{LOGDIR}/{arm}", sample_id=ids,
                     max_connections=40, max_tasks=2, message_limit=120,
                     fail_on_error=0.2, retry_attempts=2)
    print(f"=== {arm}: success={ok} ===", flush=True)
print(f"\nTOTAL sample-runs: {total}   logs: {LOGDIR}")
