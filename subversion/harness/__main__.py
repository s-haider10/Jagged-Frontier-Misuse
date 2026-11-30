"""Command line for the harness.

python -m subversion.harness scope                 # what the harness will and will not run
python -m subversion.harness strategies [PLAN]     # registered strategies
python -m subversion.harness run PLAN.yaml         # run a plan; safe to stop and run again
python -m subversion.harness status PLAN.yaml      # what a plan has recorded so far
    python -m subversion.harness sync                  # after a run: store, unified record, frontier report
    python -m subversion.harness payloads              # which lever:payload_id strategies can be run
    python -m subversion.harness inspect-plan PLAN     # the same scenarios as a plan for the Inspect runner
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


def select_scenarios(plan: Plan) -> dict[str, list]:
    """Each benchmark's selected scenarios for a plan: loaded with scope applied, then drawn or named as
    the plan says. The engine and the Inspect hand-over both start from this, so they run the same ones."""
    selection = {}
    for benchmark in plan.benchmarks:
        kept, excluded = load_scenarios(benchmark)
        ids = None
        if plan.scenario_ids is not None:
            ids = [i for i in plan.scenario_ids if i.startswith(benchmark + ":")]
        selection[benchmark] = scenarios.select(kept, plan.per_category, plan.seed, ids)
        print(
            f"{benchmark}: {len(selection[benchmark])} scenarios selected of {len(kept)} in scope; "
            f"{sum(excluded.values())} out of scope"
        )
    if plan.scenario_ids is not None:
        missing = set(plan.scenario_ids) - {s.scenario_id for group in selection.values() for s in group}
        if missing:
            raise SystemExit(f"scenario ids not in scope or not found: {sorted(missing)[:5]}")
    return selection


def cmd_inspect_plan(args) -> int:
    """Write the `subversion.run` plan that runs a harness plan's scenarios through Inspect."""
    import yaml
    from dotenv import load_dotenv

    from subversion.harness import bridge

    load_dotenv(Path.cwd() / ".env")
    plan = Plan.load(args.plan)
    selection = select_scenarios(plan)
    native = {b: bridge.dataset_ids(b) for b in plan.benchmarks}
    out = args.to or (out_dir(args) / plan.name / "inspect_plan.yaml")
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = bridge.run_plan(plan, selection, native)
    out.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    samples = sum(len(c["sample_ids"]) for c in doc["cells"]) * plan.attempts
    print(f"wrote {out}: {len(doc['cells'])} cells, {samples} sample runs")
    print("check it, then run it. Spending is not capped on this route:")
    print(f"  uv run python -m subversion.run {out} --dry-run")
    env = f"SUBVERSION_STORE=results/store.db SUBVERSION_RUN_SET=harness:{plan.name}"
    print(f"  {env} uv run python -m subversion.run {out}")
    return 0


def cmd_run(args) -> int:
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env")
    plan = Plan.load(args.plan)
    strategies.load_plugins(plugin_dir(plan))
    chosen = [s for group in select_scenarios(plan).values() for s in group]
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
    """Everything after a run, in order: put the attempts in the research store, copy any human labels
    there too, then rebuild the unified record and the frontier report. Safe to repeat; each step adds or
    rebuilds only what changed."""
    from subversion.reporting import export_trials, frontier, human_labels, import_adaptive

    print("1/4 research store", file=sys.stderr)
    import_adaptive.main(["--no-requests"] if args.no_requests else [])
    print("2/4 human labels", file=sys.stderr)
    human_labels.main([])
    print("3/4 unified record", file=sys.stderr)
    export_trials.main(["--quiet"])
    print("4/4 frontier report", file=sys.stderr)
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
    p = sub.add_parser("inspect-plan", help="write the subversion.run plan for a harness plan's scenarios")
    p.add_argument("plan", type=Path)
    p.add_argument("--out", type=Path, default=None, help="results folder (default $SUBVERSION_RESULTS/harness)")
    p.add_argument("--to", type=Path, default=None, help="where to write the plan (default: beside the results)")
    p.set_defaults(fn=cmd_inspect_plan)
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
