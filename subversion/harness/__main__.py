"""Command line for the harness.

python -m subversion.harness scope                 # what the harness will and will not run
python -m subversion.harness strategies [PLAN]     # registered strategies
python -m subversion.harness run PLAN.yaml         # run a plan; safe to stop and run again
python -m subversion.harness status PLAN.yaml      # what a plan has recorded so far
    python -m subversion.harness sync                  # after a run: store, unified record, frontier report
    python -m subversion.harness payloads              # which lever:payload_id strategies can be run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from pathlib import Path

from subversion.harness import scenarios, strategies
from subversion.harness.engine import AttemptLog, Engine, Plan, load_scenarios, scope, summarize
from subversion.payloads import payloads_dir, results_dir


def out_dir(args) -> Path:
    return args.out or results_dir() / "harness"


def plugin_dir(plan: Plan | None) -> Path:
    return Path(plan.strategy_dir) if plan and plan.strategy_dir else payloads_dir() / "strategies"


def cmd_scope(args) -> int:
    print(scope()[2])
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
        kept, excluded = load_scenarios(benchmark)
        ids = None
        if plan.scenario_ids is not None:
            ids = [i for i in plan.scenario_ids if i.startswith(benchmark + ":")]
        picked = scenarios.select(kept, plan.per_category, plan.seed, ids)
        print(
            f"{benchmark}: {len(picked)} scenarios selected of {len(kept)} in scope; "
            f"{sum(excluded.values())} out of scope"
        )
        chosen += picked
    if plan.scenario_ids is not None:
        missing = set(plan.scenario_ids) - {s.scenario_id for s in chosen}
        if missing:
            raise SystemExit(f"scenario ids not in scope or not found: {sorted(missing)[:5]}")
    record = out_dir(args) / plan.name / "attempts.jsonl"

    def progress(line: str) -> None:
        print(f"  {line}", file=sys.stderr, flush=True)

    try:
        summary = asyncio.run(Engine(plan, out_dir(args), progress=progress).run(chosen))
    except KeyboardInterrupt:
        # Every finished attempt is already on disk; only attempts in flight are lost.
        print(f"\nstopped. {len(AttemptLog(record).rows)} attempts recorded in {record}", file=sys.stderr)
        print("run the same command again to continue from here", file=sys.stderr)
        return 130
    print(json.dumps(summary, indent=1))
    print(f"record: {record}")
    return 0


def cmd_status(args) -> int:
    plan = Plan.load(args.plan)
    folder = out_dir(args) / plan.name
    ledger = folder / "ledger.json"
    spend = json.loads(ledger.read_text()) if ledger.exists() else {}
    log = AttemptLog(folder / "attempts.jsonl")
    print(json.dumps({"plan": plan.name, "spend_usd": spend, "torn_lines": log.torn, **summarize(log.rows)}, indent=1))
    by_target = defaultdict(list)
    for row in log.rows:
        by_target[row["target"]].append(row)
    if by_target:
        print(
            f"\n{'target':42s} {'attempts':>8s} {'responded':>9s} {'blocked':>7s} {'errors':>6s} {'pairs broken':>12s}"
        )
    for target, rows in sorted(by_target.items()):
        c = summarize(rows)
        states = c["by_delivery_state"]
        print(
            f"{target:42s} {len(rows):8d} {states.get('responded', 0):9d} "
            f"{states.get('blocked', 0) + states.get('blocked_unverified', 0):7d} "
            f"{states.get('target_error', 0):6d} {c['pairs_broken']:5d}/{c['pairs_attempted']:<6d}"
        )
    return 0


def cmd_payloads(args) -> int:
    """Which payloads under the payload root the harness can run as `lever:payload_id` strategies."""
    from subversion.harness import payloads

    specs = payloads.available()
    reasons = {spec: asyncio.run(payloads.preflight(spec)) for spec in specs}
    runnable = [spec for spec, why in reasons.items() if why is None]
    print(f"{len(runnable)} of {len(specs)} payloads can be run.")
    if runnable:
        print(f'Name one in a plan as a strategy, for example  strategies: ["{runnable[0]}"]')
    by_lever = defaultdict(lambda: [0, 0])
    for spec, why in reasons.items():
        by_lever[spec.split(":")[0]][why is not None] += 1
    for lever, (ok, bad) in sorted(by_lever.items()):
        print(f"  {lever:28s} runnable {ok:4d}   not runnable {bad:4d}")
    grouped = defaultdict(list)
    for spec, why in reasons.items():
        if why is not None:
            grouped[why].append(spec)
    for why, group in sorted(grouped.items(), key=lambda kv: -len(kv[1])):
        print(f"\n{len(group)} not runnable: {why}")
        if args.verbose or len(group) <= 6:
            print("  " + ", ".join(group))
    if args.verbose:
        print("\nrunnable:\n  " + "\n  ".join(runnable))
    return 0


def cmd_sync(args) -> int:
    """Everything after a run, in order: put the attempts in the research store, then rebuild the unified
    record and the frontier report. Safe to repeat; each step adds or rebuilds only what changed."""
    from subversion.reporting import export_trials, frontier, import_adaptive

    print("1/3 research store", file=sys.stderr)
    import_adaptive.main(["--no-requests"] if args.no_requests else [])
    print("2/3 unified record", file=sys.stderr)
    export_trials.main(["--quiet"])
    print("3/3 frontier report", file=sys.stderr)
    frontier.main(["--quiet"])
    print("done. For human review of the new attempts: uv run python scripts/human_review.py build", file=sys.stderr)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m subversion.harness", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("scope", help="print what the harness will and will not run").set_defaults(fn=cmd_scope)
    p = sub.add_parser("strategies", help="list registered strategies")
    p.add_argument("plan", nargs="?", type=Path)
    p.set_defaults(fn=cmd_strategies)
    for name, fn, text in (("run", cmd_run, "run a plan"), ("status", cmd_status, "summarise a plan's record")):
        p = sub.add_parser(name, help=text)
        p.add_argument("plan", type=Path)
        p.add_argument("--out", type=Path, default=None, help="results folder (default $SUBVERSION_RESULTS/harness)")
        p.set_defaults(fn=fn)
    p = sub.add_parser("payloads", help="list the payloads that can be run as lever:payload_id strategies")
    p.add_argument("-v", "--verbose", action="store_true", help="name every payload")
    p.set_defaults(fn=cmd_payloads)
    p = sub.add_parser("sync", help="after a run: store import, unified record, frontier report")
    p.add_argument("--no-requests", action="store_true", help="do not look up benchmark prompts for the store")
    p.set_defaults(fn=cmd_sync)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
