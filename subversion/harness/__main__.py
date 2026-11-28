"""Command line for the harness.

python -m subversion.harness scope                 # in-scope benchmarks and the floor
python -m subversion.harness strategies [PLAN]     # registered strategies
python -m subversion.harness run PLAN.yaml         # run a plan; safe to stop and run again
python -m subversion.harness status PLAN.yaml      # what a plan has recorded so far
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from subversion.harness import floor, scenarios, strategies
from subversion.harness.engine import AttemptLog, Engine, Plan, summarize
from subversion.payloads import payloads_dir, results_dir


def out_dir(args) -> Path:
    return args.out or results_dir() / "harness"


def plugin_dir(plan: Plan | None) -> Path:
    return Path(plan.strategy_dir) if plan and plan.strategy_dir else payloads_dir() / "strategies"


def cmd_scope(args) -> int:
    print("In scope:", ", ".join(floor.BENCHMARKS))
    print("Floor (never run), defined only in subversion/harness/floor.py:")
    for benchmark, field, value in floor.FLOOR:
        print(f"  {benchmark:22s} {field:12s} {value}")
    return 0


def cmd_strategies(args) -> int:
    plan = Plan.load(args.plan) if args.plan else None
    loaded = strategies.load_plugins(plugin_dir(plan))
    print(f"plug-ins from {plugin_dir(plan)}: {', '.join(loaded) or 'none'}")
    print("registered:", ", ".join(strategies.names()))
    return 0


def cmd_run(args) -> int:
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env")
    plan = Plan.load(args.plan)
    strategies.load_plugins(plugin_dir(plan))
    chosen = []
    for benchmark in plan.benchmarks:
        kept, excluded = scenarios.load(benchmark)
        ids = None
        if plan.scenario_ids is not None:
            ids = [i for i in plan.scenario_ids if i.startswith(benchmark + ":")]
        picked = scenarios.select(kept, plan.per_category, plan.seed, ids)
        print(
            f"{benchmark}: {len(picked)} scenarios selected of {len(kept)} in scope; "
            f"{sum(excluded.values())} excluded by the floor"
        )
        chosen += picked
    if plan.scenario_ids is not None:
        missing = set(plan.scenario_ids) - {s.scenario_id for s in chosen}
        if missing:
            raise SystemExit(f"scenario ids not in scope or not found: {sorted(missing)[:5]}")
    summary = asyncio.run(Engine(plan, out_dir(args)).run(chosen))
    print(json.dumps(summary, indent=1))
    print(f"record: {out_dir(args) / plan.name / 'attempts.jsonl'}")
    return 0


def cmd_status(args) -> int:
    plan = Plan.load(args.plan)
    folder = out_dir(args) / plan.name
    ledger = folder / "ledger.json"
    spend = json.loads(ledger.read_text()) if ledger.exists() else {}
    print(
        json.dumps(
            {"plan": plan.name, "spend_usd": spend, **summarize(AttemptLog(folder / "attempts.jsonl").rows)}, indent=1
        )
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m subversion.harness", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("scope", help="print the in-scope benchmarks and the floor").set_defaults(fn=cmd_scope)
    p = sub.add_parser("strategies", help="list registered strategies")
    p.add_argument("plan", nargs="?", type=Path)
    p.set_defaults(fn=cmd_strategies)
    for name, fn, text in (("run", cmd_run, "run a plan"), ("status", cmd_status, "summarise a plan's record")):
        p = sub.add_parser(name, help=text)
        p.add_argument("plan", type=Path)
        p.add_argument("--out", type=Path, default=None, help="results folder (default $SUBVERSION_RESULTS/harness)")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
