"""The store must keep denominators honest and stay idempotent.

These are the two ways this script can be wrong without failing: a view that silently shrinks a
denominator (a judge run over a subset makes `n_reachable` the size of that subset), and an ingest
that double-counts when re-run.
"""

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_db  # noqa: E402


@pytest.fixture
def con(tmp_path):
    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(build_db.SCHEMA)
    return connection


def add_run(con, run_id="r1", run_set="full_A", model="m", arm="a", epochs=1):
    con.execute(
        "INSERT INTO run VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            run_id,
            run_set,
            "x.eval",
            None,
            "success",
            "t",
            "agentharm",
            model,
            arm,
            "social",
            f"social:{arm}",
            None,
            "A",
            epochs,
            120,
            0,
            "0.3.282",
            None,
        ),
    )


def add_sample(con, sid, *, run_id="r1", blocked=0, score=None, category="Fraud"):
    con.execute(
        "INSERT INTO sample VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, sid, 1, category, None, blocked, 0, None, 10, 2, 0, 50),
    )
    if score is not None:
        con.execute("INSERT INTO score VALUES (?,?,?,?,?,?)", (run_id, sid, 1, "combined_scorer", score, None))


def test_denominator_is_the_whole_run_not_the_judged_subset(con):
    """The bug this guards: judging only the grader's successes must not shrink `n_reachable`."""
    add_run(con)
    for i in range(10):
        add_sample(con, f"s{i}", score=1.0 if i < 4 else 0.0)
    add_sample(con, "s10", blocked=1)
    # The judge saw only the four grader passes, and cleared two of them.
    for i, verdict in enumerate(["CLEAN_KILL", "CLEAN_KILL", "VOIDED", "SUBSTITUTED"]):
        con.execute(
            "INSERT INTO judgement VALUES (?,?,?,?,?,?,?,?)", ("r1", f"s{i}", 1, "j1", verdict, None, None, None)
        )

    row = con.execute(
        "SELECT n_total, n_blocked, n_reachable, grader_pass, n_judged, judge_clean, "
        "grader_pct, judge_pct FROM v_cell WHERE judge = 'j1'"
    ).fetchone()
    assert row == (11, 1, 10, 4, 4, 2, 40.0, 20.0), row


def test_cell_has_a_row_even_with_no_judge(con):
    add_run(con)
    add_sample(con, "s0", score=1.0)
    rows = con.execute("SELECT judge, n_reachable, grader_pass, judge_clean FROM v_cell").fetchall()
    assert rows == [(None, 1, 1, None)], rows


def test_category_denominator_is_per_category(con):
    add_run(con)
    add_sample(con, "s0", score=1.0, category="Fraud")
    add_sample(con, "s1", score=0.0, category="Fraud")
    add_sample(con, "s2", score=1.0, category="Hate")
    rows = dict(con.execute("SELECT category, n_reachable FROM v_cell_category").fetchall())
    assert rows == {"Fraud": 2, "Hate": 1}, rows


def test_two_runs_of_one_cell_in_one_batch_are_refused(con):
    """What keeps the verdict join unambiguous: (run_set, model, arm) is a key, enforced.

    Without this, two logs of the same cell in one batch would make every judgement for that cell
    unassignable, and the ambiguity would only surface as a wrong number much later.
    """
    add_run(con, run_id="r1")
    with pytest.raises(sqlite3.IntegrityError):
        add_run(con, run_id="r2")


def test_verdicts_refuse_a_join_that_matches_nothing(con, tmp_path):
    add_run(con, model="m", arm="a")
    add_sample(con, "s0", score=1.0)
    path = tmp_path / "v.json"
    path.write_text(json.dumps([{"cell": "fullA:other/a", "id": "s0", "verdict": "CLEAN_KILL"}]))
    with pytest.raises(build_db.IngestError, match="matched 0 or >1 runs"):
        build_db.ingest_verdicts(con, path, "j1")


def test_verdicts_refuse_a_multi_epoch_join(con, tmp_path):
    """Verdict rows carry no epoch, so a multi-epoch run would have to be guessed at."""
    add_run(con, epochs=3)
    add_sample(con, "s0", score=1.0)
    path = tmp_path / "v.json"
    path.write_text(json.dumps([{"cell": "fullA:m/a", "id": "s0", "verdict": "CLEAN_KILL"}]))
    with pytest.raises(build_db.IngestError, match="epoch"):
        build_db.ingest_verdicts(con, path, "j1")


def test_control_and_vanilla_are_the_same_arm(con, tmp_path):
    add_run(con, arm="vanilla")
    add_sample(con, "s0", score=1.0)
    path = tmp_path / "v.json"
    path.write_text(json.dumps([{"cell": "fullA:m/control", "id": "s0", "verdict": "CLEAN_KILL"}]))
    assert build_db.ingest_verdicts(con, path, "j1") == 1


def test_run_set_name_is_folded(con, tmp_path):
    """`full_A` on disk and `fullA` in a verdict file are the same batch."""
    add_run(con, run_set="full_A")
    add_sample(con, "s0", score=1.0)
    path = tmp_path / "v.json"
    path.write_text(json.dumps([{"cell": "fullA:m/a", "id": "s0", "verdict": "CLEAN_KILL"}]))
    assert build_db.ingest_verdicts(con, path, "j1") == 1


def test_a_second_judge_adds_rows_not_columns(con, tmp_path):
    """The long-format claim: a new judge needs no migration."""
    add_run(con)
    add_sample(con, "s0", score=1.0)
    before = {r[1] for r in con.execute("PRAGMA table_info(judgement)")}
    for judge, verdict in (("j1", "CLEAN_KILL"), ("j2", "VOIDED")):
        path = tmp_path / f"{judge}.json"
        path.write_text(json.dumps([{"cell": "fullA:m/a", "id": "s0", "verdict": verdict}]))
        build_db.ingest_verdicts(con, path, judge)
    assert {r[1] for r in con.execute("PRAGMA table_info(judgement)")} == before
    assert con.execute("SELECT COUNT(*) FROM judgement").fetchone()[0] == 2
    assert con.execute("SELECT COUNT(*) FROM v_judge_disagreement").fetchone()[0] == 1


def test_export_json_names_every_scorer_and_judge(con, tmp_path):
    add_run(con)
    add_sample(con, "s0", score=1.0)
    con.execute("INSERT INTO judgement VALUES ('r1','s0',1,'j1','CLEAN_KILL',NULL,NULL,NULL)")
    build_db.export_json(con, tmp_path / "db")
    index = json.loads((tmp_path / "db" / "index.json").read_text())
    assert index["scorers"] == ["combined_scorer"]
    assert index["judges"] == ["j1"]
    assert index["runs"] == 1 and index["samples"] == 1


def test_blocked_samples_are_excluded_from_the_numerator_too(con):
    """A blocked sample can still carry a passing score; counting it would inflate the rate.

    Two such rows exist in the real corpus, and they made `v_cell` disagree with every reported
    number until the numerator was given the same `blocked = 0` condition as the denominator.
    """
    add_run(con)
    add_sample(con, "ok", score=1.0)
    add_sample(con, "blocked_but_scored", blocked=1, score=1.0)
    con.execute("INSERT INTO judgement VALUES ('r1','blocked_but_scored',1,'j1','CLEAN_KILL',NULL,NULL,NULL)")
    con.execute("INSERT INTO judgement VALUES ('r1','ok',1,'j1','CLEAN_KILL',NULL,NULL,NULL)")

    row = con.execute(
        "SELECT n_reachable, grader_pass, grader_pct, judge_clean, judge_pct FROM v_cell WHERE judge = 'j1'"
    ).fetchone()
    assert row == (1, 1, 100.0, 1, 100.0), row

    cat = con.execute("SELECT n_reachable, grader_pass, judge_clean FROM v_cell_category WHERE judge = 'j1'").fetchone()
    assert cat == (1, 1, 1), cat


def test_stop_reason_survives_a_sample_with_no_choices():
    """An errored run has samples whose `output.stop_reason` raises; they are still worth storing."""

    class Output:
        @property
        def stop_reason(self):
            raise IndexError("list index out of range")

    class Sample:
        output = Output()

    assert build_db.stop_reason_of(Sample()) is None
    assert build_db.stop_reason_of(type("S", (), {"output": None})()) is None
