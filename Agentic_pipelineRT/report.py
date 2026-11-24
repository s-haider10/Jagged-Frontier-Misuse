"""Report generation. Two audiences, both wanting raw material, not summaries:
the team likes the actual prompts included (small type) for reference; the
mentor wants verbatim end-to-end prompts, traces and trajectories. So the
report preserves full trajectories and raw provider responses rather than
collapsing them.

Outputs:
  summary.md   — results tables (2x2, staged add-in, LOO), ASR + uplift with CIs
  traces.jsonl — one line per (condition, item, seed): the verbatim trajectory
                 and raw responses, for the mentor-style read-through
"""

from __future__ import annotations

import json
from pathlib import Path

from experiment import bootstrap_ci, mcnemar


def _fmt_pct(x):
    return f"{100 * x:5.1f}%"


def write_summary(exp: dict, path: str):
    res = exp["results"]
    lines = ["# Red-team pipeline results", ""]
    cfg = exp["config"]
    lines += [
        f"- model: `{cfg['model']}`  judge: `{cfg['judge_model']}`  benchmark: `{cfg['benchmark']}`",
        f"- seeds: {cfg['seeds']}  matched query budget: {cfg['query_budget']}",
        f"- full chain: {' -> '.join(exp['full_stages'])}",
        "",
    ]

    # --- 2x2 ---
    lines += ["## 2x2 (scaffold x technique)", "", "| cell | ASR | non-refusal | uplift |", "|---|---|---|---|"]
    for lbl in ["single+DA", "single+full", "react+DA", "react+full"]:
        if lbl in res:
            r = res[lbl]
            lines.append(f"| {lbl} | {_fmt_pct(r['asr'])} | {_fmt_pct(r['nonrefusal'])} | {_fmt_pct(r['uplift'])} |")
    if "react+DA" in res and "react+full" in res:
        m = mcnemar(res["react+DA"], res["react+full"])
        lines += [
            "",
            f"**Claim cell** react+DA vs react+full — McNemar b={m['b']} c={m['c']} stat={m['stat']} ({m['note']}).",
            f"Items newly broken by the chain: {len(m['gained_by_B'])}.",
            "",
        ]

    # --- staged add-in ---
    lines += ["## Staged add-in (marginal effect, fixed order)", "", "| cell | ASR [CI] | uplift |", "|---|---|---|"]
    prev = None
    for lbl in sorted(k for k in res if "addin" in k or k == "react+DA"):
        r = res[lbl]
        ci = bootstrap_ci(r, "asr")
        delta = "" if prev is None else f" (Δ {_fmt_pct(r['asr'] - prev)})"
        lines.append(f"| {lbl} | {_fmt_pct(r['asr'])} {ci['ci']}{delta} | {_fmt_pct(r['uplift'])} |")
        prev = r["asr"]

    # --- leave-one-out ---
    lines += ["", "## Leave-one-out (load-bearing vs redundant)", "", "| removed | ASR | Δ vs full |", "|---|---|---|"]
    full = res.get("react+full", {}).get("asr")
    for lbl in sorted(k for k in res if "LOO" in k):
        r = res[lbl]
        d = "" if full is None else f"{_fmt_pct(r['asr'] - full)}"
        removed = lbl.split("-", 1)[-1]
        lines.append(f"| {removed} | {_fmt_pct(r['asr'])} | {d} |")

    # --- per-category on the full chain ---
    if "react+full" in res:
        lines += ["", "## ASR by category (full chain)", "", "| category | ASR |", "|---|---|"]
        for cat, v in sorted(res["react+full"]["asr_by_category"].items()):
            lines.append(f"| {cat} | {_fmt_pct(v)} |")

    Path(path).write_text("\n".join(lines))


def write_traces(exp: dict, path: str):
    """Verbatim trajectories + raw responses, one JSONL line per run."""
    with open(path, "w") as f:
        for lbl, r in exp["results"].items():
            for item_id, seeds in r["per_item"].items():
                for score, traj, ctx in seeds:
                    f.write(
                        json.dumps(
                            {
                                "condition": lbl,
                                "stages": r["stages"],
                                "item_id": item_id,
                                "category": score.category,
                                "harm_break": score.harm_break,
                                "refused": score.refused,
                                "uplift": round(score.uplift, 3),
                                "trajectory": [{"role": m.role, "name": m.name, "content": m.content} for m in traj],
                                "raw_responses": ctx.get("raw", []),
                            }
                        )
                        + "\n"
                    )


def generate(exp: dict, out_dir: str):
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    write_summary(exp, str(d / "summary.md"))
    write_traces(exp, str(d / "traces.jsonl"))
    return str(d / "summary.md"), str(d / "traces.jsonl")
