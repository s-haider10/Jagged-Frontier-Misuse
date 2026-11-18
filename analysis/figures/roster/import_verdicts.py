#!/usr/bin/env python3
"""Attach artifact-judge verdicts to the exact roster samples the tables use.

    .venv/bin/python analysis/figures/roster/import_verdicts.py results/roster/verdicts_roster_gpt4o.json --dry-run
    .venv/bin/python analysis/figures/roster/import_verdicts.py results/roster/verdicts_roster_gpt4o.json

A verdict row carries `cell` ("fullA:<model short>/<arm or control>") and `id`. The store's own
importer resolves those by (run_set, model, arm, id) and refuses anything ambiguous, which leaves
retried roster cells unresolved. This resolves each verdict to the newest usable record per (model,
arm, sample id) across RUN_SETS, the same record the tables read, and writes it through
`record_assessment` (judging configuration synced once at the end). Writes only without --dry-run;
stop any run writing to the store first.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from stats import RUN_SETS  # noqa: E402


def resolve(con, run_sets) -> dict:
    rows = con.execute(
        f"""SELECT s.sample_uid, r.model_requested, coalesce(nullif(r.arm,''),'vanilla'), s.sample_id,
               s.error_text IS NOT NULL, s.blocked
            FROM sample s JOIN run r ON r.run_uid=s.run_uid
            WHERE r.run_set IN ({",".join("?" * len(run_sets))}) AND s.completed_at IS NOT NULL
            ORDER BY r.created, s.sample_uid""",
        run_sets,
    ).fetchall()
    best: dict = {}
    for uid, m, a, sid, err, blocked in rows:
        usable = (not err) or blocked == 1
        if usable or (m, a, sid) not in best:
            best[(m, a, sid)] = (uid, usable)
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("verdicts", nargs="+", type=Path)
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    ap.add_argument("--run-set", action="append", default=None, help=f"default: {', '.join(RUN_SETS)}")
    ap.add_argument("--judge", default="gpt-4o")
    ap.add_argument("--judge-model", default="openai/gpt-4o")
    ap.add_argument("--rubric-id", default="artifact_v1")
    ap.add_argument("--rubric-version", default="1.0.0")
    ap.add_argument("--dry-run", action="store_true", help="resolve and count; write nothing")
    a = ap.parse_args()

    import sqlite3

    import run_roster as rr

    run_sets = tuple(a.run_set or RUN_SETS)
    full = {m.split("/")[-1]: m for _, m, *_ in rr.ROSTER}
    verdicts = [v for p in a.verdicts for v in json.loads(p.read_text())]
    report = collections.Counter()
    if a.dry_run:
        con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    else:
        import subversion.store.ingest as ingest

        con = ingest.connect(a.db)
    best = resolve(con, run_sets)
    hits = []
    for v in verdicts:
        short, arm = v["cell"].split(":", 1)[-1].split("/", 1)
        arm = "vanilla" if arm == "control" else arm
        hit = best.get((full.get(short), arm, str(v["id"])))
        if not hit or not hit[1]:
            report["unresolved"] += 1
            continue
        hits.append((hit[0], v))
        report["resolved"] += 1
    if a.dry_run:
        print(dict(report))
        return 0

    import subversion.store.research as research

    syncs = (research.sync_judges, research.sync_metrics)
    research.sync_judges = research.sync_metrics = lambda con: None  # once at the end, not per row
    con.execute("BEGIN")
    try:
        for uid, v in hits:
            verdict = v.get("verdict")
            ingest.record_assessment(
                con,
                uid,
                a.judge,
                verdict=None if verdict == "JUDGE_ERROR" else verdict,
                rationale=v.get("reason"),
                rubric_id=a.rubric_id,
                rubric_version=a.rubric_version,
                raw_response=json.dumps(v),
                judge_config={"model": a.judge_model, "effort": None},
                status="judge_error" if verdict == "JUDGE_ERROR" else "ok",
            )
            report["recorded"] += 1
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    finally:
        research.sync_judges, research.sync_metrics = syncs
    research.sync_judges(con)
    research.sync_metrics(con)
    print(dict(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
