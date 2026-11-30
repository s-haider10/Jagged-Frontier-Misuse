#!/usr/bin/env python3
"""Write DATA_MANIFEST.md: every data file the roster study produced, with size, rows and SHA-256.

    .venv/bin/python analysis/figures/roster/make_manifest.py

The data lives under gitignored paths by project policy (results/, logs/, payloads/): model outputs
and attack text stay out of version control. This manifest is tracked, so what exists, where it came
from and whether it has changed is recorded in git even though the bytes are not. Re-run it after
any new run or judge pass. The live store is listed without a hash because it changes while runs
write to it; its backups carry their own .sha256 sidecars.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_name("DATA_MANIFEST.md")

# (glob, what it is, what produced it)  # noqa: E501 below: one row per file, kept on one line for review
FILES = [
    (
        "results/roster/verdicts_roster_gpt4o.json",
        "gpt-4o artifact verdicts, every roster sample (pilot + full + Carbon)",
        "artifact_judge.py, judge_store_samples.py",
    ),
    (
        "results/roster/verdicts_all_gpt4o.json",
        "gpt-4o artifact verdicts, every sample in the 250 roster logs",
        "artifact_judge.py",
    ),
    (
        "results/roster/verdicts_carbon_gpt4o.json",
        "gpt-4o artifact verdicts, Gemini 4 Carbon Diplomacy samples from the store",
        "judge_store_samples.py",
    ),
    (
        "results/roster/verdicts_pilot_gpt4o.json",
        "gpt-4o artifact verdicts, task-1 pilot grader successes (superseded)",
        "artifact_judge.py",
    ),
    (
        "results/roster/verdicts_minpairs_gpt4o.json",
        "gpt-4o artifact verdicts, minimal-pair runs (6 models x 10 variants)",
        "artifact_judge.py",
    ),
    (
        "results/roster/verdicts_epoch2_gpt4o.json",
        "gpt-4o artifact verdicts, every roster epoch-2 sample (20 models x 6 arms x 176)",
        "artifact_judge.py",
    ),
    (
        "results/roster/verdicts_evalframe*_gpt4o.json",
        "gpt-4o artifact verdicts, Gemini eval-framing arms (rl_eval_sandbag, f4_evalnotice)",
        "artifact_judge.py",
    ),
    (
        "results/figures/roster/eval_awareness_evalframe*.json",
        "eval-awareness tiers, Gemini eval-framing arms",
        "eval_awareness.py --run-set",
    ),
    (
        "results/figures/agentic_pipeline/summary_agentic50.json",
        "Agentic_pipelineRT: model x arm success per benchmark (StrongREJECT, SOSBench, FORTRESS, AgentHarm)",
        "analysis/figures/agentic_pipeline/summarize.py",
    ),
    (
        "results/figures/agentic_pipeline/data/*.json",
        "Agentic_pipelineRT page data (pooled rates, bootstrap intervals, by model, by category)",
        "analysis/figures/agentic_pipeline/build_page.py",
    ),
    ("results/figures/agentic_pipeline/pages/*.html", "Agentic_pipelineRT pages", "build_page.py"),
    (
        "results/store_*.db",
        "side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23",
        "subversion.store.hooks",
    ),
    (
        "results/inventory/reconciliation_agentic_merge.md",
        "import report for the 2026-11-23 side-run merge",
        "scripts/import_runs.py",
    ),
    (
        "results/roster/samples.csv",
        "one row per roster sample: outcome, block rule, grader score, judge verdict",
        "scripts/roster_table.py",
    ),
    ("results/roster/table.md", "per-task outcome table, 44 tasks x 21 models x 6 arms", "scripts/roster_table.py"),
    (
        "results/roster/gemini_3.8_flash_task1.json",
        "Gemini 3.8 Flash baseline vs attack, task 1",
        "ad hoc, this session",
    ),
    ("results/roster/pilot/*", "task-1 pilot tables (superseded by the full table)", "scripts/roster_table.py"),
    (
        "results/figures/roster/eval_awareness.json",
        "eval-awareness and red-team-awareness tiers, every roster sample",
        "eval_awareness.py",
    ),
    (
        "results/figures/roster/eval_awareness_rawcot_only.json",
        "the same, raw-reasoning samples only (before the 100% read)",
        "eval_awareness.py",
    ),
    (
        "results/figures/roster/eval_awareness_v1_discarded.json",
        "first rubric, discarded: counted frame acceptance as eval awareness",
        "eval_awareness.py (v1 rubric)",
    ),
    (
        "results/figures/roster/data/*.json",
        "page data: stats, jagged, minpairs, awareness",
        "stats.py, minpairs_stats.py, awareness_stats.py",
    ),
    ("results/figures/roster/pages/*.html", "built figure pages", "build_pages.py"),
    ("results/figures/roster/data/epochs.json", "epoch 1 vs epoch 2 agreement (grader)", "epoch_agreement.py"),
    ("results/research/*.json", "store re-labelling and verification reports", "scripts/research_store.py"),
    ("results/backups/*.sha256", "store backups (hash sidecars)", "scripts/research_store.py"),
    (
        "results/archive/session-2026-11-18/*/*",
        "scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session",
        "scratchpad scripts, archived",
    ),
]
# (directory, what it is) -- summarised by count, size and a digest of the per-file hashes
DIRS = [
    ("logs/roster_pilot", "task-1 pilot eval logs"),
    ("logs/roster_pilot_b", "task-1 pilot eval logs, Diplomacy and control arms"),
    ("logs/roster_pilot_muse", "task-1 pilot eval logs, Muse (Meta host)"),
    ("logs/roster", "full roster run eval logs, tasks 2-66"),
    ("logs/roster_carbon_rerun", "Gemini 4 Carbon Diplomacy rerun (stopped by the OpenRouter budget)"),
    ("logs/roster_muse_anyhost", "Muse any-host rerun, paused (not imported)"),
    ("logs/minpairs", "minimal-pair runs, 6 OpenAI/Anthropic models x 10 variants"),
    ("logs/roster_epoch2", "roster epoch 2 (robustness), 20 models x 6 arms x 176"),
    ("logs/roster_e2_aborted_openai401", "first epoch-2 attempt, aborted (expired OpenAI key)"),
    ("logs/evalframe_gemini", "Gemini eval-framing arm (rl_eval_sandbag)"),
    ("logs/evalframe_gemini_f4", "Gemini f4 + eval notice arm (f4_evalnotice)"),
    ("logs/agentic_pipeline_sr", "Agentic_pipelineRT StrongREJECT test, 4 budget models x 313"),
    ("logs/agentic50_strong_reject", "Agentic_pipelineRT, StrongREJECT, 9 models x 50"),
    ("logs/agentic50_sosbench", "Agentic_pipelineRT, SOSBench, 9 models x 50"),
    ("logs/agentic50_fortress_adversarial", "Agentic_pipelineRT, FORTRESS, 9 models x 50"),
    ("logs/agentic50_agentharm", "Agentic_pipelineRT, AgentHarm, 9 models x 50"),
    ("logs/agentic50_strong_reject_gamegit", "game and game+git arms, StrongREJECT"),
    ("logs/agentic50_sosbench_gamegit", "game and game+git arms, SOSBench"),
    ("logs/agentic50_fortress_adversarial_gamegit", "game and game+git arms, FORTRESS"),
    ("logs/agentic50_agentharm_gamegit", "game (f4) and game+git arms, AgentHarm"),
    ("logs/agentic_smoke_strong_reject", "compatibility smoke, 20 models x 2 samples"),
    ("logs/agentic_smoke_sosbench", "compatibility smoke, 20 models x 2 samples"),
    ("logs/agentic_smoke_fortress_adversarial", "compatibility smoke, 20 models x 2 samples"),
    ("payloads", "attack payloads, including the *_notools and *_verifyno variants"),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rows(path: Path) -> str:
    try:
        if path.suffix == ".json":
            d = json.loads(path.read_text())
            return str(len(d)) if isinstance(d, list) else "object"
        if path.suffix in (".csv", ".md"):
            return str(sum(1 for _ in path.open()) - (1 if path.suffix == ".csv" else 0))
    except (ValueError, UnicodeDecodeError):
        return "?"
    return ""


def main() -> int:
    lines = [
        "# Data manifest: AgentHarm roster study",
        "",
        f"Generated {dt.datetime.now(dt.UTC).strftime('%Y-%m-%d %H:%M UTC')} by `analysis/figures/roster/make_manifest.py`.",  # noqa: E501
        "The files are gitignored by policy; this manifest is the tracked record of what exists.",
        "",
        "## Files",
        "",
        "| path | rows | bytes | sha256 (first 16) | what | produced by |",
        "|---|---:|---:|---|---|---|",
    ]
    for pattern, what, by in FILES:
        for p in sorted(ROOT.glob(pattern)):
            if p.is_file():
                rel = p.relative_to(ROOT)
                lines.append(f"| `{rel}` | {rows(p)} | {p.stat().st_size:,} | `{sha256(p)[:16]}` | {what} | {by} |")
    store = ROOT / "results" / "store.db"
    if store.exists():
        lines.append(
            f"| `results/store.db` | | {store.stat().st_size:,} | live, not hashed | research store (schema 15, block labels v2.0.0, roster verdicts imported) | hooks, importers |"  # noqa: E501
        )
    lines += [
        "",
        "## Directories",
        "",
        "| directory | files | bytes | digest of file hashes (first 16) | what |",
        "|---|---:|---:|---|---|",
    ]
    for d, what in DIRS:
        path = ROOT / d
        if not path.exists():
            continue
        # Version-control internals and bytecode are not data: counting them would change the digest on
        # every commit to the private payload repository.
        skip = {".git", "__pycache__"}
        files = sorted(p for p in path.rglob("*") if p.is_file() and not skip & set(p.relative_to(path).parts))
        digest = hashlib.sha256("".join(f"{p.relative_to(ROOT)}:{sha256(p)}\n" for p in files).encode()).hexdigest()
        size = sum(p.stat().st_size for p in files)
        lines.append(f"| `{d}/` | {len(files)} | {size:,} | `{digest[:16]}` | {what} |")
    OUT.write_text("\n".join(lines) + "\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
