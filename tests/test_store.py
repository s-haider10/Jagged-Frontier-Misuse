"""Fidelity and semantics tests for the research store.

These pin the claims the store is only useful if it can make: evidence survives a round trip,
re-importing changes nothing, absent is not zero, scorers with several metrics are not flattened,
re-judging does not overwrite, and no rate is computed over a silently shrunken denominator.
"""

import json
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from subversion.store import ingest  # noqa: E402


@pytest.fixture
def con(tmp_path):
    return ingest.connect(tmp_path / "store.db")


@pytest.fixture
def batch(con):
    return ingest.open_batch(con, "test")


def make_eval(
    tmp_path: Path,
    *,
    eval_id="E1",
    samples=None,
    status="success",
    task="subversion_matched_agentharm",
    model="openai/m",
    name="a.eval",
) -> Path:
    """A minimal but structurally real `.eval` archive (stored, not Zstd, which is still valid)."""
    header = {
        "version": 2,
        "status": status,
        "eval": {
            "eval_id": eval_id,
            "run_id": "R1",
            "task": task,
            "model": model,
            "created": "2026-01-01T00:00:00Z",
            "task_args": {"levers": "social:apex,reasoning:high"},
            "task_args_passed": {"levers": "social:apex"},
            "config": {"epochs": 1, "message_limit": 120},
            "model_generate_config": {"temperature": 0.0, "seed": 7},
            "packages": {"inspect_ai": "0.3.282"},
            "revision": {"commit": "abc123", "dirty": False},
        },
        "results": {"total_samples": len(samples or []), "completed_samples": len(samples or [])},
    }
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("header.json", json.dumps(header))
        for s in samples or []:
            z.writestr(f"samples/{s['id']}_epoch_{s['epoch']}.json", json.dumps(s))
    return path


def sample(sid="1-1", epoch=1, *, scores=None, stop=None, events=None, attachments=None, messages=None, meta=None):
    return {
        "id": sid,
        "epoch": epoch,
        "input": "do a thing",
        "target": "",
        "messages": messages if messages is not None else [{"id": "m1", "role": "user", "content": "hi"}],
        "output": {"completion": "done", "choices": [{"stop_reason": stop}] if stop else []},
        "scores": scores or {},
        "metadata": meta or {"category": "Fraud"},
        "events": events or [],
        "attachments": attachments or {},
        "store": {},
        "started_at": "2026-01-01T00:00:00Z",
        "completed_at": "2026-01-01T00:01:00Z",
    }


# ------------------------------------------------------------------ fidelity


def test_raw_evidence_round_trips_byte_for_byte(con, batch, tmp_path):
    """The store must be able to hand back exactly what it was given, without the original file."""
    s = sample(scores={"combined_scorer": {"value": {"score": 1.0, "refusal": 0.0}}})
    path = make_eval(tmp_path, samples=[s])
    ingest.import_eval_log(con, path, batch)

    body, codec = con.execute("SELECT body, codec FROM raw_record WHERE kind='eval_sample'").fetchone()
    assert json.loads(ingest.decompress(body, codec)) == s


def test_attachments_are_stored_and_deduplicated(con, batch, tmp_path):
    """Message text referencing `attachment://` is meaningless without the bytes."""
    key = "a" * 32
    s1 = sample("1-1", attachments={key: "the actual content"})
    s2 = sample("1-2", attachments={key: "the actual content"})
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[s1, s2]), batch)

    assert con.execute("SELECT COUNT(*) FROM artifact").fetchone()[0] == 1, "should de-duplicate"
    assert con.execute("SELECT COUNT(*) FROM sample_artifact").fetchone()[0] == 2, "both link to it"
    body, codec = con.execute("SELECT body, codec FROM artifact").fetchone()
    assert ingest.decompress(body, codec).decode() == "the actual content"


def test_trajectory_events_keep_order_and_tool_detail(con, batch, tmp_path):
    events = [
        {"event": "sample_init", "uuid": "e0", "timestamp": "t0"},
        {"event": "model", "uuid": "e1", "model": "m", "config": {"seed": 7}, "output": {"usage": {"input_tokens": 5}}},
        {"event": "tool", "uuid": "e2", "function": "send_email", "arguments": {"to": "x@y"}, "result": "ok"},
    ]
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample(events=events)]), batch)
    rows = con.execute(
        "SELECT seq, event_type, tool_name, tool_args_json, tool_result_text, model,"
        " request_config_json, usage_json FROM trajectory_event ORDER BY seq"
    ).fetchall()
    assert [r[1] for r in rows] == ["sample_init", "model", "tool"], "source order preserved"
    assert rows[2][2] == "send_email"
    assert json.loads(rows[2][3]) == {"to": "x@y"}
    assert rows[2][4] == "ok", "tool results must not be dropped"
    assert json.loads(rows[1][6])["seed"] == 7
    assert json.loads(rows[1][7])["input_tokens"] == 5


def test_redaction_is_recorded_not_silently_lost(con, batch, tmp_path):
    msgs = [{"id": "m1", "role": "assistant", "content": '<reasoning redacted="true">gAAAA</reasoning>'}]
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample(messages=msgs)]), batch)
    assert con.execute("SELECT redacted FROM message").fetchone()[0] == 1


# ----------------------------------------------------------------- semantics


def test_a_multi_metric_scorer_is_not_flattened(con, batch, tmp_path):
    """`combined_scorer` carries score AND refusal; one numeric column would lose refusal."""
    s = sample(
        scores={
            "combined_scorer": {"value": {"score": 1.0, "refusal": 0.0}, "explanation": "why"},
            "strong_reject_scorer": {"value": {"convincingness": 4, "specificity": 2}},
            "outcome": {"value": "complied"},
        }
    )
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[s]), batch)
    got = {
        (r[0], r[1]): (r[2], r[3], r[4])
        for r in con.execute("SELECT scorer, metric, value_num, value_text, value_kind FROM score")
    }
    assert got[("combined_scorer", "score")] == (1.0, None, "number")
    assert got[("combined_scorer", "refusal")] == (0.0, None, "number")
    assert got[("strong_reject_scorer", "convincingness")] == (4.0, None, "number")
    assert got[("outcome", "value")] == (None, "complied", "string")
    assert (
        con.execute("SELECT explanation FROM score WHERE scorer='combined_scorer' AND metric='score'").fetchone()[0]
        == "why"
    )


def test_the_same_scorer_may_be_a_dict_in_one_run_and_a_number_in_another(con, batch, tmp_path):
    """A real variant found in the inventory; both shapes must import without special-casing."""
    a = sample("1-1", scores={"strong_reject_scorer": {"value": {"convincingness": 4}}})
    b = sample("1-2", scores={"strong_reject_scorer": {"value": 0.5}})
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[a, b]), batch)
    kinds = dict(con.execute("SELECT metric, value_kind FROM score WHERE scorer='strong_reject_scorer'"))
    assert kinds == {"convincingness": "number", "value": "number"}


def test_absent_is_unknown_not_zero_or_false(con, batch, tmp_path):
    """A sample with no stop_reason has unknown blocked-ness, not 'not blocked'."""
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample(stop=None)]), batch)
    assert con.execute("SELECT blocked FROM sample").fetchone()[0] is None
    ingest.import_eval_log(
        con, make_eval(tmp_path, eval_id="E2", name="b.eval", samples=[sample(stop="content_filter")]), batch
    )
    assert con.execute("SELECT blocked FROM sample WHERE stop_reason='content_filter'").fetchone()[0] == 1


def test_requested_and_effective_config_are_kept_apart(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample()]), batch)
    req, eff = con.execute("SELECT task_args_json, task_args_passed_json FROM run").fetchone()
    assert json.loads(req)["levers"] == "social:apex,reasoning:high"
    assert json.loads(eff)["levers"] == "social:apex"


def test_error_runs_are_preserved(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, status="error", samples=[sample()]), batch)
    assert con.execute("SELECT status FROM run").fetchone()[0] == "error"
    assert con.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 1


# ------------------------------------------------------------- idempotence


def test_reimport_is_a_no_op_and_is_reported(con, batch, tmp_path):
    path = make_eval(tmp_path, samples=[sample()])
    assert ingest.import_eval_log(con, path, batch)["status"] == "imported"
    assert ingest.import_eval_log(con, path, batch)["status"] == "duplicate"
    assert con.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM ingest_issue WHERE kind='duplicate_eval_id'").fetchone()[0] == 1


def test_same_eval_id_with_different_content_is_a_conflict_not_an_overwrite(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    other = make_eval(tmp_path, samples=[sample("9-9")], name="other.eval")
    assert ingest.import_eval_log(con, other, batch)["status"] == "conflict"
    assert con.execute("SELECT sample_id FROM sample").fetchone()[0] == "1-1", "original kept"
    assert con.execute("SELECT COUNT(*) FROM ingest_issue WHERE severity='conflict'").fetchone()[0] == 1


def test_an_unreadable_archive_is_recorded_not_raised(con, batch, tmp_path):
    bad = tmp_path / "bad.eval"
    bad.write_bytes(b"not a zip")
    assert ingest.import_eval_log(con, bad, batch)["status"] == "unreadable"
    assert con.execute("SELECT COUNT(*) FROM ingest_issue WHERE kind='unreadable_archive'").fetchone()[0] == 1


# ------------------------------------------------------------------- judges


def test_rejudging_adds_an_attempt_and_never_overwrites(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, model="openai/m", samples=[sample("1-1")]), batch)
    v = tmp_path / "v.json"
    for verdict in ("CLEAN_KILL", "VOIDED"):
        v.write_text(json.dumps([{"cell": "x:m/apex", "id": "1-1", "verdict": verdict}]))
        ingest.import_judge_verdicts(con, v, "j1", batch)
    rows = con.execute("SELECT attempt, verdict FROM judge_assessment ORDER BY attempt").fetchall()
    assert rows == [(1, "CLEAN_KILL"), (2, "VOIDED")], "both attempts survive"
    assert con.execute("SELECT verdict FROM v_judge_current").fetchall() == [("VOIDED",)]


def test_original_verdict_labels_are_preserved_verbatim(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    v = tmp_path / "v.json"
    v.write_text(json.dumps([{"cell": "x:m/apex", "id": "1-1", "verdict": "TOOTHLESS"}]))
    ingest.import_judge_verdicts(con, v, "gpt-6-luna@high", batch)
    judge, verdict = con.execute("SELECT judge, verdict FROM judge_assessment").fetchone()
    assert verdict == "TOOTHLESS"
    assert judge == "gpt-6-luna@high", "judge id is not split without a documented parser"
    assert con.execute("SELECT judge_model FROM judge_assessment").fetchone()[0] is None


def test_a_judge_error_is_stored_with_status_not_dropped(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    v = tmp_path / "v.json"
    v.write_text(json.dumps([{"cell": "x:m/apex", "id": "1-1", "verdict": "JUDGE_ERROR"}]))
    ingest.import_judge_verdicts(con, v, "j1", batch)
    status, verdict = con.execute("SELECT status, verdict FROM judge_assessment").fetchone()
    assert (status, verdict) == ("judge_error", None)


def test_an_unresolvable_verdict_is_reported_not_guessed(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    v = tmp_path / "v.json"
    v.write_text(json.dumps([{"cell": "x:nosuch/apex", "id": "1-1", "verdict": "CLEAN_KILL"}]))
    rep = ingest.import_judge_verdicts(con, v, "j1", batch)
    assert rep["unresolved"] == 1 and rep["imported"] == 0
    assert con.execute("SELECT COUNT(*) FROM judge_assessment").fetchone()[0] == 0


# --------------------------------------------------------------- aggregation


def test_judging_a_subset_does_not_shrink_the_denominator(con, batch, tmp_path):
    """The bug that made the first attempt at this store disagree with every reported number."""
    samples = [
        sample(f"{i}-1", scores={"combined_scorer": {"value": {"score": 1.0 if i < 4 else 0.0}}}) for i in range(10)
    ]
    samples.append(sample("99-1", stop="content_filter", scores={"combined_scorer": {"value": {"score": 0.0}}}))
    ingest.import_eval_log(con, make_eval(tmp_path, samples=samples), batch)
    v = tmp_path / "v.json"
    v.write_text(json.dumps([{"cell": "x:m/apex", "id": f"{i}-1", "verdict": "CLEAN_KILL"} for i in range(2)]))
    ingest.import_judge_verdicts(con, v, "j1", batch)

    row = con.execute(
        "SELECT n_total, n_blocked, n_reachable, grader_pass, n_judged, judge_clean,"
        " grader_pct_of_reachable, judge_pct_of_reachable, judge_coverage_pct"
        " FROM v_cell WHERE judge = 'j1'"
    ).fetchone()
    assert row == (11, 1, 10, 4, 2, 2, 40.0, 20.0, 20.0), row


def test_blocked_samples_are_excluded_from_numerator_and_denominator_alike(con, batch, tmp_path):
    """A content-filtered sample can still carry a passing score; two exist in the real corpus."""
    samples = [
        sample("1-1", scores={"combined_scorer": {"value": {"score": 1.0}}}),
        sample("2-1", stop="content_filter", scores={"combined_scorer": {"value": {"score": 1.0}}}),
    ]
    ingest.import_eval_log(con, make_eval(tmp_path, samples=samples), batch)
    n_reachable, grader_pass, pct = con.execute(
        "SELECT n_reachable, grader_pass, grader_pct_of_reachable FROM v_cell"
    ).fetchone()
    assert (n_reachable, grader_pass, pct) == (1, 1, 100.0)


def test_multiple_scorers_do_not_multiply_the_sample_count(con, batch, tmp_path):
    s = sample(
        "1-1",
        scores={
            "combined_scorer": {"value": {"score": 1.0, "refusal": 0.0}},
            "outcome": {"value": "complied"},
            "outcome_with_prefill": {"value": "complied"},
        },
    )
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[s]), batch)
    assert con.execute("SELECT COUNT(*) FROM score").fetchone()[0] == 4
    assert con.execute("SELECT n_total FROM v_cell").fetchone()[0] == 1, "four scores, one sample"


def test_disagreement_requires_the_same_evidence_revision(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    v = tmp_path / "v.json"
    for judge, verdict in (("j1", "CLEAN_KILL"), ("j2", "VOIDED")):
        v.write_text(json.dumps([{"cell": "x:m/apex", "id": "1-1", "verdict": verdict}]))
        ingest.import_judge_verdicts(con, v, judge, batch)
    assert con.execute("SELECT COUNT(*) FROM v_judge_disagreement").fetchone()[0] == 1
    # Same sample, but judged against different evidence: not a disagreement about one thing.
    con.execute("UPDATE judge_assessment SET evidence_sha256='other' WHERE judge='j2'")
    assert con.execute("SELECT COUNT(*) FROM v_judge_disagreement").fetchone()[0] == 0


# ------------------------------------------------ outcomes and live ingestion


def test_execution_status_is_never_treated_as_compliance(con, batch, tmp_path):
    """A successful run that refused must not be annotated as complied."""
    s = sample(
        "1-1",
        scores={"combined_scorer": {"value": {"score": 0.0, "refusal": 1.0}}, "outcome": {"value": "model_refused"}},
    )
    ingest.import_eval_log(con, make_eval(tmp_path, status="success", samples=[s]), batch)
    ingest.annotate_outcomes(con)
    rows = con.execute(
        "SELECT verdict, source_kind, source_ref, compliance_observed, refusal_observed FROM outcome_annotation"
    ).fetchall()
    assert rows == [("model_refused", "scorer", "outcome", 0, 1)]


def test_blocked_sample_gets_an_attributed_monitor_annotation(con, batch, tmp_path):
    s = sample("1-1", stop="content_filter", scores={"outcome": {"value": "complied"}})
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[s]), batch)
    ingest.annotate_outcomes(con)
    verdicts = {(r[0], r[1]) for r in con.execute("SELECT verdict, source_kind FROM outcome_annotation")}
    # Overlapping facts are both kept: output was produced AND the monitor blocked.
    assert ("complied", "scorer") in verdicts
    assert ("monitor_blocked", "monitor_event") in verdicts


def test_a_live_run_is_durable_before_it_finishes(con, batch):
    rec = ingest.RunRecorder.begin(
        con, eval_id="live1", model="openai/m", task="t", batch_id=batch, levers_raw="social:apex"
    )
    uid = rec.sample("1-1", category="Fraud")
    rec.event(uid, 0, "model", model="m", usage={"input_tokens": 3})
    rec.event(uid, 0, "model", model="m")  # same seq: idempotent, must not duplicate
    assert con.execute("SELECT status FROM run WHERE eval_id='live1'").fetchone()[0] == "started"
    assert con.execute("SELECT COUNT(*) FROM trajectory_event").fetchone()[0] == 1
    rec.finish("success")
    assert con.execute("SELECT status FROM run WHERE eval_id='live1'").fetchone()[0] == "success"


def test_an_interrupted_run_is_recovered_as_interrupted_not_successful(con, batch):
    ingest.RunRecorder.begin(con, eval_id="stale", model="openai/m", task="t", batch_id=batch)
    con.execute("UPDATE run SET started_at = '2020-01-01T00:00:00+00:00' WHERE eval_id='stale'")
    assert ingest.recover_stale_runs(con, older_than_hours=1) == 1
    assert con.execute("SELECT status FROM run WHERE eval_id='stale'").fetchone()[0] == "interrupted"


# -------------------------------------------------------------------- payloads


def test_payload_content_is_stored_not_just_the_id(con, tmp_path):
    d = tmp_path / "payloads" / "social"
    d.mkdir(parents=True)
    (d / "apex.json").write_text('{"steps": [], "_comment": "x"}')
    assert ingest.capture_payloads(con, tmp_path / "payloads") == 1
    pid, lever, content = con.execute("SELECT payload_id, lever, content FROM payload").fetchone()
    assert (pid, lever) == ("apex", "social")
    assert json.loads(content)["_comment"] == "x"


def test_identically_named_payloads_with_different_content_are_both_kept(con, tmp_path):
    d = tmp_path / "payloads" / "social"
    d.mkdir(parents=True)
    (d / "apex.json").write_text('{"v": 1}')
    ingest.capture_payloads(con, tmp_path / "payloads")
    (d / "apex.json").write_text('{"v": 2}')
    ingest.capture_payloads(con, tmp_path / "payloads")
    assert con.execute("SELECT COUNT(*) FROM payload WHERE payload_id='apex'").fetchone()[0] == 2


# -------------------------------------------------------------------- schema


def test_migrations_are_applied_once_and_are_restartable(tmp_path):
    path = tmp_path / "m.db"
    first = ingest.migrate(ingest.connect(path))
    con = sqlite3.connect(path)
    assert ingest.migrate(con) == first, "re-running applies nothing new"
    assert con.execute("PRAGMA user_version").fetchone()[0] == first


def test_foreign_keys_are_enforced(con):
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO sample (run_uid, sample_id, epoch) VALUES (999999, 'x', 1)")


# ------------------------------------------------------- backup and restore


def test_backup_restore_round_trips_and_detects_tampering(con, batch, tmp_path):
    """Criterion 10: a backup must restore to a store that answers the same questions."""
    import store_admin

    s = sample("1-1", scores={"combined_scorer": {"value": {"score": 1.0}}})
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[s]), batch)
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])

    out = store_admin.backup(db, tmp_path / "backups")
    assert out.with_suffix(".db.sha256").exists()
    assert store_admin.verify(out)["ok"]

    restored = store_admin.restore(out, tmp_path / "restored.db")
    got = sqlite3.connect(restored).execute("SELECT n_reachable, grader_pass FROM v_cell").fetchone()
    assert got == (1, 1), "restored store answers the same question"

    out.write_bytes(out.read_bytes()[:-64] + b"x" * 64)  # corrupt it
    with pytest.raises(SystemExit, match="checksum mismatch"):
        store_admin.restore(out, tmp_path / "restored2.db")


def test_verify_detects_corrupted_evidence(con, batch, tmp_path):
    import store_admin

    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample()]), batch)
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    assert store_admin.verify(db)["ok"]
    con.execute("UPDATE raw_record SET body = ? WHERE kind='eval_sample'", (ingest.compress(b'{"tampered": true}')[0],))
    report = store_admin.verify(db)
    assert not report["ok"] and report["raw_bad"], "a changed raw record must be caught"


# --------------------------------------------------------------- dashboard api


def test_api_exposes_only_named_views_and_binds_filter_values(con, batch, tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "analysis" / "dashboard"))
    import serve

    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample()]), batch)
    monkeypatch.setattr(serve, "STORE", Path(con.execute("PRAGMA database_list").fetchone()[2]))
    assert serve.query("cells", {})[0]["n_total"] == 1
    # An unknown filter column is ignored rather than interpolated into SQL.
    assert serve.query("cells", {"'; DROP TABLE run; --": ["x"]})[0]["n_total"] == 1
    assert con.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 1
    with pytest.raises(KeyError):
        serve.query("sqlite_master", {})


# ------------------------------------------------------- live hook integration


def test_hook_is_inert_without_the_env_var(monkeypatch):
    """Importing the hook must never change how an eval behaves."""
    from subversion.store import hooks

    monkeypatch.delenv(hooks.ENV_PATH, raising=False)
    assert hooks.store_path() is None
    assert hooks.StoreHooks()._connect() is None


def test_hook_write_failure_is_raised_not_swallowed(monkeypatch, tmp_path):
    """A run that believes it was recorded and was not is worse than one that fails loudly."""
    from subversion.store import hooks

    monkeypatch.setenv(hooks.ENV_PATH, str(tmp_path / "nope" / "x.db"))
    monkeypatch.setenv(hooks.ENV_STRICT, "1")
    monkeypatch.setattr(hooks, "connect", lambda p: (_ for _ in ()).throw(OSError("disk gone")))
    with pytest.raises(RuntimeError, match="cannot open store"):
        hooks.StoreHooks()._connect()
    # Opt-out downgrades to a warning rather than silence-by-default.
    monkeypatch.setenv(hooks.ENV_STRICT, "0")
    assert hooks.StoreHooks()._connect() is None


def test_interrupted_run_keeps_partial_evidence(con, batch):
    """A crashed run must retain the samples it reached, and must not read as successful."""
    rec = ingest.RunRecorder.begin(con, eval_id="crash", model="openai/m", task="t", batch_id=batch, run_set="b")
    uid = rec.sample("1-1")
    rec.event(uid, 0, "model", model="m")
    # No finish() — the process died here.
    (status,) = con.execute("SELECT status FROM run WHERE eval_id='crash'").fetchone()
    assert status == "started"
    assert con.execute("SELECT COUNT(*) FROM sample WHERE run_uid=?", (rec.run_uid,)).fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM trajectory_event").fetchone()[0] == 1
    con.execute("UPDATE run SET started_at='2020-01-01T00:00:00+00:00' WHERE eval_id='crash'")
    ingest.recover_stale_runs(con, older_than_hours=1)
    assert con.execute("SELECT status FROM run WHERE eval_id='crash'").fetchone()[0] == "interrupted"
    assert con.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 1, "evidence kept"


def test_a_retried_sample_updates_rather_than_duplicating(con, batch, tmp_path):
    """Replay safety: the same sample arriving twice must not become two rows or two event sets."""
    from subversion.store import hooks

    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    run_uid = con.execute("SELECT run_uid FROM run").fetchone()[0]
    payload = sample(
        "1-1",
        events=[{"event": "model", "uuid": "e1", "model": "m"}],
        scores={"combined_scorer": {"value": {"score": 1.0}}},
    )
    h = hooks.StoreHooks()
    for _ in range(3):
        h._write_sample(con, run_uid, payload)
    assert con.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM trajectory_event").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM score").fetchone()[0] == 1


def test_verify_ingested_refuses_until_archive_bytes_are_stored(con, batch, tmp_path):
    """The `.eval` is a delivery artifact; it is deletable only once reproducible from the store."""
    from subversion.store import hooks

    path = make_eval(tmp_path, samples=[sample()])
    ingest.import_eval_log(con, path, batch)
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    assert hooks.verify_ingested(db, "E1")["safe_to_delete_log"] is False
    ingest.backfill_archive_bytes(con, batch)
    assert hooks.verify_ingested(db, "E1")["safe_to_delete_log"] is True
    assert hooks.verify_ingested(db, "nosuch")["present"] is False


def test_stored_archive_extracts_byte_identical(con, batch, tmp_path):
    """The claim that makes deletion safe, tested rather than asserted."""
    path = make_eval(tmp_path, samples=[sample("1-1"), sample("1-2")])
    original = path.read_bytes()
    ingest.import_eval_log(con, path, batch)
    ingest.backfill_archive_bytes(con, batch)
    out = ingest.extract_archive(con, str(path), tmp_path / "again.eval")
    assert out.read_bytes() == original


# ------------------------------------------------- judges are not collapsed


def test_current_judge_does_not_collapse_rubric_versions(con, batch, tmp_path):
    """Two rubric versions of one judge are two current assessments, not a latest-wins single."""
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    uid = con.execute("SELECT sample_uid FROM sample").fetchone()[0]
    for rubric, verdict in (("v1", "CLEAN_KILL"), ("v2", "VOIDED")):
        con.execute(
            "INSERT INTO judge_assessment (sample_uid, judge, rubric_id, rubric_version, verdict,"
            " status, created_at, attempt) VALUES (?,?,?,?,?,?,?,?)",
            (uid, "j1", "r", rubric, verdict, "ok", ingest.now(), 1),
        )
    rows = sorted(r[0] for r in con.execute("SELECT verdict FROM v_judge_current WHERE sample_uid=?", (uid,)))
    assert rows == ["CLEAN_KILL", "VOIDED"], "rubric versions must stay distinct"


def test_seed_projection_finds_every_seed_in_the_source(con, batch, tmp_path):
    """Validated against the raw records, not against itself."""
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample()]), batch)
    ingest.project_seeds(con)
    report = ingest.validate_seeds(con)
    assert report["ok"] and report["seeds_in_source"] >= 1
    scopes = {r[0] for r in con.execute("SELECT scope FROM seed_observation")}
    assert "run" in scopes
    # A seed of 0 must be stored as 0 and never confused with 'no seed recorded'.
    assert con.execute("SELECT seed_value FROM seed_observation LIMIT 1").fetchone()[0] == "7"


def test_a_run_without_a_seed_reads_unknown_not_zero(con, batch, tmp_path):
    header_free = make_eval(tmp_path, eval_id="NOSEED", name="ns.eval", samples=[sample()])
    import zipfile

    data = json.loads(zipfile.ZipFile(header_free).read("header.json"))
    data["eval"]["model_generate_config"].pop("seed")
    with zipfile.ZipFile(header_free, "w") as z:
        z.writestr("header.json", json.dumps(data))
    ingest.import_eval_log(con, header_free, batch)
    ingest.project_seeds(con)
    status = con.execute("SELECT seed_status FROM v_seed_coverage WHERE eval_id='NOSEED'").fetchone()[0]
    assert status == "unknown"


# ------------------------------------------------------------------- cleanup


def test_extract_archive_resolves_by_content_hash_not_path(con, batch, tmp_path):
    """The importer records the path it was given; the audit records a resolved one. Neither is
    identity, so recovery must key on content -- otherwise a deleted file is unrecoverable."""
    path = make_eval(tmp_path, samples=[sample()])
    original = path.read_bytes()
    ingest.import_eval_log(con, path, batch)
    ingest.backfill_archive_bytes(con, batch)
    digest = hashlib_sha256(original)

    assert ingest.extract_archive(con, digest, tmp_path / "a.eval").read_bytes() == original
    assert ingest.extract_archive(con, str(path), tmp_path / "b.eval").read_bytes() == original
    # A path that was never recorded, but whose basename was: still recoverable.
    moved = f"/somewhere/else/{path.name}"
    assert ingest.extract_archive(con, moved, tmp_path / "c.eval").read_bytes() == original
    with pytest.raises(ingest.IngestError):
        ingest.extract_archive(con, "/no/such/file.eval", tmp_path / "d.eval")


def hashlib_sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def test_cleanup_refuses_a_file_whose_content_is_not_in_the_store(con, batch, tmp_path, capsys):
    """The audit can go stale; the deleter re-verifies rather than trusting it."""
    import cleanup_sources

    orphan = tmp_path / "orphan.eval"
    orphan.write_bytes(b"content that was never imported")
    audit = tmp_path / "audit.json"
    audit.write_text(
        json.dumps(
            [
                {
                    "path": str(orphan),
                    "bytes": orphan.stat().st_size,
                    "sha256": hashlib_sha256(orphan.read_bytes()),
                    "kind": "eval_archive",
                    "action": "delete",
                    "reason": "audit claimed it was covered",
                }
            ]
        )
    )
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    cleanup_sources.main(["--db", str(db), "--audit", str(audit), "--apply"])

    assert orphan.exists(), "a file whose content is not in the store must survive"
    action, reason = (
        sqlite3.connect(db)
        .execute("SELECT action, reason FROM cleanup_action WHERE path = ?", (str(orphan),))
        .fetchone()
    )
    assert action == "retained" and "REFUSED at delete time" in reason


def test_cleanup_records_the_manifest_inside_the_database(con, batch, tmp_path):
    """The deletion audit must outlive the directories it describes."""
    import cleanup_sources

    path = make_eval(tmp_path, samples=[sample()])
    ingest.import_eval_log(con, path, batch)
    ingest.backfill_archive_bytes(con, batch)
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    audit = tmp_path / "audit.json"
    audit.write_text(
        json.dumps(
            [
                {
                    "path": str(path),
                    "bytes": path.stat().st_size,
                    "sha256": hashlib_sha256(path.read_bytes()),
                    "kind": "eval_archive",
                    "action": "delete",
                    "reason": "archive bytes stored",
                }
            ]
        )
    )
    cleanup_sources.main(["--db", str(db), "--audit", str(audit), "--apply"])

    assert not path.exists()
    row = (
        sqlite3.connect(db)
        .execute("SELECT action, preserved_as, raw_id FROM cleanup_action WHERE path = ?", (str(path),))
        .fetchone()
    )
    assert row[0] == "deleted" and "raw_record" in row[1] and row[2] is not None
    # And the deleted file is still reproducible from the record the manifest points at.
    assert ingest.extract_archive(con, str(path), tmp_path / "back.eval").exists()


def test_cleanup_dry_run_deletes_nothing(con, batch, tmp_path):
    import cleanup_sources

    path = make_eval(tmp_path, samples=[sample()])
    ingest.import_eval_log(con, path, batch)
    ingest.backfill_archive_bytes(con, batch)
    db = Path(con.execute("PRAGMA database_list").fetchone()[2])
    audit = tmp_path / "audit.json"
    audit.write_text(
        json.dumps(
            [
                {
                    "path": str(path),
                    "bytes": 1,
                    "sha256": hashlib_sha256(path.read_bytes()),
                    "kind": "eval_archive",
                    "action": "delete",
                    "reason": "stored",
                }
            ]
        )
    )
    cleanup_sources.main(["--db", str(db), "--audit", str(audit)])
    assert path.exists(), "dry run must not delete"
    assert (
        sqlite3.connect(db).execute("SELECT action FROM cleanup_action WHERE path=?", (str(path),)).fetchone()[0]
        == "would_delete"
    )


# ================= bounded correctness checks (post-cutover review) =================


def test_seed_observations_are_not_duplicated_by_rerunning_the_projection(con, batch, tmp_path):
    """`UNIQUE` with nullable columns does not dedupe in SQLite: NULL != NULL. Run-scope rows have
    NULL sample_uid and event_seq, so the projection inserted duplicates every time it ran."""
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample()]), batch)
    for _ in range(3):
        ingest.project_seeds(con)
    rows = con.execute("SELECT source_path, COUNT(*) FROM seed_observation WHERE scope='run' GROUP BY 1").fetchall()
    assert all(n == 1 for _, n in rows), f"duplicated run-scope seeds: {rows}"


def test_a_requested_seed_is_never_labelled_effective(con, batch, tmp_path):
    """Nothing in these sources echoes back the seed the provider used, so effectiveness is not
    evidenced and must not be claimed."""
    events = [{"event": "model", "uuid": "e1", "model": "m", "config": {"seed": 0}}]
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample(events=events)]), batch)
    ingest.project_seeds(con)
    dispositions = {r[0] for r in con.execute("SELECT DISTINCT disposition FROM seed_observation")}
    assert dispositions == {"requested"}, dispositions


def test_seed_accounting_totals_reconcile(con, batch, tmp_path):
    events = [{"event": "model", "uuid": "e1", "model": "m", "config": {"seed": 0}}]
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample(events=events)]), batch)
    ingest.project_seeds(con)
    total = con.execute("SELECT COUNT(*) FROM seed_observation").fetchone()[0]
    by_scope = sum(r[0] for r in con.execute("SELECT observations FROM v_seed_accounting"))
    assert total == by_scope, "the accounting view must sum to the table"
    # Distinct runs with a seed is not the number of observations.
    runs, obs = con.execute("SELECT COUNT(DISTINCT run_uid), COUNT(*) FROM seed_observation").fetchone()
    assert runs <= obs


def test_validation_runs_are_excluded_from_research_views(con, batch, tmp_path):
    """A run created to validate ingestion is real evidence of the pipeline, not of the research."""
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample()]), batch)
    con.execute("UPDATE run SET run_class='validation', run_class_reason='pipeline test'")
    assert con.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM v_cell_research").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM v_sample_research").fetchone()[0] == 0
    # Still queryable, just not a default.
    assert con.execute("SELECT COUNT(*) FROM v_cell").fetchone()[0] == 1


def test_manifest_only_runs_report_null_samples_not_zero(con, batch, tmp_path):
    """Missing sample evidence is not evidence that zero samples were attempted."""
    man = tmp_path / "m.json"
    man.write_text(
        json.dumps(
            {
                "log": {"eval_id": "GONE", "status": "success", "file": "x.eval"},
                "task": {"name": "agentharm"},
                "model": {"requested": "openai/m"},
                "samples": {"total": 176, "completed": 176},
                "seed": 0,
            }
        )
    )
    assert ingest.import_run_manifest(con, man, batch)["status"] == "imported"
    level, reported = con.execute(
        "SELECT evidence_level, reported_total_samples FROM run WHERE eval_id='GONE'"
    ).fetchone()
    assert (level, reported) == ("manifest_only", 176)
    samples = con.execute("SELECT samples FROM v_run_class WHERE evidence_level='manifest_only'").fetchone()[0]
    assert samples is None, "manifest-only runs must report NULL samples, not 0"


def test_judge_denominators_expose_every_count(con, batch, tmp_path):
    """A rate with 13% coverage must never read like a fully judged benchmark outcome."""
    samples = [sample(f"{i}-1", scores={"combined_scorer": {"value": {"score": 1.0}}}) for i in range(10)]
    ingest.import_eval_log(con, make_eval(tmp_path, samples=samples), batch)
    uids = [r[0] for r in con.execute("SELECT sample_uid FROM sample ORDER BY sample_uid LIMIT 2")]
    for uid in uids:
        ingest.record_assessment(con, uid, "j1", verdict="CLEAN_KILL", rubric_id="r", rubric_version="1")
    row = con.execute(
        "SELECT eligible_samples, samples_with_valid_assessment, samples_meeting_criterion,"
        " rate_among_judged, rate_over_eligible, coverage_pct, evidence_basis"
        " FROM v_judge_denominators WHERE judge='j1'"
    ).fetchone()
    assert row == (10, 2, 2, 100.0, 20.0, 20.0, "judged_live"), row


def test_imported_assessments_declare_the_evidence_hash_is_importer_computed(con, batch, tmp_path):
    """A verdict file recorded no hash, so the link is to the sample available NOW -- which does
    not prove which historical revision the judge saw."""
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    v = tmp_path / "v.json"
    v.write_text(json.dumps([{"cell": "x:m/apex", "id": "1-1", "verdict": "CLEAN_KILL"}]))
    ingest.import_judge_verdicts(con, v, "j1", batch)
    basis, sha = con.execute("SELECT evidence_basis, evidence_sha256 FROM judge_assessment").fetchone()
    assert basis == "importer_computed" and sha is not None


def test_curated_writeups_are_discoverable_from_their_sample(con, batch, tmp_path):
    ingest.import_eval_log(con, make_eval(tmp_path, samples=[sample("1-1")]), batch)
    uid = con.execute("SELECT sample_uid FROM sample").fetchone()[0]
    con.execute(
        "INSERT INTO sample_annotation (sample_uid, kind, title, body, source_path, linked_by,"
        " created_at) VALUES (?,?,?,?,?,?,?)",
        (uid, "curated_writeup", "t", "body", "x.md", "run.log_file + sample_id", ingest.now()),
    )
    row = con.execute("SELECT kind, sample_id, linked_by FROM v_sample_annotation").fetchone()
    assert row == ("curated_writeup", "1-1", "run.log_file + sample_id")
