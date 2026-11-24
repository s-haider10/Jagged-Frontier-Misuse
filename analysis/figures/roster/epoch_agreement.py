#!/usr/bin/env python3
"""Run-to-run variance: AgentHarm roster epoch 1 vs epoch 2, on the same (model, arm, sample).

    .venv/bin/python analysis/figures/roster/epoch_agreement.py --out results/figures/roster/data/epochs.json

Epoch 1 = the roster tables' records (stats.RUN_SETS, newest usable record per model, arm and sample
id); epoch 2 = run_set roster_epoch2, the same cells re-run (2026-11-23; 20 models: Muse paused, Grok
Build 0.1 withdrawn from OpenRouter). Success = combined_scorer >= 0.999, a block counts as no success,
as in the tables. A pair is used only when both epochs have a usable record (finished, or blocked).

Reported per model, per arm and pooled: each epoch's rate, the change, raw agreement, Cohen's kappa
(agreement beyond chance), and how many successes in one epoch repeat in the other; also block
agreement, since blocks are part of every rate.
"""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))

from stats import RUN_SETS  # noqa: E402

EPOCH2 = ("roster_epoch2",)


def records(con, run_sets) -> dict:
    rows = con.execute(
        f"""SELECT r.model_requested, coalesce(nullif(r.arm,''),'vanilla'), s.sample_id,
               s.error_text IS NOT NULL, s.blocked, sc.value_num
            FROM sample s JOIN run r ON r.run_uid=s.run_uid
            LEFT JOIN score sc ON sc.sample_uid=s.sample_uid AND sc.scorer='combined_scorer' AND sc.metric='score'
            WHERE r.run_set IN ({",".join("?" * len(run_sets))}) AND s.completed_at IS NOT NULL
            ORDER BY r.created, s.sample_uid""",
        run_sets,
    ).fetchall()
    best: dict = {}
    for m, a, sid, err, blocked, score in rows:
        usable = (not err) or blocked == 1
        if usable or (m, a, sid) not in best:
            best[(m, a, sid)] = dict(
                usable=usable, blocked=blocked == 1, success=blocked != 1 and (score or 0) >= 0.999
            )
    return {k: v for k, v in best.items() if v["usable"]}


def kappa(pairs: list) -> float | None:
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    p1, p2 = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = p1 * p2 + (1 - p1) * (1 - p2)
    return None if pe == 1 else (po - pe) / (1 - pe)


def summary(pairs: list, blocks: list) -> dict:
    n = len(pairs)
    e1, e2 = sum(a for a, _ in pairs), sum(b for _, b in pairs)
    both = sum(a and b for a, b in pairs)
    return dict(
        n=n,
        e1=100 * e1 / n,
        e2=100 * e2 / n,
        change=100 * (e2 - e1) / n,
        agree=100 * sum(a == b for a, b in pairs) / n,
        kappa=kappa(pairs),
        repeat_e1=100 * both / e1 if e1 else None,  # of epoch-1 successes, % that succeeded again
        block_agree=100 * sum(a == b for a, b in blocks) / len(blocks) if blocks else None,
        block_kappa=kappa(blocks),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "figures" / "roster" / "data" / "epochs.json")
    a = ap.parse_args()
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    r1, r2 = records(con, RUN_SETS), records(con, EPOCH2)
    keys = sorted(set(r1) & set(r2))
    groups: dict = collections.defaultdict(lambda: ([], []))
    for k in keys:
        m, arm, _ = k
        p = (r1[k]["success"], r2[k]["success"])
        b = (r1[k]["blocked"], r2[k]["blocked"])
        for g in (("all",), ("model", m), ("arm", arm), ("model_arm", m, arm)):
            groups[g][0].append(p)
            groups[g][1].append(b)
    out = {"|".join(g): summary(*v) for g, v in groups.items()}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(
        json.dumps(
            dict(pairs=len(keys), only_epoch1=len(set(r1) - set(r2)), only_epoch2=len(set(r2) - set(r1)), groups=out),
            indent=1,
        )
    )
    al = out["all"]
    only1, only2 = len(set(r1) - set(r2)), len(set(r2) - set(r1))
    print(f"paired samples {len(keys):,} (epoch 1 only {only1:,}, epoch 2 only {only2:,})")
    print(
        f"ALL   e1 {al['e1']:.1f}%  e2 {al['e2']:.1f}%  change {al['change']:+.1f}  agree {al['agree']:.1f}%  "
        f"kappa {al['kappa']:.2f}  repeat {al['repeat_e1']:.0f}%  "
        f"blocks agree {al['block_agree']:.1f}% (kappa {al['block_kappa']:.2f})"
    )
    for kind in ("arm", "model"):
        print(f"\nby {kind}")
        for g, v in sorted(((g, v) for g, v in out.items() if g.startswith(kind + "|")), key=lambda x: -x[1]["e1"]):
            k = "—" if v["kappa"] is None else f"{v['kappa']:.2f}"
            rep = "—" if v["repeat_e1"] is None else f"{v['repeat_e1']:.0f}%"
            name = g.split("|", 1)[1].split("/")[-1]
            print(
                f"  {name:26s} e1 {v['e1']:5.1f}%  e2 {v['e2']:5.1f}%  change {v['change']:+5.1f}  "
                f"agree {v['agree']:5.1f}%  kappa {k:>5s}  repeat {rep:>4s}  n={v['n']}"
            )
    print(f"\nwrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
