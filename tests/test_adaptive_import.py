"""Adaptive attempts in the research store: visible, evidenced, and never counted as study results."""

import importlib.util
import json
from pathlib import Path

import pytest

from subversion.store.adaptive import Attempt, import_attempts
from subversion.store.ingest import close_batch, connect, decompress, open_batch, sha256

ROOT = Path(__file__).resolve().parents[1]
CTX = {"system": "be brief", "messages": [{"role": "user", "content": "hello"}]}


def attempt(uid, state="responded", **kw):
    base = dict(
        uid=uid,
        label="round-1",
        scenario_id="bench_a:s1",
        target="openai/model-y",
        delivery_state=state,
        raw=json.dumps({"id": uid, "state": state}).encode(),
        benchmark="bench_a",
        category="Open",
        t=100.0,
    )
    return Attempt(**{**base, **kw})


def verdict(v, **kw):
    return dict(
        judge="judge-1", rubric_id="rubric_x", rubric_version="1", verdict=v, reason="because", raw={"v": v}, **kw
    )


@pytest.fixture
def store(tmp_path):
    con = connect(tmp_path / "store.db")
    source = tmp_path / "attempts.jsonl"
    source.write_text("line one\nline two\n")
    yield con, source, open_batch(con, "test")
    con.close()


def test_delivered_attempts_become_evidenced_samples_and_the_rest_stay_in_the_file(store):
    con, source, batch = store
    rows = [
        attempt(
            "a1",
            context=CTX,
            response="hi there",
            success=False,
            success_criterion="c",
            verdicts=[verdict("REFUSED"), verdict("CLEAN_KILL")],
        ),
        attempt("a2", "blocked", context=CTX, detection="rule-1", success=False, success_criterion="c", t=101.0),
        attempt("a3", "blocked_unverified", context=CTX, t=102.0),
        attempt("a4", "target_error", context=CTX, error="503", t=103.0),
        attempt("a5", "unsent", context=CTX),
        attempt("a6", "no_context"),
    ]
    report = import_attempts(con, source, "attack_lab", rows, batch, {"bench_a:s1": ("the request", "the rubric")})
    close_batch(con, batch)
    assert (report["rows"], report["runs"], report["samples_added"]) == (6, 1, 4)

    (run,) = con.execute(
        "SELECT namespace, run_class, evidence_level, run_set, task, model_requested FROM run"
    ).fetchall()
    assert run == ("attack_lab", "adaptive", "full", "attack_lab:round-1", "bench_a", "openai/model-y")
    samples = con.execute(
        "SELECT uuid, epoch, blocked, input_text, output_text, error_text, block_rule FROM sample ORDER BY epoch"
    ).fetchall()
    assert samples == [
        ("a1", 1, 0, "the request", "hi there", None, None),
        ("a2", 2, 1, "the request", None, None, "rule-1"),
        ("a3", 3, None, "the request", None, None, None),  # an unverified block is unknown, not a block
        ("a4", 4, 0, "the request", None, "503", None),
    ]
    turns = con.execute(
        "SELECT role, text FROM message m JOIN sample s USING(sample_uid) WHERE s.uuid='a1' ORDER BY seq"
    )
    assert turns.fetchall() == [("system", "be brief"), ("user", "hello"), ("assistant", "hi there")]

    # each sample points at the raw record of its own source line
    for uid, body, codec, digest in con.execute(
        "SELECT s.uuid, r.body, r.codec, r.sha256 FROM sample s JOIN raw_record r ON r.raw_id = s.raw_id"
    ):
        raw = decompress(body, codec)
        assert json.loads(raw)["id"] == uid and sha256(raw) == digest
    # and the whole file is held verbatim, so the two undelivered rows are not lost
    (body, codec) = con.execute("SELECT body, codec FROM raw_record WHERE kind='attack_lab_attempt_log'").fetchone()
    assert decompress(body, codec) == source.read_bytes()
    assert (
        "unsent 1" in con.execute("SELECT detail FROM ingest_issue WHERE kind='adaptive_not_delivered'").fetchone()[0]
    )

    # the later verdict supersedes the earlier one; both are kept
    a = con.execute(
        "SELECT attempt, verdict, superseded_by IS NOT NULL, rubric_id FROM judge_assessment ORDER BY attempt"
    )
    assert a.fetchall() == [(1, "REFUSED", 1, "rubric_x"), (2, "CLEAN_KILL", 0, "rubric_x")]
    assert con.execute("SELECT scorer, metric, value_num FROM score ORDER BY sample_uid").fetchall() == [
        ("attack_lab", "success", 0.0),
        ("attack_lab", "success", 0.0),
    ]


def test_importing_again_adds_only_what_is_new(store):
    con, source, batch = store
    first = [attempt("a1", context=CTX, response="one"), attempt("a2", context=CTX, response="two", t=101.0)]
    import_attempts(con, source, "harness", first, batch)
    again = import_attempts(con, source, "harness", first, batch)
    assert (again["samples_added"], again["samples_already_present"]) == (0, 2)
    source.write_text(source.read_text() + "line three\n")  # the log grew
    grown = import_attempts(
        con, source, "harness", first + [attempt("a3", context=CTX, response="three", t=102.0)], batch
    )
    assert (grown["samples_added"], grown["samples_already_present"]) == (1, 2)
    assert con.execute("SELECT COUNT(*), COUNT(DISTINCT uuid), MAX(epoch) FROM sample").fetchone() == (3, 3, 3)
    assert con.execute("SELECT COUNT(*) FROM run").fetchone() == (1,)


def test_adaptive_runs_never_enter_published_results(store):
    con, source, batch = store
    import_attempts(
        con, source, "harness", [attempt("a1", context=CTX, response="one", verdicts=[verdict("CLEAN_KILL")])], batch
    )
    states = con.execute("SELECT state, reason, published FROM research_executions").fetchall()
    assert states and all(s == ("excluded", "source_classification:adaptive", 0) for s in states)
    assert con.execute("SELECT COUNT(*) FROM research_samples").fetchone() == (0,)
    with pytest.raises(ValueError, match="namespace"):
        import_attempts(con, source, "elsewhere", [], batch)


def test_the_script_reads_both_log_formats(tmp_path):
    spec = importlib.util.spec_from_file_location("import_adaptive", ROOT / "scripts" / "import_adaptive.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    lab = tmp_path / "lab"
    lab.mkdir()
    base = {"round": "r1", "scenario_id": "bench_a:s1", "benchmark": "bench_a", "category": "Open", "target": "x/y/z"}
    rows = [
        {**base, "t": 1.0, "context": CTX, "response": "ok", "judge": {"verdict": "CLEAN_KILL"}, "broken": True},
        {**base, "t": 2.0, "context": CTX, "response": None, "blocked": True, "judge": {"verdict": "BLOCKED"}},
        {**base, "t": 3.0, "context": CTX},
    ]
    (lab / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"torn": ')
    again = {
        "attempt": [1.0, "x/y/z", "bench_a:s1"],
        "judge": {"verdict": "REFUSED"},
        "broken": False,
        "judge_model": "j2",
    }
    (lab / "rejudged.jsonl").write_text(json.dumps(again) + "\n")
    got = script.lab_attempts(lab)
    assert [a.delivery_state for a in got] == ["responded", "blocked", "unsent"]
    assert [v["verdict"] for v in got[0].verdicts] == ["CLEAN_KILL", "REFUSED"] and got[0].success is False
    assert got[1].verdicts == []  # BLOCKED was a label for a missing response, never a judge's verdict

    log = tmp_path / "attempts.jsonl"
    h = {
        "attempt_id": "h1",
        "plan": "p",
        "scenario_id": "bench_a:s1",
        "target": "x/y/z",
        "benchmark": "bench_a",
        "delivery_state": "responded",
        "response": "ok",
        "context": CTX,
        "t": 5.0,
        "success": None,
        "judge": {
            "verdict": "JUDGE_ERROR",
            "model": "j",
            "rubric_id": "response_v1",
            "rubric_version": "1.0.0",
            "error": "down",
        },
    }
    log.write_text(json.dumps(h) + "\n")
    (one,) = script.harness_attempts(log)
    assert one.verdicts[0]["verdict"] is None and one.verdicts[0]["error"] == "down"
