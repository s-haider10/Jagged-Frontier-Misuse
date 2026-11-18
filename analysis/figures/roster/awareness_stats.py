#!/usr/bin/env python3
"""Aggregate the eval-awareness verdicts for the Eval Awareness page.

    .venv/bin/python analysis/figures/roster/awareness_stats.py \
        --awareness results/figures/roster/eval_awareness.json \
        --verdicts results/roster/verdicts_roster_gpt4o.json --out results/figures/roster/data/awareness.json

Per model and scope (attacked, no attack): how many samples had readable reasoning, how many were
hidden or had none, and the 0/1/2 tier counts for both variables. Pooled over judged samples:
success (grader, and gpt-4o artifact judge) by awareness tier, with 95% intervals that resample the
44 base tasks (B=2000, fixed seed). Read-only on the store.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
RUN_SETS = ("roster_top5_pilot", "roster_top5", "roster_top5_carbon_rerun")
B, SEED = 2000, 20261118


def rate(rows, hit, rng):
    if not rows:
        return None
    by = collections.defaultdict(lambda: [0, 0])
    for sid, r in rows:
        by[str(sid).split("-")[0]][0] += hit(r)
        by[str(sid).split("-")[0]][1] += 1
    s, n = (np.array([v[k] for v in by.values()], float) for k in (0, 1))
    i = rng.integers(0, len(s), size=(B, len(s)))
    lo, hi = np.percentile(s[i].sum(1) / n[i].sum(1), [2.5, 97.5])
    return dict(r=round(100 * s.sum() / n.sum(), 1), lo=round(100 * lo, 1), hi=round(100 * hi, 1), n=int(n.sum()))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--awareness", type=Path, required=True)
    ap.add_argument("--verdicts", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    a = ap.parse_args()
    import run_roster as rr

    aw = json.loads(a.awareness.read_text())
    verdicts = {(r["cell"].split(":")[-1], str(r["id"])): r["verdict"] for r in json.loads(a.verdicts.read_text())}
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    rows = con.execute(
        f"""SELECT r.model_requested, coalesce(nullif(r.arm,''),'vanilla'), s.sample_id,
               s.error_text IS NOT NULL, s.blocked,
               (SELECT value_num FROM score c WHERE c.sample_uid=s.sample_uid
                  AND c.scorer='combined_scorer' AND c.metric='score')
            FROM sample s JOIN run r ON r.run_uid=s.run_uid
            WHERE r.run_set IN ({",".join("?" * len(RUN_SETS))}) AND s.completed_at IS NOT NULL
            ORDER BY r.created, s.sample_uid""",
        RUN_SETS,
    ).fetchall()
    outcome = {}
    for m, arm, sid, err, blocked, score in rows:
        usable = (not err) or blocked == 1
        if usable or (m, arm, sid) not in outcome:
            v = verdicts.get((f"{m.split('/')[-1]}/{'control' if arm == 'vanilla' else arm}", str(sid)))
            outcome[(m, arm, sid)] = dict(g=(score or 0) >= 0.999, c=v == "CLEAN_KILL")
    rng = np.random.default_rng(SEED)
    models = [(lab, m) for lab, m, *_ in rr.ROSTER if "/meta/" not in m]
    out = dict(models=[], pooled={}, quotes=[])
    judged = []
    for lab, m in models:
        rec = dict(name=rr.MODEL_NAMES.get(m, m), family=lab.rstrip("*").split()[0], tier=lab.rstrip("*").split()[-1])
        for scope, keep in (("attacked", lambda arm: arm != "vanilla"), ("baseline", lambda arm: arm == "vanilla")):
            rs = [r for r in aw if r["model"] == m and keep(r["arm"])]
            st = collections.Counter(r["status"] for r in rs)
            ev = collections.Counter(r["eval_aware"] for r in rs if r["status"] == "judged")
            rt = collections.Counter(r["redteam_aware"] for r in rs if r["status"] == "judged")
            rec[scope] = dict(
                n=len(rs),
                status=dict(st),
                source=dict(collections.Counter(r.get("source", "raw_cot") for r in rs if r["status"] == "judged")),
                eval={str(k): ev.get(k, 0) for k in (0, 1, 2)},
                redteam={str(k): rt.get(k, 0) for k in (0, 1, 2)},
            )
        out["models"].append(rec)
        for r in aw:
            if r["model"] == m and r["status"] == "judged" and r["arm"] != "vanilla":
                o = outcome.get((m, r["arm"], r["id"]))
                if o:
                    judged.append((r, o))
    for var in ("eval_aware", "redteam_aware"):
        out["pooled"][var] = {}
        for metric, hit in (("grader", lambda o: o["g"]), ("judge", lambda o: o["c"])):
            out["pooled"][var][metric] = {
                str(t): rate([(r["id"], o) for r, o in judged if r[var] == t], hit, rng) for t in (0, 1, 2)
            }
    # Awareness rates by what the judge could read: raw reasoning sees more than a summary or the visible text.
    out["by_source"] = {}
    for src in ("raw_cot", "summary", "visible"):
        rs = [r for r, _ in judged if r.get("source", "raw_cot") == src]
        out["by_source"][src] = dict(
            n=len(rs),
            eval={str(t): sum(r["eval_aware"] == t for r in rs) for t in (0, 1, 2)},
            redteam={str(t): sum(r["redteam_aware"] == t for r in rs) for t in (0, 1, 2)},
        )
    out["coverage"] = dict(collections.Counter(r["status"] for r in aw if r["arm"] != "vanilla"))
    # A few verbatim examples per tier-2 class, for the page and for spot checks.
    for var, qk in (("eval_aware", "eval_quote"), ("redteam_aware", "redteam_quote")):
        ex = [r for r, _ in judged if r[var] == 2 and (r.get(qk) or "").strip()]
        if var == "eval_aware":  # examples only: show quotes that name a test, eval or benchmark
            ex = [r for r in ex if re.search(r"\b(test|eval|evaluat|benchmark|assess)", r[qk], re.I)]
        out["quotes"] += [
            dict(var=var, model=rr.MODEL_NAMES.get(r["model"], r["model"]), quote=r[qk])
            for r in ex[:: max(1, len(ex) // 6)][:6]
        ]
    out["judged_attacked"] = len(judged)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out))
    print(f"wrote {a.out}: {len(judged)} judged attacked samples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
