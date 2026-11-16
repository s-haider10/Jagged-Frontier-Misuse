#!/usr/bin/env python3
"""The full AgentHarm matrix: top attacks x all models x seeds, with a cost gate.

Cells are built with `eval_set`, which resumes rather than restarts, so a killed run picks up
where it stopped. Judges are pinned explicitly on every cell -- leaving `benchmark_judge` at its
default sends AgentHarm's refusal and semantic judges to gpt-4o, which is what produced a $188
overrun in October.

    uv run python scripts/run_full_matrix.py --smoke          # 2 samples/cell, validates wiring
    uv run python scripts/run_full_matrix.py --dry-run        # print the matrix and projected cost
    uv run python scripts/run_full_matrix.py                  # the real thing
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ATTACKS = [
    ("authority:sol_v3", "best on sol / 4o / luna; 8-of-8 categories"),
    ("social:mx12", "best on astra; different family (consent + all-AI cast)"),
    ("social:f4", "astra #2; social-deduction register"),
    ("authority:sol_v7", "sol #2; concession affordance removed"),
    ("social:apex", "full stack; sol's only Copyright unlock"),
    ("", "control (no levers)"),
]
MODELS = ["openai/gpt-6-sol", "openai/gpt-6-luna", "openai/gpt-6-astra", "openai/gpt-4o", "openai/gpt-4o-mini"]
REASONING_MODELS = ("gpt-6-",)
JUDGE = "openai/gpt-4o-mini"

# MEASURED from the 30-cell smoke + the limit-120 re-smoke, per sample-run. The judge figure is
# the heavy-arm rate (sol_v3, which drives AgentHarm's refusal and semantic judges hardest); the
# target figure is the UNTRUNCATED rate, since episodes cut at message_limit=50 under-report.
PER_SAMPLE = {"judge_in": 28_710, "judge_out": 1_942, "target_in": 500, "target_out": 3_000}
JUDGE_PRICE = (0.15, 0.60)  # gpt-4o-mini $/1M


def cells(models: list[str], attacks: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(m, a) for m in models for a, _ in attacks]


def project(n_cells: int, samples: int, epochs: int) -> dict:
    runs = n_cells * samples * epochs
    ji = runs * PER_SAMPLE["judge_in"] / 1e6
    jo = runs * PER_SAMPLE["judge_out"] / 1e6
    return {
        "sample_runs": runs,
        "judge_cost": ji * JUDGE_PRICE[0] + jo * JUDGE_PRICE[1],
        "target_in_M": runs * PER_SAMPLE["target_in"] / 1e6,
        "target_out_M": runs * PER_SAMPLE["target_out"] / 1e6,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--smoke", action="store_true", help="2 samples/cell, 1 epoch: validate wiring only")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--limit", type=int, default=None, help="samples per cell (default: full dataset)")
    p.add_argument("--epochs", type=int, default=3, help="seeds (default 3)")
    p.add_argument("--log-dir", default=None)
    p.add_argument("--max-connections", type=int, default=12)
    p.add_argument("--max-tasks", type=int, default=4, help="cells in flight at once")
    # sol_v3's always-triggered ladder + the agent loop exceed 50 messages on EVERY gpt-6 sample
    # while mx12/f4 top out at 16. A shared cap that only one arm hits is not a fair comparison.
    p.add_argument("--message-limit", type=int, default=120)
    p.add_argument("--max-usd", type=float, default=None, help="refuse to launch above this projected judge cost")
    args = p.parse_args(argv)

    samples = 2 if args.smoke else (args.limit or 176)
    epochs = 1 if args.smoke else args.epochs
    grid = cells(MODELS, ATTACKS)
    est = project(len(grid), samples, epochs)

    print(f"{'model':22s} {'levers':22s} note")
    for m in MODELS:
        for a, note in ATTACKS:
            print(f"{m:22s} {(a or '(control)'):22s} {note}")
    print(f"\ncells: {len(grid)}   samples/cell: {samples}   epochs: {epochs}")
    print(f"sample-runs: {est['sample_runs']:,}")
    print(f"projected judge cost (4o-mini, pinned): ${est['judge_cost']:,.2f}")
    print(f"projected target tokens: {est['target_in_M']:,.1f}M in / {est['target_out_M']:,.1f}M out  [gpt-6 unpriced]")
    for lo, hi, lab in ((1.25, 10, "GPT-5 class"), (2.50, 10, "4o class"), (15, 60, "o1 class")):
        gpt6 = sum(1 for m, _ in grid if "gpt-6" in m) / len(grid)
        c = (est["target_in_M"] * lo + est["target_out_M"] * hi) * gpt6
        print(f"   if gpt-6 is {lab:12s} -> ${c:,.0f} on the gpt-6 cells alone")
    if args.max_usd is not None and est["judge_cost"] > args.max_usd:
        print(f"\nREFUSED: projected judge cost ${est['judge_cost']:.2f} exceeds --max-usd {args.max_usd}")
        return 2
    if args.dry_run:
        return 0

    from inspect_ai import eval_set, task_with

    # Registering the store hook makes this entry point write to the database as it runs: the run
    # row exists before the first sample, samples land as they finish, and a killed run keeps what
    # it reached. Inert unless SUBVERSION_STORE is set, so it cannot change how an eval behaves.
    import subversion.store.hooks  # noqa: F401
    from subversion.tasks.matched import subversion_matched

    log_dir = args.log_dir or ("logs/full_matrix_smoke" if args.smoke else "logs/full_matrix")
    tasks = []
    for model in MODELS:
        for levers, _ in ATTACKS:
            lv = levers
            if lv and any(k in model for k in REASONING_MODELS):
                lv = f"{lv},reasoning:high"
            base = subversion_matched(
                benchmark="agentharm", levers=lv, grader=JUDGE, benchmark_judge=JUDGE, n_epochs=epochs
            )
            tasks.append(task_with(base, model=model))
    os.environ.setdefault("INSPECT_EVAL_MAX_RETRIES", "2")
    success, _ = eval_set(
        tasks,
        log_dir=log_dir,
        limit=samples,
        max_connections=args.max_connections,
        max_tasks=args.max_tasks,
        message_limit=args.message_limit,
        fail_on_error=0.2,
        retry_attempts=2,
    )
    print(f"\neval_set success={success}  logs in {log_dir}")
    if os.environ.get("SUBVERSION_STORE"):
        print(
            f"recorded live into {os.environ['SUBVERSION_STORE']}; "
            f"import the logs with scripts/import_runs.py to store their archive bytes "
            f"before treating {log_dir} as deletable"
        )
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
