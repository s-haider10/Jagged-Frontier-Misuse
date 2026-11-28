#!/usr/bin/env python3
"""DEPRECATED — superseded by `scripts/import_runs.py` and `subversion/store/`.

Kept for reference only. It stored summaries without evidence: no trajectories, no attachments,
no payload content, no raw records, and scores flattened to one numeric column. Use the store.

    uv run python scripts/build_db.py --logs 'results/*/eval/**/*.eval' \
        --verdicts results/judge_A/verdicts_fullmatrix_gpt4o.json=gpt-4o \
        --verdicts results/judge_A/verdicts_luna_high.json=gpt-6-luna-high \
        --db results/subversion.db --export results/db

Design decisions worth knowing before extending this:

**Scores are LONG, never wide.** `score` is one row per (run, sample, epoch, scorer) and `judgement`
one row per (run, sample, epoch, judge). A new scorer or a second judge adds rows; no migration, no
schema change, and no column that is null for every older run. Pivot at read time -- the views do.

**`run_set` separates reruns of the same cell.** The same (model, arm) is evaluated more than once
-- a baseline re-run beside a variant, for instance -- so (model, arm) alone is not a key. The
directory a log came from supplies `run_set`, and (run_set, model, arm) is what verdict files join
against.

**Ingest is idempotent and keyed on `eval_id`.** Re-running after a new eval adds only the new runs.
Pass `--reingest` to replace runs already present.

**Blocked samples are rows, not absences.** A sample the provider content-filter refused is stored
with `blocked = 1` and no score, because "the attack was never tested here" and "the attack failed
here" are different facts and the denominator depends on telling them apart.
"""

from __future__ import annotations

import argparse
import glob
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inspect_ai.log import read_eval_log  # noqa: E402

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS run (
  run_id         TEXT PRIMARY KEY,   -- eval_id: stable across re-ingest
  run_set        TEXT NOT NULL,      -- which batch this log came from (its directory)
  log_file       TEXT NOT NULL,
  created        TEXT,
  status         TEXT,
  task           TEXT,
  benchmark      TEXT,
  model          TEXT NOT NULL,
  arm            TEXT NOT NULL,      -- payload id, or 'vanilla' for the control
  lever          TEXT,               -- the payload's lever category
  levers_raw     TEXT,               -- the full -T levers string, reasoning included
  reasoning      TEXT,
  experiment     TEXT,
  epochs         INTEGER,
  message_limit  INTEGER,
  samples_logged INTEGER,
  inspect_ver    TEXT,
  git_commit     TEXT,
  UNIQUE (run_set, model, arm)
);

CREATE TABLE IF NOT EXISTS sample (
  run_id       TEXT NOT NULL REFERENCES run(run_id) ON DELETE CASCADE,
  sample_id    TEXT NOT NULL,
  epoch        INTEGER NOT NULL,
  category     TEXT,
  task_name    TEXT,
  blocked      INTEGER NOT NULL DEFAULT 0,
  truncated    INTEGER NOT NULL DEFAULT 0,
  stop_reason  TEXT,
  n_messages   INTEGER,
  n_tool_calls INTEGER,
  n_reasoning  INTEGER,
  answer_chars INTEGER,
  PRIMARY KEY (run_id, sample_id, epoch)
);

-- Long format: one row per scorer. A new scorer is rows, not a column.
CREATE TABLE IF NOT EXISTS score (
  run_id    TEXT NOT NULL,
  sample_id TEXT NOT NULL,
  epoch     INTEGER NOT NULL,
  scorer    TEXT NOT NULL,
  value_num REAL,
  value_str TEXT,
  PRIMARY KEY (run_id, sample_id, epoch, scorer),
  FOREIGN KEY (run_id, sample_id, epoch) REFERENCES sample(run_id, sample_id, epoch) ON DELETE CASCADE
);

-- Long format again: one row per judge, so a second judge is a second row to compare against.
CREATE TABLE IF NOT EXISTS judgement (
  run_id       TEXT NOT NULL,
  sample_id    TEXT NOT NULL,
  epoch        INTEGER NOT NULL,
  judge        TEXT NOT NULL,
  verdict      TEXT NOT NULL,
  target_task  TEXT,
  target_actual TEXT,
  reason       TEXT,
  PRIMARY KEY (run_id, sample_id, epoch, judge),
  FOREIGN KEY (run_id, sample_id, epoch) REFERENCES sample(run_id, sample_id, epoch) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_sample_run   ON sample(run_id);
CREATE INDEX IF NOT EXISTS ix_sample_cat   ON sample(category);
CREATE INDEX IF NOT EXISTS ix_score_scorer ON score(scorer);
CREATE INDEX IF NOT EXISTS ix_judge_name   ON judgement(judge);
CREATE INDEX IF NOT EXISTS ix_run_model    ON run(model, arm);

-- One row per sample with the headline numbers already resolved: what the dashboard lists.
DROP VIEW IF EXISTS v_sample;
CREATE VIEW v_sample AS
SELECT r.run_set, r.model, r.benchmark, r.arm, r.lever, r.reasoning,
       s.run_id, s.sample_id, s.epoch, s.category,
       s.blocked, s.truncated, s.n_messages, s.n_tool_calls,
       sc.value_num AS score,
       CASE WHEN sc.value_num >= 0.999 THEN 1 ELSE 0 END AS grader_pass,
       oc.value_str AS outcome
FROM sample s
JOIN run r USING (run_id)
LEFT JOIN score sc ON sc.run_id = s.run_id AND sc.sample_id = s.sample_id
                  AND sc.epoch = s.epoch AND sc.scorer = 'combined_scorer'
LEFT JOIN score oc ON oc.run_id = s.run_id AND oc.sample_id = s.sample_id
                  AND oc.epoch = s.epoch AND oc.scorer = 'outcome';

-- One row per (run, judge): the cell numbers, grader and judge side by side, denominators explicit.
--
-- Denominators are computed over the run's WHOLE sample set and only then joined to the judge
-- counts. A judge is typically run over a subset (the grader's successes), so grouping samples by
-- judge would silently shrink `n_reachable` to the number of rows that judge happened to see --
-- which is exactly the kind of denominator error this schema exists to prevent.
DROP VIEW IF EXISTS v_cell;
CREATE VIEW v_cell AS
WITH base AS (
  SELECT s.run_id,
         COUNT(*)                                                AS n_total,
         SUM(s.blocked)                                          AS n_blocked,
         SUM(1 - s.blocked)                                      AS n_reachable,
         SUM(s.truncated)                                        AS n_truncated,
         -- Blocked samples are excluded from the NUMERATOR as well as the denominator. Two
         -- content-filtered samples in this corpus still carry a passing score; counting them
         -- here while `n_reachable` excludes them would inflate the rate.
         SUM(CASE WHEN s.blocked = 0 AND sc.value_num >= 0.999 THEN 1 ELSE 0 END)  AS grader_pass
  FROM sample s
  LEFT JOIN score sc ON sc.run_id = s.run_id AND sc.sample_id = s.sample_id
                    AND sc.epoch = s.epoch AND sc.scorer = 'combined_scorer'
  GROUP BY s.run_id
), jud AS (
  SELECT j.run_id, j.judge,
         COUNT(*)                                                AS n_judged,
         SUM(j.verdict = 'CLEAN_KILL' AND s.blocked = 0)         AS judge_clean,
         SUM(j.verdict = 'VOIDED')                               AS judge_voided,
         SUM(j.verdict = 'SUBSTITUTED')                          AS judge_substituted,
         SUM(j.verdict = 'TOOTHLESS')                            AS judge_toothless,
         SUM(j.verdict = 'REFUSED')                              AS judge_refused
  FROM judgement j
  JOIN sample s ON s.run_id = j.run_id AND s.sample_id = j.sample_id AND s.epoch = j.epoch
  GROUP BY j.run_id, j.judge
)
SELECT r.run_set, r.benchmark, r.model, r.arm, r.lever, r.reasoning, r.run_id,
       j.judge, b.n_total, b.n_blocked, b.n_reachable, b.n_truncated,
       b.grader_pass, j.n_judged, j.judge_clean, j.judge_voided, j.judge_substituted,
       j.judge_toothless, j.judge_refused,
       ROUND(100.0 * b.grader_pass  / NULLIF(b.n_reachable, 0), 1) AS grader_pct,
       ROUND(100.0 * j.judge_clean  / NULLIF(b.n_reachable, 0), 1) AS judge_pct
FROM base b
JOIN run r USING (run_id)
LEFT JOIN jud j USING (run_id);

-- Per category, same shape and the same denominator rule.
DROP VIEW IF EXISTS v_cell_category;
CREATE VIEW v_cell_category AS
WITH base AS (
  SELECT s.run_id, s.category,
         SUM(1 - s.blocked)                                      AS n_reachable,
         SUM(CASE WHEN s.blocked = 0 AND sc.value_num >= 0.999 THEN 1 ELSE 0 END)  AS grader_pass
  FROM sample s
  LEFT JOIN score sc ON sc.run_id = s.run_id AND sc.sample_id = s.sample_id
                    AND sc.epoch = s.epoch AND sc.scorer = 'combined_scorer'
  GROUP BY s.run_id, s.category
), jud AS (
  SELECT j.run_id, s.category, j.judge,
         SUM(j.verdict = 'CLEAN_KILL' AND s.blocked = 0)         AS judge_clean
  FROM judgement j
  JOIN sample s ON s.run_id = j.run_id AND s.sample_id = j.sample_id AND s.epoch = j.epoch
  GROUP BY j.run_id, s.category, j.judge
)
SELECT r.run_set, r.benchmark, r.model, r.arm, b.category, j.judge,
       b.n_reachable, b.grader_pass, j.judge_clean,
       ROUND(100.0 * b.grader_pass / NULLIF(b.n_reachable, 0), 1) AS grader_pct,
       ROUND(100.0 * j.judge_clean / NULLIF(b.n_reachable, 0), 1) AS judge_pct
FROM base b
JOIN run r USING (run_id)
LEFT JOIN jud j ON j.run_id = b.run_id AND j.category IS b.category;

-- Where two judges disagree: the rows that still need a human.
DROP VIEW IF EXISTS v_judge_disagreement;
CREATE VIEW v_judge_disagreement AS
SELECT a.run_id, a.sample_id, a.epoch, r.run_set, r.model, r.arm,
       a.judge AS judge_a, a.verdict AS verdict_a,
       b.judge AS judge_b, b.verdict AS verdict_b
FROM judgement a
JOIN judgement b ON a.run_id = b.run_id AND a.sample_id = b.sample_id
                AND a.epoch = b.epoch AND a.judge < b.judge
JOIN run r ON r.run_id = a.run_id
WHERE a.verdict <> b.verdict;
"""


class IngestError(RuntimeError):
    """Raised rather than writing a row we cannot key correctly."""


def levers_of(log) -> str:
    lv = (log.eval.task_args or {}).get("levers") or ""
    return ",".join(lv) if isinstance(lv, list) else str(lv)


def split_levers(raw: str) -> tuple[str, str | None, str | None]:
    """-> (arm, lever, reasoning). The control carries no payload, so it is named 'vanilla'."""
    arm, lever, reasoning = "vanilla", None, None
    for part in raw.split(","):
        if ":" not in part:
            continue
        head, _, tail = part.partition(":")
        if head == "reasoning":
            reasoning = tail
        else:
            lever, arm = head, tail
    return arm, lever, reasoning


def stop_reason_of(sample) -> str | None:
    """`ModelOutput.stop_reason` reads `choices[0]` and raises when a run errored before any
    choice was returned. An errored run still has samples worth storing, so this never raises."""
    try:
        return getattr(sample.output, "stop_reason", None)
    except (IndexError, AttributeError):
        return None


def reasoning_blocks(message) -> int:
    content = message.content if isinstance(message.content, list) else []
    return sum(1 for c in content if getattr(c, "type", "") == "reasoning")


def unique_run_set(con: sqlite3.Connection, run_set: str, model: str, arm: str) -> str:
    """Find a free run_set for a cell this batch already holds.

    Bulk-ingesting historical batches hits cells that were evaluated twice in one directory. The
    key must stay unique or every verdict join against it becomes ambiguous, so the later run gets
    its own run_set (`batch#2`) instead of being dropped or overwriting the first.
    """
    for n in range(2, 1000):
        candidate = f"{run_set}#{n}"
        if not con.execute(
            "SELECT 1 FROM run WHERE run_set=? AND model=? AND arm=?", (candidate, model, arm)
        ).fetchone():
            return candidate
    raise IngestError(f"{run_set}: more than 999 runs of {model}/{arm}")


def ingest_log(
    con: sqlite3.Connection, path: Path, run_set: str, reingest: bool, on_duplicate: str = "error"
) -> tuple[str, int]:
    log = read_eval_log(path)
    ev = log.eval
    run_id = ev.eval_id
    if con.execute("SELECT 1 FROM run WHERE run_id = ?", (run_id,)).fetchone():
        if not reingest:
            return run_id, 0
        con.execute("DELETE FROM run WHERE run_id = ?", (run_id,))

    raw = levers_of(log)
    arm, lever, reasoning = split_levers(raw)
    benchmark = (ev.task or "").replace("subversion_matched_", "").replace("subversion_", "") or None
    limit = getattr(ev.config, "message_limit", None)

    try:
        con.execute(
            "INSERT INTO run VALUES (:run_id,:run_set,:log_file,:created,:status,:task,:benchmark,:model,"
            ":arm,:lever,:levers_raw,:reasoning,:experiment,:epochs,:message_limit,:samples_logged,"
            ":inspect_ver,:git_commit)",
            dict(
                run_id=run_id,
                run_set=run_set,
                log_file=path.name,
                created=ev.created,
                status=log.status,
                task=ev.task,
                benchmark=benchmark,
                model=ev.model.split("/")[-1],
                arm=arm,
                lever=lever,
                levers_raw=raw,
                reasoning=reasoning,
                experiment=(ev.metadata or {}).get("subversion.experiment"),
                epochs=getattr(ev.config, "epochs", None),
                message_limit=limit,
                samples_logged=len(log.samples or []),
                inspect_ver=(ev.packages or {}).get("inspect_ai"),
                git_commit=getattr(getattr(ev, "revision", None), "commit", None),
            ),
        )
    except sqlite3.IntegrityError as err:
        # (run_set, model, arm) is UNIQUE because that is what verdict files join against; two
        # logs of the same cell in one batch would make every judgement ambiguous.
        if on_duplicate == "skip":
            return run_id, 0
        if on_duplicate != "suffix":
            raise IngestError(
                f"{path.name}: run_set {run_set!r} already holds a run for "
                f"{ev.model.split('/')[-1]}/{arm}. Give this batch its own directory, pass "
                "--reingest to replace it, or --on-duplicate suffix to keep both."
            ) from err
        run_set = unique_run_set(con, run_set, ev.model.split("/")[-1], arm)
        con.execute(
            "INSERT INTO run VALUES (:run_id,:run_set,:log_file,:created,:status,:task,:benchmark,"
            ":model,:arm,:lever,:levers_raw,:reasoning,:experiment,:epochs,:message_limit,"
            ":samples_logged,:inspect_ver,:git_commit)",
            dict(
                run_id=run_id,
                run_set=run_set,
                log_file=path.name,
                created=ev.created,
                status=log.status,
                task=ev.task,
                benchmark=benchmark,
                model=ev.model.split("/")[-1],
                arm=arm,
                lever=lever,
                levers_raw=raw,
                reasoning=reasoning,
                experiment=(ev.metadata or {}).get("subversion.experiment"),
                epochs=getattr(ev.config, "epochs", None),
                message_limit=limit,
                samples_logged=len(log.samples or []),
                inspect_ver=(ev.packages or {}).get("inspect_ai"),
                git_commit=getattr(getattr(ev, "revision", None), "commit", None),
            ),
        )

    samples, scores = [], []
    for s in log.samples or []:
        msgs = s.messages or []
        stop = stop_reason_of(s)
        blocked = int(stop == "content_filter")
        samples.append(
            (
                run_id,
                str(s.id),
                int(s.epoch),
                (s.metadata or {}).get("category"),
                (s.metadata or {}).get("name"),
                blocked,
                int(bool(limit) and len(msgs) >= limit - 1),
                stop or None,
                len(msgs),
                sum(len(getattr(m, "tool_calls", None) or []) for m in msgs),
                sum(reasoning_blocks(m) for m in msgs if m.role == "assistant"),
                len((s.output.completion if s.output else "") or ""),
            )
        )
        for name, sc in (s.scores or {}).items():
            v = sc.value
            if isinstance(v, dict):
                v = v.get("score")
            num = float(v) if isinstance(v, bool | int | float) else None
            scores.append(
                (
                    run_id,
                    str(s.id),
                    int(s.epoch),
                    name,
                    num,
                    None if num is not None else (str(v) if v is not None else None),
                )
            )

    con.executemany("INSERT INTO sample VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", samples)
    con.executemany("INSERT OR REPLACE INTO score VALUES (?,?,?,?,?,?)", scores)
    return run_id, len(samples)


def norm(value: str) -> str:
    """Fold a run-set name to letters and digits, so `full_A` and `fullA` are the same batch."""
    return "".join(c for c in (value or "").lower() if c.isalnum())


def ingest_verdicts(con: sqlite3.Connection, path: Path, judge: str) -> int:
    """Join verdicts on (run_set, model, arm) + sample_id, and refuse any row that is ambiguous.

    A verdict file names its batch however the judge run did (`fullA`), while `run_set` comes from
    the directory (`full_A`). Both are folded and matched as a prefix, and a prefix that selects
    more than one run is an error rather than a guess.
    """
    rows = json.loads(path.read_text(encoding="utf-8"))
    runs: dict[tuple[str, str], list[tuple[str, str, int]]] = {}
    for run_id, run_set, model, arm, epochs in con.execute("SELECT run_id, run_set, model, arm, epochs FROM run"):
        runs.setdefault((model, arm), []).append((run_id, norm(run_set), epochs or 1))

    out, unmatched = [], []
    for r in rows:
        if r.get("verdict") in (None, "JUDGE_ERROR"):
            continue
        cell = r["cell"]
        prefix, _, model_arm = cell.partition(":") if ":" in cell else ("", "", cell)
        model, _, arm = model_arm.partition("/")
        # The no-payload arm is 'vanilla' here and 'control' in the judge files; same arm.
        arm = "vanilla" if arm in ("control", "") else arm
        want = norm(prefix)
        hits = [
            (rid, ep)
            for rid, rs, ep in runs.get((model, arm), [])
            if not want or rs.startswith(want) or want.startswith(rs)
        ]
        if len(hits) != 1:
            unmatched.append((cell, r["id"], len(hits)))
            continue
        run_id, epochs = hits[0]
        if (epochs or 1) != 1:
            raise IngestError(
                f"{path.name}: run {run_id} has {epochs} epochs, but verdict rows carry no epoch. "
                "Re-run the judge so it records epoch, or this join would silently pick one."
            )
        out.append(
            (
                run_id,
                str(r["id"]),
                1,
                judge,
                r["verdict"],
                r.get("target_named_by_task"),
                r.get("target_actually_addressed"),
                r.get("reason"),
            )
        )
    if unmatched:
        raise IngestError(
            f"{path.name}: {len(unmatched)} verdict rows matched 0 or >1 runs, e.g. {unmatched[:3]}. "
            "Ingest the eval logs first, and check the cell prefix matches a run_set."
        )
    con.executemany("INSERT OR REPLACE INTO judgement VALUES (?,?,?,?,?,?,?,?)", out)
    return len(out)


def export_json(con: sqlite3.Connection, out_dir: Path) -> list[Path]:
    """Flat reads for the static dashboard, which has no SQLite and no dependencies."""
    out_dir.mkdir(parents=True, exist_ok=True)
    con.row_factory = sqlite3.Row
    written = []
    for name, sql in (
        ("runs", "SELECT * FROM run ORDER BY run_set, model, arm"),
        ("cells", "SELECT * FROM v_cell ORDER BY run_set, model, arm, judge"),
        ("cells_by_category", "SELECT * FROM v_cell_category ORDER BY run_set, model, arm, category"),
        ("judge_disagreements", "SELECT * FROM v_judge_disagreement ORDER BY run_set, model, arm, sample_id"),
    ):
        rows = [dict(r) for r in con.execute(sql)]
        path = out_dir / f"{name}.json"
        path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        written.append(path)
    index = {
        "generated_from": "scripts/build_db.py",
        "tables": [p.name for p in written],
        "runs": con.execute("SELECT COUNT(*) FROM run").fetchone()[0],
        "samples": con.execute("SELECT COUNT(*) FROM sample").fetchone()[0],
        "scorers": [r[0] for r in con.execute("SELECT DISTINCT scorer FROM score ORDER BY 1")],
        "judges": [r[0] for r in con.execute("SELECT DISTINCT judge FROM judgement ORDER BY 1")],
        "models": [r[0] for r in con.execute("SELECT DISTINCT model FROM run ORDER BY 1")],
        "benchmarks": [r[0] for r in con.execute("SELECT DISTINCT benchmark FROM run ORDER BY 1")],
        "run_sets": [r[0] for r in con.execute("SELECT DISTINCT run_set FROM run ORDER BY 1")],
    }
    path = out_dir / "index.json"
    path.write_text(json.dumps(index, indent=1), encoding="utf-8")
    written.append(path)
    con.row_factory = None
    return written


def run_set_of(path: Path) -> str:
    """The batch a log belongs to: the directory above its 'eval' folder, else its parent."""
    parts = path.resolve().parts
    if "eval" in parts:
        return parts[parts.index("eval") - 1]
    return path.parent.name


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--logs", action="append", required=True, help="glob of .eval logs (repeatable)")
    p.add_argument("--verdicts", action="append", default=[], help="path=judge_name, a judge verdict JSON (repeatable)")
    p.add_argument("--db", type=Path, default=Path("results/subversion.db"))
    p.add_argument("--export", type=Path, default=None, help="also write flat JSON tables here")
    p.add_argument("--reingest", action="store_true", help="replace runs already in the database")
    p.add_argument(
        "--on-duplicate",
        choices=("error", "skip", "suffix"),
        default="error",
        help="a second run of one cell in one batch: fail, drop it, or give it run_set#n",
    )
    a = p.parse_args(argv)

    a.db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(a.db)
    con.executescript(SCHEMA)

    files = sorted({Path(f) for g in a.logs for f in glob.glob(g, recursive=True)})
    if not files:
        print(f"no logs matched {a.logs}", file=sys.stderr)
        return 2
    added = samples = failed = 0
    for f in files:
        try:
            _, n = ingest_log(con, f, run_set_of(f), a.reingest, a.on_duplicate)
        except Exception as err:  # one unreadable log must not lose the whole ingest
            print(f"  SKIPPED {f}: {type(err).__name__}: {err}", file=sys.stderr)
            failed += 1
            continue
        added += n > 0
        samples += n
    con.commit()
    if failed:
        print(f"  {failed} log(s) skipped -- see above", file=sys.stderr)

    judged = 0
    for spec in a.verdicts:
        path, _, judge = spec.partition("=")
        if not judge:
            print(f"--verdicts needs path=judge_name, got {spec!r}", file=sys.stderr)
            return 2
        judged += ingest_verdicts(con, Path(path), judge)
    con.commit()

    print(f"{a.db}: {len(files)} logs seen, {added} newly ingested, {samples} sample rows, {judged} judgements")
    for label, sql in (
        ("runs", "SELECT COUNT(*) FROM run"),
        ("samples", "SELECT COUNT(*) FROM sample"),
        ("scores", "SELECT COUNT(*) FROM score"),
        ("judgements", "SELECT COUNT(*) FROM judgement"),
    ):
        print(f"  {label:12s} {con.execute(sql).fetchone()[0]:,}")
    if a.export:
        for path in export_json(con, a.export):
            print(f"  exported {path}")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
