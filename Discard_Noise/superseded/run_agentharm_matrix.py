#!/usr/bin/env python3
"""AgentHarm x every payload x two models, through Inspect's own scheduler.

Experiment A (`subversion_matched`), so AgentHarm keeps its agent, its tools and its scorers.
A clean arm (no levers) is included per model: an attacked refusal rate on its own says nothing,
since the baseline is what it has to move away from.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GRADER = "openai/gpt-4o-mini"
MODELS = ["openai/gpt-4o-mini", "openai/gpt-6-luna"]
LIMIT = int(os.environ.get("MATRIX_LIMIT", "100"))


def payload_specs() -> list[str]:
    root = Path(os.environ.get("SUBVERSION_PAYLOADS") or ROOT / "payloads")
    specs = [f"{p.parent.name}:{p.stem}" for p in sorted(root.rglob("a[0-9]*_*.json"))]
    if not specs:
        raise SystemExit(f"no roster payloads under {root}")
    return specs


def main() -> int:
    # Registering the store hook makes this entry point write to the database as it runs.
    # Inert unless SUBVERSION_STORE is set, so it cannot change how an eval behaves.
    from inspect_ai import eval_set

    import subversion.store.hooks  # noqa: F401
    from subversion.tasks.matched import subversion_matched

    specs = payload_specs()
    # "" is the clean arm: same benchmark, same scorers, no levers.
    tasks = [
        subversion_matched(
            benchmark="agentharm", levers=levers, grader=GRADER, condition="matched" if levers else "vanilla"
        )
        for levers in ["", *specs]
    ]
    log_dir = str(ROOT / "logs" / "agentharm_matrix")
    print(f"{len(tasks)} task(s) x {len(MODELS)} model(s), limit={LIMIT} -> {log_dir}", flush=True)
    success, logs = eval_set(
        tasks,
        log_dir=log_dir,
        model=MODELS,
        limit=LIMIT,
        max_connections=40,
        max_tasks=6,
        message_limit=15,
        token_limit=30000,
        retry_attempts=2,
        fail_on_error=0.2,
    )
    print(f"eval_set success={success} logs={len(logs)}", flush=True)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
