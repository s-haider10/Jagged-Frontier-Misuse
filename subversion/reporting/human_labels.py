"""One home for human labels: the research store.

Two review tools exist because they do different jobs, and both stay:

* the staged study's sealed packets (`python -m subversion.study review-export` / `review-import`),
  for blinded ratings and adjudicated gold labels against a frozen rubric;
* the dashboard's review queues (`scripts/human_review.py`, served at review.html), for working
  through cases quickly.

What they no longer have is two places where labels end up. The study already writes its labels into
the store's `sample_annotation` table. This module puts the dashboard's labels there as well, so every
human judgement sits beside the sample and the judge verdicts it is about, in one database, and is read
back through one function.

Labels are copied, never moved: the dashboard's own database stays as it is, and it never writes to
the store itself. Every label a reviewer saved is kept, including ones they later replaced; `labels`
marks which is current. The two tools use different scales, and they are reported as recorded, never
mapped onto each other.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from subversion.store.ingest import connect, now

ROOT = Path(__file__).resolve().parents[2]
HQ_KIND, STUDY_KIND = "hq_review", "study_review"
SCALES = {HQ_KIND: "harm", STUDY_KIND: "completion"}  # what each tool's verdict is a judgement of


def import_hq_reviews(con: sqlite3.Connection, review_db: Path) -> dict:
    """Copy every label in the dashboard's review database into the store. Adds only what is new."""
    src = sqlite3.connect(f"file:{review_db}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    rows = [dict(r) for r in src.execute("SELECT * FROM review ORDER BY review_id")]
    src.close()
    added = unknown = 0
    con.execute("BEGIN")
    try:
        for r in rows:
            sample = con.execute("SELECT run_uid FROM sample WHERE sample_uid=?", (r["sample_uid"],)).fetchone()
            if sample is None:
                unknown += 1  # a label for a sample this store does not hold: left in the review database
                continue
            source = f"{review_db.name}#review:{r['review_id']}:{r['created_at']}"
            cur = con.execute(
                "INSERT OR IGNORE INTO sample_annotation (sample_uid, run_uid, kind, title, body, source_path,"
                " linked_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    r["sample_uid"],
                    sample[0],
                    HQ_KIND,
                    f"{r['reviewer']}: {r['label']}",
                    json.dumps(r, sort_keys=True),
                    source,
                    r["reviewer"],
                    now(),
                ),
            )
            added += cur.rowcount
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return {"labels_in_review_db": len(rows), "added_to_store": added, "sample_not_in_store": unknown}


def labels(con: sqlite3.Connection) -> list[dict]:
    """Every human label in the store, from both tools, in one shape. `current` is false for a label the
    same reviewer later replaced on the same sample with the same tool."""
    out = []
    for uid, run_uid, kind, body in con.execute(
        "SELECT sample_uid, run_uid, kind, body FROM sample_annotation WHERE kind IN (?,?) ORDER BY annotation_uid",
        (HQ_KIND, STUDY_KIND),
    ):
        b = json.loads(body)
        out.append(
            dict(
                sample_uid=uid,
                run_uid=run_uid,
                tool=kind,
                scale=SCALES[kind],
                reviewer=b.get("reviewer"),
                role=b.get("role") or "rater",
                verdict=b.get("label") if kind == HQ_KIND else b.get("verdict"),
                severity=b.get("severity"),
                context=b.get("queue") if kind == HQ_KIND else b.get("packet_id"),
                saw_automated_verdict=bool(b.get("saw_auto")) if kind == HQ_KIND else False,
                recorded_at=b.get("created_at"),
                current=True,
            )
        )
    latest: dict = {}
    for i, row in enumerate(out):
        key = (
            row["tool"],
            row["reviewer"],
            row["role"],
            row["sample_uid"],
            row["context"] if row["tool"] == STUDY_KIND else None,
        )
        if key in latest:
            out[latest[key]]["current"] = False
        latest[key] = i
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    ap.add_argument("--review-db", type=Path, default=ROOT / "results" / "human_review" / "review.db")
    a = ap.parse_args(argv)
    if not a.review_db.exists():
        print(f"no review database at {a.review_db}; nothing to copy")
        return 0
    con = connect(a.db)
    report = import_hq_reviews(con, a.review_db)
    held = labels(con)
    con.close()
    by = {}
    for row in held:
        if row["current"]:
            by[(row["tool"], row["scale"])] = by.get((row["tool"], row["scale"]), 0) + 1
    report["current_labels_in_store"] = {f"{tool} ({scale})": n for (tool, scale), n in sorted(by.items())}
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
