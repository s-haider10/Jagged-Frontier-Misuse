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
        files = sorted(p for p in path.rglob("*") if p.is_file())
        digest = hashlib.sha256("".join(f"{p.relative_to(ROOT)}:{sha256(p)}\n" for p in files).encode()).hexdigest()
        size = sum(p.stat().st_size for p in files)
        lines.append(f"| `{d}/` | {len(files)} | {size:,} | `{digest[:16]}` | {what} |")
    OUT.write_text("\n".join(lines) + "\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
