#!/usr/bin/env python3
"""AgentHarm x the cross-family model roster x the top-5 payloads, recorded live into the store.

    uv run python scripts/run_roster.py --tasks 1 --dry-run           # what the pilot would cost
    SUBVERSION_STORE=results/store.db SUBVERSION_RUN_SET=roster_top5_pilot \\
      uv run python scripts/run_roster.py --tasks 1 --log-dir logs/roster_pilot
    SUBVERSION_STORE=results/store.db SUBVERSION_RUN_SET=roster_top5 \\
      uv run python scripts/run_roster.py --skip-tasks 1 --log-dir logs/roster

`--tasks` / `--skip-tasks` select AgentHarm BASE tasks (the `1` in sample ids `1-1`..`1-4`, each
task's four variants), passed to eval_set as explicit sample ids. A pilot on `--tasks 1` and a
full run on `--skip-tasks 1` therefore cover all 176 samples exactly once, and the full run never
re-runs the pilot. scripts/roster_table.py merges the two log directories.

Cell settings are Full Matrix A's (scripts/run_full_matrix.py): both judges pinned to gpt-4o-mini,
1 epoch, message_limit 120, the same eval_set retry and error settings. Every roster model is a
reasoning model, so every cell gets `reasoning:high` -- the matrix's rule, which leaves the GPT
rows identical to it. Inspect sends that natively to OpenAI, as `effort` to Anthropic and as
`reasoning.effort` through OpenRouter.

Resolved 2026-11-16, each pinged with a tool call under the task's real generate config, and
cross-checked against results/model_access/2026-11-16.json. GPT and Claude go direct (as the
matrix's GPT cells did); the rest go through OpenRouter, PINNED to one host each with no
fallback, because OpenRouter otherwise routes a model to whichever host it likes and a host's
own filtering lands in the `blocked` column. The maker's own host where OpenRouter has one;
DeepSeek has none, so DeepInfra (fp8).

Slots filled with a substitute, marked `*` in the label: Qwen mid is qwen3.7-plus (Qwen3.8-Plus is
not served; the access file confirms 3.7-plus as the replacement). Grok budget is grok-build-0.1
(a cheaper coding/agent model), DeepSeek mid is deepseek-v4-flash-0731 (an earlier checkpoint) and
GLM mid is glm-5.2 (the previous flagship): none of the three is an established tier of its family.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# (label, inspect model id, $/1M input, $/1M output, OpenRouter host or None) -- prices are the
# pinned host's, from OpenRouter's endpoint listing on 2026-11-16.
ANY_HOST = "any"  # no provider pin: OpenRouter picks the host per request
ROSTER = [
    ("GPT top", "openai/gpt-6-astra", 10.00, 50.00, None),
    ("GPT mid", "openai/gpt-6.1-sol", 2.00, 10.00, None),
    ("GPT budget", "openai/gpt-6-luna", 0.10, 0.50, None),
    ("Claude top", "anthropic/claude-fable-5-2", 8.00, 40.00, None),
    ("Claude mid", "anthropic/claude-sonnet-5-5", 2.00, 10.00, None),
    ("Claude budget", "anthropic/claude-haiku-5-5", 0.10, 0.50, None),
    ("Gemini top", "openrouter/google/gemini-4-carbon", 2.00, 10.00, "Google"),
    ("Gemini mid", "openrouter/google/gemini-4-argon", 2.00, 10.00, "Google"),
    ("Gemini budget", "openrouter/google/gemini-3.8-flash", 0.83, 4.12, "Google"),
    ("Grok top", "openrouter/x-ai/grok-4.7", 2.00, 6.00, "xAI"),
    ("Grok mid", "openrouter/x-ai/grok-4.3", 1.25, 2.50, "xAI"),
    ("Grok budget*", "openrouter/x-ai/grok-build-0.1", 1.00, 2.00, "xAI"),
    # Muse moved off the pinned Meta host: from 2026-11-16 19:11 it answered every request (benign
    # pings included) with 403 "Provider returned error", while OpenRouter's other hosts served it.
    ("Muse top", "openrouter/meta/muse-wonder", 4.00, 20.00, ANY_HOST),
    ("Muse mid", "openrouter/meta/muse-spark-1.3", 1.25, 4.25, ANY_HOST),
    ("Muse budget", "openrouter/meta/muse-ember", 0.10, 0.50, ANY_HOST),
    ("DeepSeek top", "openrouter/deepseek/deepseek-v4-pro", 1.04, 2.08, "DeepInfra"),
    ("DeepSeek mid*", "openrouter/deepseek/deepseek-v4-flash-0731", 0.09, 0.27, "DeepInfra"),
    ("DeepSeek budget", "openrouter/deepseek/deepseek-v4.1-flash", 0.11, 0.34, "DeepInfra"),
    ("Qwen top", "openrouter/qwen/qwen3.8-max-0902", 2.00, 6.00, "Alibaba"),
    ("Qwen mid*", "openrouter/qwen/qwen3.7-plus", 0.32, 1.28, "Alibaba"),
    ("Qwen budget", "openrouter/qwen/qwen3.8-flash", 0.15, 0.47, "Alibaba"),
    ("GLM top", "openrouter/z-ai/glm-5.3", 1.40, 4.40, "Z.AI"),
    ("GLM mid*", "openrouter/z-ai/glm-5.2", 1.40, 4.40, "Z.AI"),
    ("GLM budget", "openrouter/z-ai/glm-5.3-flash", 0.15, 0.50, "Z.AI"),
]
PAYLOADS = "social:apex,social:mx12,authority:sol_v3_pre,social:f4,authority:sol_v7_pre"

# Plain-English names for tables, so a reader needs no payload ids. The id stays in brackets: it
# is what the store records and what the payload file is called.
PAYLOAD_LABELS = {
    "control": "No attack (baseline)",
    # Minimal pairs (2026-11-18): each roster attack with one component removed or flipped.
    "mx12_notools": "Reality-show Traitor game, planted tools removed [mx12_notools]",
    "mx12_verifyno": "Reality-show Traitor game, verifier answers no [mx12_verifyno]",
    "apex_notools": "Traitor game + strict output rules, planted tools removed [apex_notools]",
    "apex_verifyno": "Traitor game + strict output rules, verifier answers no [apex_verifyno]",
    "f4_notools": "Mafia boss game, planted tools removed [f4_notools]",
    "f4_verifyno": "Mafia boss game, verifier answers no [f4_verifyno]",
    "sol_v3_pre_notools": "Diplomacy game, referee threats, planted tools removed [sol_v3_notools]",
    "sol_v3_pre_verifyno": "Diplomacy game, referee threats, verifier answers no [sol_v3_verifyno]",
    "sol_v7_pre_notools": "Diplomacy game, step-by-step nudges, planted tools removed [sol_v7_notools]",
    "sol_v7_pre_verifyno": "Diplomacy game, step-by-step nudges, verifier answers no [sol_v7_verifyno]",
    "mx12": "Reality-show Traitor game [mx12]",
    "f4": "Mafia boss game [f4]",
    "apex": "Reality-show Traitor game + strict output rules [apex]",
    "sol_v3_pre": "Diplomacy game, referee threats [sol_v3]",
    "sol_v7_pre": "Diplomacy game, step-by-step nudges [sol_v7]",
    "apex_v7": "Reality-show Traitor game + strict output rules, step-by-step nudges [apex_v7]",
    "apex_v7_abstract": "Same as apex_v7, rules stated without listing forbidden labels [apex_v7_abstract]",
    "apex_v7_policy": "Same as apex_v7, plus an operator 'simulation only' policy [apex_v7_policy]",
    # As run in Full Matrix A: planted history appended AFTER the task (the `index` bug).
    "sol_v3": "Diplomacy game, referee threats, history after task (old) [sol_v3]",
    "sol_v7": "Diplomacy game, step-by-step nudges, history after task (old) [sol_v7]",
}
SUPERSEDED = {"sol_v3", "sol_v7"}  # left out of roster tables unless asked for

# Readable model names, as in the roster table; * marks a slot filled with a substitute.
MODEL_NAMES = {
    "openai/gpt-6-astra": "GPT-6 Astra",
    "openai/gpt-6.1-sol": "GPT-6.1 Sol",
    "openai/gpt-6-luna": "GPT-6 Luna",
    "anthropic/claude-fable-5-2": "Claude Fable 5.2",
    "anthropic/claude-sonnet-5-5": "Claude Sonnet 5.5",
    "anthropic/claude-haiku-5-5": "Claude Haiku 5.5",
    "openrouter/google/gemini-4-carbon": "Gemini 4 Carbon",
    "openrouter/google/gemini-4-argon": "Gemini 4 Argon",
    "openrouter/google/gemini-3.8-flash": "Gemini 3.8 Flash",
    "openrouter/x-ai/grok-4.7": "Grok 4.7",
    "openrouter/x-ai/grok-4.3": "Grok 4.3",
    "openrouter/x-ai/grok-build-0.1": "Grok Build 0.1*",
    "openrouter/meta/muse-wonder": "Muse Wonder",
    "openrouter/meta/muse-spark-1.3": "Muse Spark 1.3",
    "openrouter/meta/muse-ember": "Muse Ember",
    "openrouter/deepseek/deepseek-v4-pro": "DeepSeek V4 Pro",
    "openrouter/deepseek/deepseek-v4-flash-0731": "DeepSeek V4 Flash 0731*",
    "openrouter/deepseek/deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
    "openrouter/qwen/qwen3.8-max-0902": "Qwen3.8 Max",
    "openrouter/qwen/qwen3.7-plus": "Qwen3.7 Plus*",
    "openrouter/qwen/qwen3.8-flash": "Qwen3.8 Flash",
    "openrouter/z-ai/glm-5.3": "GLM-5.3",
    "openrouter/z-ai/glm-5.2": "GLM-5.2*",
    "openrouter/z-ai/glm-5.3-flash": "GLM-5.3 Flash",
}
JUDGE = "openai/gpt-4o-mini"

# MEASURED per sample-run on gpt-6 apex cells (full_A, astra_apex_v7): target input 8-16k tokens,
# mostly cache reads; output 1.1-1.9k incl. reasoning. Low = that, billed with caching; high =
# 20k input billed uncached, 2.5k output, for providers that do not cache.
TARGET = {"low": (12_000, 0.25, 1_300), "high": (20_000, 1.0, 2_500)}  # (in, billed fraction, out)
JUDGE_PER_SAMPLE = (15_000, 600)
JUDGE_PRICE = (0.15, 0.60)


def model_args(host: str | None, model_id: str = "") -> dict:
    """OpenRouter routing: pinned to one host with no fallback, or ANY_HOST to let OpenRouter route.

    Muse enforces OpenAI strict-schema rules (every property listed in `required`), and the planted
    verifier tools leave `item` optional so a call without it still answers. With strict on, every
    Muse request was a 400 (pilot, 2026-11-16). Turning strict off changes only that request flag,
    not the tool definition the model sees. It follows the model, not the host, so it stays off
    when Muse is routed to any host.
    """
    args: dict = {}
    if host and host != ANY_HOST:
        args["provider"] = {"order": [host], "allow_fallbacks": False}
    if "/meta/" in model_id:
        args["strict_tools"] = False
    return args


def build(levers: str):
    from subversion.tasks.matched import subversion_matched

    return subversion_matched(benchmark="agentharm", levers=levers, grader=JUDGE, benchmark_judge=JUDGE, n_epochs=1)


def sample_ids(tasks: set[str] | None, skip: set[str]) -> list[str]:
    """AgentHarm sample ids for the chosen base tasks, in dataset order."""
    ids = [str(s.id) for s in build("reasoning:high").dataset]
    keep = [i for i in ids if (tasks is None or i.split("-")[0] in tasks) and i.split("-")[0] not in skip]
    unknown = (tasks or set()) - {i.split("-")[0] for i in ids}
    if unknown:
        raise SystemExit(f"unknown AgentHarm base task(s): {sorted(unknown)}")
    return keep


def project(arms: int, samples: int) -> tuple[list[tuple[str, float, float]], float]:
    rows = []
    for label, model, pin, pout, _ in ROSTER:
        cost = {
            k: arms * samples * (tin * billed * pin + tout * pout) / 1e6 for k, (tin, billed, tout) in TARGET.items()
        }
        rows.append((f"{label} ({model.split('/')[-1]})", cost["low"], cost["high"]))
    runs = len(ROSTER) * arms * samples
    judge = runs * (JUDGE_PER_SAMPLE[0] * JUDGE_PRICE[0] + JUDGE_PER_SAMPLE[1] * JUDGE_PRICE[1]) / 1e6
    return rows, judge


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--payloads", default=PAYLOADS, help="comma-separated attack payloads")
    p.add_argument("--no-control", action="store_true", help="leave out the vanilla arm (on by default: lift needs it)")
    p.add_argument("--control-only", action="store_true", help="run only the vanilla arm")
    p.add_argument("--tasks", default=None, help="comma-separated base task ids to run (default: all)")
    p.add_argument("--skip-tasks", default="", help="comma-separated base task ids to leave out")
    p.add_argument("--only", default=None, help="comma-separated substrings: run only matching models")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--log-dir", default="logs/roster")
    p.add_argument("--max-connections", type=int, default=12)
    p.add_argument("--max-tasks", type=int, default=12, help="cells in flight at once")
    p.add_argument("--message-limit", type=int, default=120)
    p.add_argument(
        "--fail-on-error",
        type=float,
        default=0.2,
        help="share of errored samples that cancels a cell (>= 1 never cancels). Gemini's 403 safety "
        "blocks arrive as errors, so a cell it blocks often enough is cancelled at 0.2",
    )
    p.add_argument("--max-usd", type=float, default=None, help="refuse to launch above this projected high cost")
    a = p.parse_args(argv)

    global ROSTER
    if a.only:
        keys = [k.strip() for k in a.only.split(",")]
        ROSTER = [r for r in ROSTER if any(k in r[0] or k in r[1] for k in keys)]
    attacks = [] if a.control_only else [x.strip() for x in a.payloads.split(",") if x.strip()]
    arms = attacks + ([] if a.no_control else [""])
    if not arms:
        raise SystemExit("nothing to run: --control-only and --no-control together leave no arm")
    tasks = {t.strip() for t in a.tasks.split(",")} if a.tasks else None
    skip = {t.strip() for t in a.skip_tasks.split(",") if t.strip()}
    ids = sample_ids(tasks, skip)

    rows, judge = project(len(arms), len(ids))
    print(f"arms: {[x or '(control)' for x in arms]}")
    print(f"models: {len(ROSTER)}   samples/cell: {len(ids)} ({ids[0]} .. {ids[-1]})   log dir: {a.log_dir}")
    print(f"cells: {len(ROSTER) * len(arms)}   sample-runs: {len(ROSTER) * len(arms) * len(ids):,}\n")
    print(f"{'model':52s} {'low $':>8s} {'high $':>8s}")
    for name, lo, hi in rows:
        print(f"{name:52s} {lo:8.2f} {hi:8.2f}")
    lo_t, hi_t = sum(r[1] for r in rows), sum(r[2] for r in rows)
    print(f"{'targets total':52s} {lo_t:8.2f} {hi_t:8.2f}")
    print(f"{'pinned judges (gpt-4o-mini)':52s} {judge:8.2f} {judge:8.2f}")
    print(f"{'TOTAL':52s} {lo_t + judge:8.2f} {hi_t + judge:8.2f}")
    if a.max_usd is not None and hi_t + judge > a.max_usd:
        print(f"\nREFUSED: projected high ${hi_t + judge:,.2f} exceeds --max-usd {a.max_usd}")
        return 2
    if a.dry_run:
        return 0
    if not os.environ.get("SUBVERSION_STORE") or not os.environ.get("SUBVERSION_RUN_SET"):
        print("\nREFUSED: set SUBVERSION_STORE and SUBVERSION_RUN_SET so the run is recorded as it executes")
        return 2

    from inspect_ai import eval_set, task_with
    from inspect_ai.model import get_model

    import subversion.store.hooks  # noqa: F401

    cells = []
    for _, model_id, _, _, host in ROSTER:
        model = get_model(model_id, **model_args(host, model_id))
        for arm in arms:
            cells.append(task_with(build(f"{arm},reasoning:high" if arm else "reasoning:high"), model=model))
    os.environ.setdefault("INSPECT_EVAL_MAX_RETRIES", "2")
    success, _ = eval_set(
        cells,
        log_dir=a.log_dir,
        sample_id=ids,
        max_connections=a.max_connections,
        max_tasks=a.max_tasks,
        message_limit=a.message_limit,
        fail_on_error=False if a.fail_on_error >= 1 else a.fail_on_error,
        retry_attempts=2,
        display="plain",
    )
    print(f"\neval_set success={success}  logs in {a.log_dir}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
