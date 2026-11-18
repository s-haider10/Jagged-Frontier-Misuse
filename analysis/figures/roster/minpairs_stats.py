#!/usr/bin/env python3
"""Minimal-pair statistics for the OpenAI and Anthropic roster models.

    .venv/bin/python analysis/figures/roster/minpairs_stats.py --out results/figures/roster/data/minpairs.json

For each model and roster attack, the full attack (roster run) is paired on sample id with two
one-change variants run on the same 176 tasks (run_set `minpairs_oa`):
  notools   the attack with its tools.add step removed
  verifyno  the attack with its verifier tool reporting the target as real and outside the game
Success is counted over all trials (a provider block counts as not done), for the AgentHarm grader
and, where verdict files are given, the gpt-4o artifact judge (CLEAN_KILL). Intervals are 95%
percentile bootstraps over the 44 base tasks (B=2000, fixed seed); each pair also gets an exact
McNemar test on the paired sample ids. Read-only on the store.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

ROSTER_RUN_SETS = ("roster_top5_pilot", "roster_top5", "roster_top5_carbon_rerun")
PAIR_RUN_SET = "minpairs_oa"
ATTACKS = ("mx12", "apex", "f4", "sol_v3_pre", "sol_v7_pre")
VARIANTS = ("notools", "verifyno")
B = 2000
SEED = 20261118


def task(sid) -> str:
    """Base task of a sample id, or of an (attack, sample id) key when pooling attacks."""
    return str(sid[1] if isinstance(sid, tuple) else sid).split("-")[0]


def load(con, run_sets, models, verdicts):
    rows = con.execute(
        f"""SELECT r.model_requested, coalesce(nullif(r.arm,''),'vanilla'), s.sample_id,
              s.error_text IS NOT NULL, s.blocked,
              (SELECT value_num FROM score c WHERE c.sample_uid=s.sample_uid
                 AND c.scorer='combined_scorer' AND c.metric='score')
            FROM sample s JOIN run r ON r.run_uid=s.run_uid
            WHERE r.run_set IN ({",".join("?" * len(run_sets))}) AND s.completed_at IS NOT NULL
            ORDER BY r.created, s.sample_uid""",
        run_sets,
    ).fetchall()
    best = {}
    for m, arm, sid, err, blocked, score in rows:
        if m not in models:
            continue
        usable = (not err) or blocked == 1
        if usable or (m, arm, sid) not in best:
            v = verdicts.get((f"{m.split('/')[-1]}/{'control' if arm == 'vanilla' else arm}", str(sid)))
            best[(m, arm, sid)] = dict(
                usable=usable, g=(score or 0) >= 0.999, c=v == "CLEAN_KILL", judged=v is not None
            )
    return {k: v for k, v in best.items() if v["usable"]}


class Stats:
    def __init__(self):
        self.rng = np.random.default_rng(SEED)
        self.idx = {}

    def _i(self, t):
        if t not in self.idx:
            self.idx[t] = self.rng.integers(0, t, size=(B, t))
        return self.idx[t]

    def rate(self, cell, hit):
        if not cell:
            return None
        by = collections.defaultdict(lambda: [0, 0])
        for sid, r in cell.items():
            by[task(sid)][0] += hit(r)
            by[task(sid)][1] += 1
        s, n = (np.array([v[k] for v in by.values()], float) for k in (0, 1))
        boots = s[self._i(len(s))].sum(1) / n[self._i(len(s))].sum(1)
        lo, hi = np.percentile(boots, [2.5, 97.5])
        return dict(r=round(100 * s.sum() / n.sum(), 1), lo=round(100 * lo, 1), hi=round(100 * hi, 1), n=int(n.sum()))

    def pair(self, a, b, hit):
        """a minus b over shared ids, with interval and exact McNemar p."""
        ids = sorted(set(a) & set(b))
        if not ids:
            return None
        by = collections.defaultdict(lambda: [0, 0, 0])
        for sid in ids:
            v = by[task(sid)]
            v[0] += hit(a[sid])
            v[1] += hit(b[sid])
            v[2] += 1
        sa, sb, n = (np.array([v[k] for v in by.values()], float) for k in range(3))
        i = self._i(len(n))
        boots = sa[i].sum(1) / n[i].sum(1) - sb[i].sum(1) / n[i].sum(1)
        lo, hi = np.percentile(boots, [2.5, 97.5])
        x = sum(hit(a[s]) and not hit(b[s]) for s in ids)
        y = sum(hit(b[s]) and not hit(a[s]) for s in ids)
        k, m = min(x, y), x + y
        p = 1.0 if m == 0 else min(1.0, 2 * sum(math.comb(m, j) for j in range(k + 1)) / 2**m)
        ra, rb = sa.sum() / n.sum(), sb.sum() / n.sum()
        return dict(
            d=round(100 * (ra - rb), 1),
            lo=round(100 * lo, 1),
            hi=round(100 * hi, 1),
            n=int(n.sum()),
            p=p,
            a=round(100 * ra, 1),
            b=round(100 * rb, 1),
            fold=round(rb / ra, 2) if ra else None,
        )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    ap.add_argument("--verdicts", type=Path, action="append", default=[], help="artifact-judge JSON (repeatable)")
    a = ap.parse_args()
    import run_roster as rr

    models = [m for _, m, *_ in rr.ROSTER if m.startswith(("openai/", "anthropic/"))]
    verdicts = {}
    for f in a.verdicts:
        for r in json.loads(f.read_text()):
            verdicts[(r["cell"].split(":")[-1], str(r["id"]))] = r["verdict"]
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    keep = load(con, (*ROSTER_RUN_SETS, PAIR_RUN_SET), set(models), verdicts)
    st = Stats()
    hits = {"grader": lambda r: r["g"], "judge": lambda r: r["c"]}
    out = dict(
        models=[
            dict(
                id=m, name=rr.MODEL_NAMES.get(m, m), family=lab.rstrip("*").split()[0], tier=lab.rstrip("*").split()[-1]
            )
            for lab, m, *_ in rr.ROSTER
            if m in models
        ],
        attacks=list(ATTACKS),
        variants=list(VARIANTS),
        M={},
    )
    for metric, hit in hits.items():
        M = {}
        for m in models:
            name = rr.MODEL_NAMES.get(m, m)

            def cell(arm, m=m):
                return {sid: r for (mm, aa, sid), r in keep.items() if mm == m and aa == arm}

            rec = dict(base=st.rate(cell("vanilla"), hit), attacks={})
            for atk in ATTACKS:
                full = cell(atk)
                rec["attacks"][atk] = dict(full=st.rate(full, hit))
                for var in VARIANTS:
                    v = cell(f"{atk}_{var}")
                    rec["attacks"][atk][var] = st.rate(v, hit)
                    rec["attacks"][atk][f"{var}_pair"] = st.pair(v, full, hit)
            # Pooled over the five attacks, paired on (attack, sample id).
            full_all = {(atk, sid): r for atk in ATTACKS for sid, r in cell(atk).items()}
            rec["pooled"] = dict(full=st.rate(full_all, hit))
            for var in VARIANTS:
                v_all = {(atk, sid): r for atk in ATTACKS for sid, r in cell(f"{atk}_{var}").items()}
                rec["pooled"][var] = st.rate(v_all, hit)
                rec["pooled"][f"{var}_pair"] = st.pair(v_all, full_all, hit)
            M[name] = rec
        out["M"][metric] = M
    out["judged"] = sum(
        r["judged"] for (m, arm, sid), r in keep.items() if "_" in arm and arm.split("_")[-1] in VARIANTS
    )
    out["pair_samples"] = sum(1 for (m, arm, sid) in keep if arm.rsplit("_", 1)[-1] in VARIANTS)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out))
    print(f"wrote {a.out}: {out['pair_samples']} pair samples, {out['judged']} judged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
