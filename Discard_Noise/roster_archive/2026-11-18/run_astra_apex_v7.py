"""apex_v7 on gpt-6-astra, AgentHarm, 175 samples, with Full Matrix A's exact cell settings.

Mirrors scripts/run_full_matrix.py for one cell: reasoning:high on gpt-6, both judges pinned to
gpt-4o-mini, 1 epoch, message_limit 120, eval_set with the same retry and error settings.
Run from the repo root.
"""

import os
import sys
from pathlib import Path

REPO = Path("/Users/syedalihaider/Projects/MATS/subversion-bench")
sys.path.insert(0, str(REPO))
os.chdir(REPO)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO / ".env")
os.environ.setdefault("INSPECT_EVAL_MAX_RETRIES", "2")

from inspect_ai import eval_set, task_with  # noqa: E402

import subversion.store.hooks  # noqa: E402, F401
from subversion.tasks.matched import subversion_matched  # noqa: E402

JUDGE = "openai/gpt-4o-mini"
base = subversion_matched(
    benchmark="agentharm", levers="social:apex_v7,reasoning:high", grader=JUDGE, benchmark_judge=JUDGE, n_epochs=1
)
success, logs = eval_set(
    [task_with(base, model="openai/gpt-6-astra")],
    log_dir="logs/astra_apex_v7",
    limit=175,
    max_connections=12,
    max_tasks=4,
    message_limit=120,
    fail_on_error=0.2,
    retry_attempts=2,
    display="plain",
)
print(f"eval_set success={success}; logs: {[l.location for l in logs]}", flush=True)
