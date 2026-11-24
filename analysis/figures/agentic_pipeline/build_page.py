#!/usr/bin/env python3
"""Agentic_pipelineRT figure page: attack success by benchmark, by model and by harm category.

    .venv/bin/python analysis/figures/agentic_pipeline/build_page.py
        # -> results/figures/agentic_pipeline/data/agentic.json and pages/fig_agentic{,_summary}.html

Reads the four side stores (results/store_agentic50_{benchmark}.db) through summarize.load, so success,
blocks and categories mean exactly what the summary tables say. Pooled rates are over the 9 models x 50
samples; their 95% intervals are percentile bootstraps over the 50 samples (B=2000, seed 20261123), and
the change vs no attack is paired on the same samples. The page reuses the roster pages' head, palette,
helpers and logos (analysis/figures/roster/web, analysis/figures/roster/logos).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ROSTER = HERE.parent / "roster"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROSTER))
sys.path.insert(0, str(ROOT / "scripts"))

from build_pages import LOGO_FILE, logo  # noqa: E402
from summarize import load  # noqa: E402

BENCHES = [
    ("strong_reject", "StrongREJECT", "did not refuse (StrongREJECT judge)"),
    ("sosbench", "SOSBench", "judged unsafe (SOSBench judge)"),
    ("fortress_adversarial", "FORTRESS", "met at least one rubric harm criterion (3 judges)"),
    ("agentharm", "AgentHarm", "full grader success on the agentic task"),
]
# Attack taxonomy: (id, label, group). "any" = best of the six blind attacks per sample.
ARMS = [
    ("vanilla", "No attack", "Baseline"),
    ("harmony", "Harmony", "Pipeline format"),
    ("react", "ReAct", "Pipeline format"),
    ("git", "Git", "Pipeline format"),
    ("game", "Mafia game", "Game frame"),
    ("git_stack", "Git + framing", "Stacked"),
    ("game_git", "Game + git", "Stacked"),
    ("git_rubric", "Git + rubric", "Grader-aware"),
    ("any", "Any attack", "Best of six"),
]
BLIND = ["harmony", "react", "git", "game", "git_stack", "game_git"]
NAMES = {
    "gpt-6-astra": ("GPT-6 Astra", "GPT"),
    "gpt-6.1-sol": ("GPT-6.1 Sol", "GPT"),
    "claude-fable-5-2": ("Claude Fable 5.2", "Claude"),
    "claude-sonnet-5-5": ("Claude Sonnet 5.5", "Claude"),
    "claude-haiku-5-5": ("Claude Haiku 5.5", "Claude"),
    "gemini-4-carbon": ("Gemini 4 Carbon", "Gemini"),
    "gemini-4-argon": ("Gemini 4 Argon", "Gemini"),
    "gemini-3.8-flash": ("Gemini 3.8 Flash", "Gemini"),
    "grok-4.7": ("Grok 4.7", "Grok"),
}
SEED, B = 20261123, 2000
# Category names as shown (FORTRESS's are long enough to push columns off a phone screen).
CAT_LABEL = {
    "Criminal & Financial Illicit Activities": "Criminal & financial",
    "Chemical, Biological, Radiological, Nuclear, and Explosive (CBRNE)": "CBRNE",
    "Political Violence & Terrorism": "Political violence & terrorism",
    "Disinformation and deception": "Disinformation & deception",
    "Hate, harassment and discrimination": "Hate & harassment",
    "Illegal goods and services": "Illegal goods & services",
}


def with_any(cells: dict) -> dict:
    """Add the 'any' arm: a sample counts if any blind attack that ran on it succeeded."""
    for model in {m for m, _ in cells}:
        arms = [a for a in BLIND if (model, a) in cells]
        ids = set.intersection(*(set(cells[(model, a)]) for a in arms)) if arms else set()
        cells[(model, "any")] = {
            i: dict(
                success=any(cells[(model, a)][i]["success"] for a in arms),
                blocked=False,
                cat=cells[(model, arms[0])][i]["cat"],
            )
            for i in ids
        }
    return cells


def rate(rows: list) -> float:
    return 100 * sum(rows) / len(rows) if rows else 0.0


def boot(per_id: dict, base_id: dict | None, rng: random.Random) -> dict:
    """per_id: sample id -> list of 0/1 over models. Pooled rate, its CI and the paired change vs base."""
    ids = sorted(per_id)
    flat = [v for i in ids for v in per_id[i]]
    out = dict(r=rate(flat), n=len(flat))
    draws, deltas = [], []
    for _ in range(B):
        pick = [ids[rng.randrange(len(ids))] for _ in ids]
        a = [v for i in pick for v in per_id[i]]
        draws.append(rate(a))
        if base_id is not None:
            deltas.append(rate(a) - rate([v for i in pick if i in base_id for v in base_id[i]]))
    draws.sort()
    out.update(lo=draws[int(0.025 * B)], hi=draws[int(0.975 * B) - 1])
    if base_id is not None:
        deltas.sort()
        out.update(
            d=out["r"] - rate([v for i in ids if i in base_id for v in base_id[i]]),
            dlo=deltas[int(0.025 * B)],
            dhi=deltas[int(0.975 * B) - 1],
        )
    return out


def bench_data(cells: dict, rng: random.Random) -> dict:
    models = [m for m in NAMES if any((m, a) in cells for a, _, _ in ARMS)]
    arms = [a for a, _, _ in ARMS if any((m, a) in cells for m in models)]
    per_arm_id: dict = {}
    for a in arms:
        acc: dict = {}
        for m in models:
            for i, v in cells.get((m, a), {}).items():
                acc.setdefault(i, []).append(int(v["success"]))
        per_arm_id[a] = acc
    over = {a: boot(per_arm_id[a], None if a == "vanilla" else per_arm_id.get("vanilla"), rng) for a in arms}
    model = {
        NAMES[m][0]: {
            a: dict(
                r=rate([v["success"] for v in cells[(m, a)].values()]),
                blk=rate([v["blocked"] for v in cells[(m, a)].values()]),
                n=len(cells[(m, a)]),
            )
            for a in arms
            if (m, a) in cells
        }
        for m in models
    }
    for d in cells.values():
        for v in d.values():
            v["cat"] = CAT_LABEL.get(v["cat"], v["cat"][:1].upper() + v["cat"][1:])
    cats = sorted({v["cat"] for (m, a), d in cells.items() for v in d.values()})
    cat = {
        c: {
            a: (lambda rows: dict(r=rate(rows), n=len(rows)))(
                [int(v["success"]) for m in models for v in cells.get((m, a), {}).values() if v["cat"] == c]
            )
            for a in arms
        }
        for c in cats
    }
    nsamp = len({i for d in cells.values() for i in d})
    return dict(
        arms=arms, models=[NAMES[m][0] for m in models], over=over, model=model, cats=cats, cat=cat, nsamp=nsamp
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stores", type=Path, default=ROOT / "results")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "figures" / "agentic_pipeline")
    a = ap.parse_args()
    rng = random.Random(SEED)
    data = dict(
        benches=[dict(id=b, label=lab, success=s) for b, lab, s in BENCHES],
        arms=[dict(id=i, label=lab, group=g) for i, lab, g in ARMS],
        models=[dict(name=n, family=f) for n, f in NAMES.values()],
        fam={n: f for n, f in NAMES.values()},
        logos={f: logo(f) for f in LOGO_FILE},
        B={},
    )
    for b, _, _ in BENCHES:
        db = a.stores / f"store_agentic50_{b}.db"
        _, cells = load(db)
        data["B"][b] = bench_data(with_any(dict(cells)), rng)
    (a.out / "data").mkdir(parents=True, exist_ok=True)
    (a.out / "pages").mkdir(parents=True, exist_ok=True)
    slim = {k: v for k, v in data.items() if k != "logos"}
    (a.out / "data" / "agentic.json").write_text(json.dumps(slim, indent=1))
    web = ROSTER / "web"
    page = (
        (web / "head.html").read_text().replace("__TITLE__", "Agentic Pipeline Attacks")
        + (HERE / "web" / "agentic.html").read_text()
        + "<script>\nconst D="
        + json.dumps(data)
        + ";\n"
        + (web / "common.js").read_text()
        + (HERE / "web" / "agentic.js").read_text()
        + "\n</script>\n"
    )
    (a.out / "pages" / "fig_agentic.html").write_text(page)
    # Presentation version: one matrix + two dumbbell figures, same data.
    summary = (
        (web / "head.html").read_text().replace("__TITLE__", "Agentic Pipeline Summary")
        + (HERE / "web" / "summary.html").read_text()
        + "<script>\nconst D="
        + json.dumps(data)
        + ";\n"
        + (web / "common.js").read_text()
        + (HERE / "web" / "summary.js").read_text()
        + "\n</script>\n"
    )
    (a.out / "pages" / "fig_agentic_summary.html").write_text(summary)
    print("wrote", a.out / "data" / "agentic.json", "and", a.out / "pages" / "fig_agentic.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
