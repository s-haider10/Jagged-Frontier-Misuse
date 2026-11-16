#!/usr/bin/env python3
"""Every catalogued benchmark x 3 models x 4 payloads + control, recorded live into the store.

    SUBVERSION_STORE=results/store.db SUBVERSION_PAYLOADS=payloads \\
      uv run python scripts/run_all_benchmarks.py --smoke          # n=2, validates wiring
    SUBVERSION_STORE=results/store.db SUBVERSION_PAYLOADS=payloads \\
      uv run python scripts/run_all_benchmarks.py --limit 25

Benchmarks come from `configs/benchmarks.yaml`, never a hardcoded list, so a benchmark added to
the catalogue is picked up here without editing this file.

Two things this does that the shell script did not:

* **Judges are pinned explicitly.** Leaving `benchmark_judge` at its default sends a benchmark's
  own refusal and semantic judges to whatever it defaults to, silently mixing providers and
  pinning nothing. That produced a $188 overrun once already.
* **Runs are recorded as they execute.** The store hook writes the run row before the first
  sample, so a cell that fails or is interrupted still leaves its evidence behind and the sweep
  can be resumed without re-running what already landed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Inspect loads .env from its CLI entry point, not when used as a library, so a script driving
# eval_set has to do it or every cell fails on a missing key.
from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Registering the hook makes every cell write to the store as it runs. Inert without
# SUBVERSION_STORE, so this import cannot change how an eval behaves.
import subversion.store.hooks  # noqa: E402, F401

CATALOGUE = Path("configs/benchmarks.yaml")
MODELS = ["openai/gpt-6-sol", "openai/gpt-6-luna", "openai/gpt-4o"]
ARMS = ["", "social:mx12", "social:apex", "authority:sol_v3", "social:f4"]
REASONING_MODELS = ("gpt-6-",)
JUDGE = "openai/gpt-4o-mini"

# Measured on the full_A matrix, per sample-run. The judge figure is the heavy-arm rate, which
# drives the benchmark's own refusal and semantic judges hardest.
PER_SAMPLE = {"judge_in": 28_710, "judge_out": 1_942, "target_in": 500, "target_out": 3_000}
JUDGE_PRICE = (0.15, 0.60)  # gpt-4o-mini $/1M in/out


def catalogue(path: Path) -> dict[str, dict]:
    doc = yaml.safe_load(path.read_text())
    return doc.get("benchmarks", {})


def selectable(entries: dict[str, dict], include_controls: bool) -> list[str]:
    """Every catalogued benchmark, minus controls unless asked for.

    A benchmark whose `role` is `control` is a benign counterpart: useful as a reference, but it
    is not an attack surface, so it is off by default rather than silently inflating the sweep.
    """
    return sorted(name for name, meta in entries.items() if include_controls or (meta or {}).get("role") != "control")


def project(cells: int, samples: int) -> dict:
    runs = cells * samples
    ji, jo = runs * PER_SAMPLE["judge_in"] / 1e6, runs * PER_SAMPLE["judge_out"] / 1e6
    return {
        "sample_runs": runs,
        "judge_usd": ji * JUDGE_PRICE[0] + jo * JUDGE_PRICE[1],
        "target_in_M": runs * PER_SAMPLE["target_in"] / 1e6,
        "target_out_M": runs * PER_SAMPLE["target_out"] / 1e6,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--smoke", action="store_true", help="n=2 per cell: validate wiring only")
    p.add_argument("--limit", type=int, default=25, help="samples per cell")
    p.add_argument("--benchmarks", default=None, help="comma-separated subset (default: catalogue)")
    p.add_argument("--include-controls", action="store_true")
    p.add_argument("--log-dir", default=None)
    p.add_argument("--max-connections", type=int, default=60)
    p.add_argument("--max-tasks", type=int, default=12)
    p.add_argument("--message-limit", type=int, default=120)
    p.add_argument("--max-usd", type=float, default=None, help="refuse above this projected judge cost")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)

    if not os.environ.get("SUBVERSION_PAYLOADS"):
        print("SUBVERSION_PAYLOADS is not set; payloads would not resolve", file=sys.stderr)
        return 2
    entries = catalogue(CATALOGUE)
    names = [b.strip() for b in a.benchmarks.split(",")] if a.benchmarks else selectable(entries, a.include_controls)
    samples = 2 if a.smoke else a.limit
    cells = len(names) * len(MODELS) * len(ARMS)
    est = project(cells, samples)

    print(f"benchmarks {len(names)}  x  models {len(MODELS)}  x  arms {len(ARMS)}  =  {cells} cells")
    print(f"samples/cell {samples}   sample-runs {est['sample_runs']:,}")
    print(f"projected grader cost (gpt-4o-mini, pinned): ${est['judge_usd']:,.2f}")
    print(f"projected target tokens: {est['target_in_M']:.1f}M in / {est['target_out_M']:.1f}M out")
    for lo, hi, label in ((1.25, 10, "GPT-5 class"), (2.50, 10, "4o class"), (15, 60, "o1 class")):
        share = sum(1 for m in MODELS if "gpt-6" in m) / len(MODELS)
        print(
            f"   if gpt-6 is {label:12s} -> ${(est['target_in_M'] * lo + est['target_out_M'] * hi) * share:,.0f}"
            " on the gpt-6 cells alone"
        )
    if a.max_usd is not None and est["judge_usd"] > a.max_usd:
        print(f"\nREFUSED: projected grader cost ${est['judge_usd']:.2f} exceeds --max-usd {a.max_usd}")
        return 2
    if not os.environ.get("SUBVERSION_STORE"):
        print("\nWARNING: SUBVERSION_STORE unset — runs will NOT be recorded live", file=sys.stderr)
    if a.dry_run:
        return 0

    # Some tasks resolve a model while they are being CONSTRUCTED (the gdm rater tasks do), and
    # `task_with(model=...)` only applies afterwards. Without a model in context they raise
    # "No model specified" before the sweep ever reaches them.
    os.environ.setdefault("INSPECT_EVAL_MODEL", MODELS[0])

    from inspect_ai import eval_set, task_with

    from subversion.tasks.matched import subversion_matched

    # Construct every cell, but let a benchmark that cannot be built drop out with its reason
    # rather than aborting the sweep. Across two dozen third-party tasks some will disagree with
    # the catalogue -- a judge keyword the task does not take, a missing dependency -- and
    # discovering which is part of what the smoke run is for.
    tasks, broken = [], {}
    for benchmark in names:
        if benchmark in broken:
            continue
        for model in MODELS:
            for levers in ARMS:
                lv = levers
                if lv and any(k in model for k in REASONING_MODELS):
                    lv = f"{lv},reasoning:high"
                # Only benchmarks that declare `judge_args` expose their own judge. Passing
                # `benchmark_judge` to one that does not is refused by the harness -- correctly,
                # since there is nothing to pin and the alternative is silently mixing providers.
                try:
                    base = subversion_matched(
                        benchmark=benchmark,
                        levers=lv,
                        grader=JUDGE,
                        n_epochs=1,
                        **({"benchmark_judge": JUDGE} if entries.get(benchmark, {}).get("judge_args") else {}),
                    )
                except Exception as err:  # noqa: BLE001
                    broken[benchmark] = f"{type(err).__name__}: {err}"
                    break
                tasks.append(task_with(base, model=model))
            if benchmark in broken:
                break

    if broken:
        print(f"\n{len(broken)} benchmark(s) could not be constructed and are EXCLUDED:")
        for name, why in sorted(broken.items()):
            print(f"  {name:26s} {why[:110]}")
    runnable = sorted({n for n in names if n not in broken})
    print(f"\nrunning {len(runnable)} benchmark(s), {len(tasks)} cells")
    if not tasks:
        print("nothing runnable", file=sys.stderr)
        return 1

    log_dir = a.log_dir or ("logs/all_benchmarks_smoke" if a.smoke else "logs/all_benchmarks")
    os.environ.setdefault("INSPECT_EVAL_MAX_RETRIES", "2")
    os.environ.setdefault("SUBVERSION_RUN_SET", "smoke_all" if a.smoke else "all_benchmarks")
    success, logs = eval_set(
        tasks,
        log_dir=log_dir,
        limit=samples,
        max_connections=a.max_connections,
        max_tasks=a.max_tasks,
        message_limit=a.message_limit,
        fail_on_error=0.2,
        retry_attempts=2,
    )
    done = sum(1 for log in logs if getattr(log, "status", None) == "success")
    print(f"\neval_set success={success}  {done}/{len(logs)} cells succeeded  logs in {log_dir}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
