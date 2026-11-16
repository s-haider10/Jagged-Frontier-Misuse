"""Small persistence helpers. Audit reads never migrate or modify the source database."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from subversion.scorers.judge import content_hash

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "results/store.db"
LABELS = ("completed", "not_completed", "uncertain")


@contextmanager
def connect(db: Path, *, write: bool = False):
    con = sqlite3.connect(db.resolve().as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args)]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_new(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def seal(data: dict, key: str) -> dict:
    return {**data, key: content_hash(data)}


def unseal(path: Path, key: str) -> dict:
    data = read_json(path)
    if data.get(key) != content_hash({k: v for k, v in data.items() if k != key}):
        raise ValueError(f"{path}: {key} mismatch; regenerate instead of editing frozen artifacts")
    return data


def audit(db: Path) -> dict:
    with connect(db) as con:
        return {
            "database": str(db.resolve()),
            "scope": "Canonical eligible trials; eligibility is not scientific validation.",
            "benchmarks": rows(
                con,
                """SELECT benchmark, COUNT(*) trials,
                COUNT(DISTINCT sample_id) sample_ids, COUNT(DISTINCT run_uid) runs
                FROM research_samples GROUP BY benchmark ORDER BY trials DESC""",
            ),
            "judges": rows(
                con,
                """SELECT judge, rubric_id, rubric_version, status, COUNT(*) n
                FROM judge_assessment GROUP BY 1,2,3,4 ORDER BY n DESC""",
            ),
            "annotations": rows(con, "SELECT kind, COUNT(*) n FROM sample_annotation GROUP BY kind"),
            "seed_coverage": rows(
                con,
                """SELECT seed_status,COUNT(*) n FROM research_executions
                WHERE published=1 GROUP BY seed_status""",
            ),
            "pending_executions": con.execute(
                "SELECT COUNT(*) FROM research_executions WHERE state='pending'"
            ).fetchone()[0],
            "next": "Export development review cases; create a separate held-out calibration packet.",
        }
