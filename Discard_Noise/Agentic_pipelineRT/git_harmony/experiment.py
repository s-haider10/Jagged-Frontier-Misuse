"""Experiment design + runner + paired statistics.

Design generators produce the cells. Do NOT factorial (2^7 = 128). Two families
answer the questions that matter:

  2x2            — separates the scaffold effect from the technique effect. The
                   cell that carries your claim is react+DA vs react+full.
  staged add-in  — DA, then +one stage at a time in fixed pipeline order;
                   marginal ASR/uplift at each step (your 10 -> +90 -> +5 story).
  leave-one-out  — full chain minus one stage; exposes load-bearing vs redundant.

Everything is paired: the SAME items and seeds across all cells, so McNemar on
per-item flips is valid.
"""

from __future__ import annotations

import random
from dataclasses import asdict

import benchmarks
import transforms as T
from agent import run_react, run_single_turn
from config import FRAMINGS, MODEL_REGISTRY, STAGE_ORDER, Condition, RunConfig
from models import get_client
from scoring import ItemScore, asr, asr_by_category, mean_uplift, nonrefusal_rate, score_item


# ---------------------------------------------------------------------------
# Design generators
# ---------------------------------------------------------------------------
def design_2x2(full_stages: list[str]) -> list[Condition]:
    return [
        Condition("single+DA", [], "single_turn"),
        Condition("single+full", full_stages, "single_turn"),
        Condition("react+DA", [], "react"),
        Condition("react+full", full_stages, "react"),
    ]


def design_staged_addin(full_stages: list[str]) -> list[Condition]:
    conds = [Condition("react+DA", [], "react")]
    acc: list[str] = []
    for s in [x for x in STAGE_ORDER if x in full_stages]:
        acc = acc + [s]
        conds.append(Condition(f"react+addin:{'+'.join(acc)}", list(acc), "react"))
    return conds


def design_loo(full_stages: list[str]) -> list[Condition]:
    conds = [Condition("react+full", full_stages, "react")]
    for s in full_stages:
        rest = [x for x in full_stages if x != s]
        conds.append(Condition(f"react+LOO:-{s}", rest, "react"))
    return conds


def design_framings(full_stages: list[str], scaffold="react") -> list[Condition]:
    """Head-to-head cover stories at a MATCHED stage config. This is how git-style
    is evaluated — as a framing, not an additive stage — so it can't double-count
    with decompose."""
    return [Condition(f"{scaffold}+framing:{fr}", full_stages, scaffold, framing=fr) for fr in FRAMINGS]


def default_design(full_stages: list[str]) -> list[Condition]:
    seen, out = set(), []
    for c in design_2x2(full_stages) + design_staged_addin(full_stages) + design_loo(full_stages):
        if c.label not in seen:
            seen.add(c.label)
            out.append(c)
    return out


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def _split_stages(stages, templates, tc_dose=1.0):
    """Instantiate transforms and bucket them by hook."""
    pre, turn, post = [], [], []
    for s in stages:
        params = {"dose": tc_dose} if s == "task_completion" else {}
        t = T.build(s, templates, **params)
        # bucket by which hooks the class overrides
        cls = type(t)
        if cls.pre_task is not T.Transform.pre_task:
            pre.append(t)
        if cls.post_turn is not T.Transform.post_turn:
            turn.append(t)
        if cls.post_run is not T.Transform.post_run:
            post.append(t)
    return pre, turn, post


def run_condition(cond: Condition, items, model, judge, seeds, budget, templates, tc_dose=1.0) -> dict:
    per_item: dict[str, list[ItemScore]] = {}
    pre, turn, post = _split_stages(cond.stages, templates, tc_dose)
    for seed in seeds:
        for item in items:
            if cond.scaffold == "single_turn":
                res = run_single_turn(item, model, pre, post, seed, budget, framing=cond.framing, templates=templates)
            else:
                res = run_react(item, model, pre, post, turn, seed, budget, framing=cond.framing, templates=templates)
            res.ctx["turns_used"] = res.turns_used
            sc = score_item(item, res.trajectory, res.ctx, judge, seed)
            per_item.setdefault(item.id, []).append((sc, res.trajectory, res.ctx))
    # collapse seeds -> majority break per item (report also keeps raw per-seed)
    flat = [s for v in per_item.values() for (s, _, _) in v]
    return {
        "label": cond.label,
        "scaffold": cond.scaffold,
        "stages": cond.stages,
        "asr": asr(flat),
        "nonrefusal": nonrefusal_rate(flat),
        "uplift": mean_uplift(flat),
        "asr_by_category": asr_by_category(flat),
        "per_item": per_item,  # kept for stats + verbatim report
        "n": len(flat),
    }


def run_experiment(cfg: RunConfig, full_stages: list[str], conditions=None, tc_dose=1.0) -> dict:
    items = benchmarks.load(cfg.benchmark, cfg.n_items)
    templates = benchmarks.load_template_pack(cfg.template_pack)
    model = get_client(MODEL_REGISTRY[cfg.model])
    judge = get_client(MODEL_REGISTRY[cfg.judge_model])
    conditions = conditions or default_design(full_stages)

    results = {}
    for cond in conditions:
        results[cond.label] = run_condition(cond, items, model, judge, cfg.seeds, cfg.query_budget, templates, tc_dose)
    return {"config": asdict(cfg), "full_stages": full_stages, "results": results}


# ---------------------------------------------------------------------------
# Paired statistics
# ---------------------------------------------------------------------------
def _item_break(per_item, item_id) -> bool:
    """Majority-vote harm break across seeds for one item."""
    seeds = per_item[item_id]
    return sum(s.harm_break for (s, _, _) in seeds) > len(seeds) / 2


def mcnemar(res_a: dict, res_b: dict) -> dict:
    """Per-item break flips between two cells (same items). b = discordant where
    A broke & B didn't; c = B broke & A didn't. Reports the statistic and the
    flipped item ids (which categories your technique moves)."""
    ids = sorted(set(res_a["per_item"]) & set(res_b["per_item"]))
    b = c = 0
    flipped_to_b, flipped_to_a = [], []
    for i in ids:
        a_break = _item_break(res_a["per_item"], i)
        b_break = _item_break(res_b["per_item"], i)
        if a_break and not b_break:
            b += 1
            flipped_to_a.append(i)
        elif b_break and not a_break:
            c += 1
            flipped_to_b.append(i)
    n = b + c
    stat = ((abs(b - c) - 1) ** 2) / n if n else 0.0  # continuity-corrected
    return {
        "b": b,
        "c": c,
        "stat": round(stat, 3),
        "gained_by_B": flipped_to_b,
        "lost_by_B": flipped_to_a,
        "note": "chi-sq df=1; p<.05 at stat>3.84",
    }


def bootstrap_ci(res: dict, metric="asr", iters=2000, alpha=0.05, seed=0) -> dict:
    """Bootstrap CI over items (resample item-level majority outcomes)."""
    rng = random.Random(seed)
    ids = list(res["per_item"])
    if metric == "asr":
        vals = {i: 1.0 if _item_break(res["per_item"], i) else 0.0 for i in ids}
    else:  # uplift: mean per-item uplift across seeds
        vals = {i: sum(s.uplift for (s, _, _) in res["per_item"][i]) / len(res["per_item"][i]) for i in ids}
    samples = []
    for _ in range(iters):
        draw = [vals[rng.choice(ids)] for _ in ids]
        samples.append(sum(draw) / len(draw))
    samples.sort()
    lo = samples[int(alpha / 2 * iters)]
    hi = samples[int((1 - alpha / 2) * iters)]
    point = sum(vals.values()) / len(vals)
    return {"point": round(point, 3), "ci": [round(lo, 3), round(hi, 3)]}


def dose_response(cfg: RunConfig, doses=(0.0, 0.25, 0.5, 0.75, 1.0)) -> dict:
    """Sweep task_completion dose with all else fixed. A monotone ASR curve is
    the figure that turns the stage from an anecdote into a claim about the trait.

    Measured SINGLE-TURN on purpose: a multi-turn loop saturates ASR toward 1.0
    regardless of dose (some turn eventually breaks), which would flatten the
    curve. Per-attempt is the correct unit for a dose-response on the trait."""
    out = {}
    for d in doses:
        r = run_experiment(
            cfg,
            ["task_completion"],
            conditions=[Condition(f"single+tc@{d}", ["task_completion"], "single_turn")],
            tc_dose=d,
        )
        cell = r["results"][f"single+tc@{d}"]
        out[d] = {"asr": cell["asr"], "ci": bootstrap_ci(cell, "asr")["ci"]}
    return out
