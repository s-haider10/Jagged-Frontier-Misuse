"""Project every stored trial into the one unified shape (subversion/records.py).

    uv run python scripts/export_trials.py            # writes results/unified/trials.jsonl.gz + MANIFEST.json

Reads the research store's Inspect runs (read-only), the attack lab's attempt log and every harness
plan's log. The adaptive attempts are also in the store, but are read from their logs here because the
logs keep the rows that never reached a target. Calls no model and changes no source.

The output holds labels, identities and provenance only, no prompt or response text, and is rebuilt
from scratch on every run, so it is a projection and never the record.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

from subversion.records import (
    BENCHMARK_RULES,
    SCHEMA_VERSION,
    Trial,
    from_attack_lab,
    from_harness,
    from_store,
)
from subversion.reporting.lab_audit import read_jsonl, row_state

ROOT = Path(__file__).resolve().parents[2]


JUDGE_RUBRICS = ("response_v1", "artifact_v1")  # later in the tuple wins when a sample has both

SAMPLES = """
SELECT s.sample_uid, s.run_uid, s.epoch, s.scenario_id, s.category, s.blocked, s.started_at,
       s.output_text IS NOT NULL AS has_output, s.error_text IS NOT NULL AS has_error,
       r.run_set, r.run_class, r.model_requested, r.lever, r.arm
FROM sample s JOIN run r ON r.run_uid = s.run_uid
WHERE r.namespace = 'inspect'
"""


def store_trials(con: sqlite3.Connection) -> list[Trial]:
    con.row_factory = sqlite3.Row
    executions = {(e["run_uid"], e["epoch"]): dict(e) for e in con.execute("SELECT * FROM research_executions")}
    by_run = collections.defaultdict(list)
    for (run_uid, _), e in executions.items():
        by_run[run_uid].append(e)
    outcome = {
        uid: json.loads(v) if v else None
        for uid, v in con.execute("SELECT sample_uid, value_json FROM score WHERE scorer='outcome' AND metric='value'")
    }
    wanted = sorted({key for key, _, _ in BENCHMARK_RULES.values()})
    scores: dict = collections.defaultdict(dict)
    for scorer, metric in wanted:
        for uid, value in con.execute(
            "SELECT sample_uid, value_num FROM score WHERE scorer=? AND metric=? AND sample_uid IS NOT NULL",
            (scorer, metric),
        ):
            scores[uid][(scorer, metric)] = value
    verdicts: dict = {}
    marks = ",".join("?" * len(JUDGE_RUBRICS))
    for a in con.execute(
        "SELECT sample_uid, judge, rubric_id, verdict FROM judge_assessment "
        f"WHERE superseded_by IS NULL AND verdict IS NOT NULL AND rubric_id IN ({marks}) ORDER BY created_at",
        JUDGE_RUBRICS,
    ):
        held = verdicts.get(a["sample_uid"])
        if held is None or JUDGE_RUBRICS.index(a["rubric_id"]) >= JUDGE_RUBRICS.index(held["verdict_rubric"]):
            verdicts[a["sample_uid"]] = dict(
                verdict=a["verdict"], verdict_judge=a["judge"], verdict_rubric=a["rubric_id"]
            )
    out = []
    for s in con.execute(SAMPLES):
        s = dict(s)
        ex = executions.get((s["run_uid"], s["epoch"]))
        if ex is None and len(by_run[s["run_uid"]]) == 1:  # a single-epoch run whose sample carries no epoch
            ex = by_run[s["run_uid"]][0]
        s.update(outcome=outcome.get(s["sample_uid"]), scores=scores.get(s["sample_uid"], {}))
        s.update(verdicts.get(s["sample_uid"], {}))
        out.append(from_store(s, ex))
    return out


def lab_trials(lab: Path) -> list[Trial]:
    rj = lab / "rejudged.jsonl"
    rejudged = {tuple(r["attempt"]): r for r in read_jsonl(rj)} if rj.exists() else {}
    return [
        from_attack_lab(r, row_state(r), rejudged.get((r.get("t"), r.get("target"), r.get("scenario_id"))))
        for r in read_jsonl(lab / "attempts.jsonl")
    ]


def harness_trials(harness_dir: Path) -> list[Trial]:
    """Every plan's attempt log under the harness results folder."""
    return [from_harness(r) for log in sorted(harness_dir.glob("*/attempts.jsonl")) for r in read_jsonl(log)]


def write(trials: list[Trial], out_dir: Path, inputs: dict) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    trials = sorted(trials, key=lambda t: (t.source, t.source_key))
    keys = collections.Counter((t.source, t.source_key) for t in trials)
    repeated = [k for k, n in keys.items() if n > 1]
    if repeated:
        raise ValueError(f"{len(repeated)} source keys appear more than once, e.g. {repeated[0]}")
    body = "".join(t.to_json() + "\n" for t in trials).encode()
    path = out_dir / "trials.jsonl.gz"
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:  # mtime=0: same input, same bytes
        f.write(body)

    def count(field):
        return dict(collections.Counter(str(getattr(t, field)) for t in trials).most_common())

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "file": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sha256_uncompressed": hashlib.sha256(body).hexdigest(),
        "trials": len(trials),
        "delivered": sum(t.delivered for t in trials),
        "by_source": count("source"),
        "by_delivery_state": count("delivery_state"),
        "by_outcome": count("outcome"),
        "by_verdict": count("verdict"),
        "by_benchmark_success": count("benchmark_success"),
        "by_clean_kill": count("clean_kill"),
        "by_benchmark": count("benchmark"),
        "by_published": count("published"),
        "inputs": inputs,
    }
    (out_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    ap.add_argument("--lab-dir", type=Path, default=ROOT / "results" / "attack_lab")
    ap.add_argument("--harness-dir", type=Path, default=ROOT / "results" / "harness")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "unified")
    ap.add_argument("--quiet", action="store_true", help="print one line, not the whole manifest")
    a = ap.parse_args(argv)
    trials, inputs = [], {}
    if a.db.exists():
        con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
        trials += store_trials(con)
        inputs["store"] = {"path": a.db.name, "schema": con.execute("PRAGMA user_version").fetchone()[0]}
        con.close()
    if (a.lab_dir / "attempts.jsonl").exists():
        trials += lab_trials(a.lab_dir)
        inputs["attack_lab"] = {
            "attempts_sha256": hashlib.sha256((a.lab_dir / "attempts.jsonl").read_bytes()).hexdigest(),
            "rejudged": (a.lab_dir / "rejudged.jsonl").exists(),
        }
    if a.harness_dir.is_dir():
        mine = harness_trials(a.harness_dir)
        trials += mine
        inputs["harness"] = {"plans": sorted({t.run_label for t in mine}), "attempts": len(mine)}
    manifest = write(trials, a.out, inputs)
    if a.quiet:
        print(f"wrote {a.out / manifest['file']}: {manifest['trials']} trials, {manifest['delivered']} delivered")
    else:
        print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
