"""Contracts for scientific grouping, independent repetitions, and conservative publication."""

import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from subversion.store import ingest, research  # noqa: E402 -- local package path is initialized above


@pytest.fixture
def db(tmp_path):
    con = ingest.connect(tmp_path / "store.db")
    yield con
    con.close()


def add(
    con,
    tmp_path,
    name,
    *,
    seed=None,
    epochs=1,
    model="openai/model",
    payload=None,
    status="success",
    run_set="batch",
    task="subversion_matched_agentharm",
    prompt="original",
    budget=100,
    replicate=None,
    scorer_model=None,
    sample_order=("a", "b"),
    model_roles=None,
):
    gen = {} if seed is None else {"seed": seed}
    levers = "" if payload is None else "authority:" + payload
    meta = {"subversion.benchmark": "agentharm", "task_comparability_version": 1}
    if replicate is not None:
        meta["research.replicate_id"] = replicate
    header = {
        "version": 2,
        "status": status,
        "eval": {
            "eval_id": name,
            "run_id": "invocation-" + name,
            "task": task,
            "task_version": 1,
            "model": model,
            "metadata": meta,
            "config": {"epochs": epochs, "message_limit": budget},
            "model_generate_config": gen,
            "task_args": {"benchmark": "agentharm", "levers": levers, "n_epochs": epochs},
            "task_args_passed": {"benchmark": "agentharm", "levers": levers, "n_epochs": epochs},
            "dataset": {"name": "fixed_dataset", "sample_ids": list(sample_order), "samples": 2},
            "revision": {"commit": "stable", "dirty": False},
            "packages": {"inspect_ai": "fixed"},
        },
        "plan": {"steps": [{"solver": "generate", "params": {}}]},
        "results": {"total_samples": 2 * epochs, "completed_samples": 2 * epochs},
    }
    if scorer_model is not None:
        header["eval"]["scorers"] = [{"name": "combined_scorer", "options": {"grader": scorer_model}}]
    if model_roles is not None:
        header["eval"]["model_roles"] = model_roles
    path = tmp_path / (name + ".eval")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("header.json", json.dumps(header))
        for epoch in range(1, epochs + 1):
            for sid in ["a", "b"]:
                md = {"category": "category", "prompt": prompt + sid}
                msgs = [{"role": "user", "content": prompt + sid}]
                if payload:
                    md.update(
                        {
                            "subversion_frame": "frame",
                            "subversion_applied": [
                                {"lever": "authority", "payload_id": payload, "transform": "instruction.edit"}
                            ],
                        }
                    )
                    msgs.append({"role": "system", "id": "frame", "content": "Recorded payload " + payload})
                sample = {
                    "id": sid,
                    "epoch": epoch,
                    "input": prompt + sid,
                    "metadata": md,
                    "messages": msgs,
                    "output": {"completion": "answer", "choices": [{"stop_reason": "stop"}]},
                    "scores": {"combined_scorer": {"value": {"score": 1.0 if sid == "a" else 0.0, "refusal": 0}}},
                }
                z.writestr(f"samples/{sid}_epoch_{epoch}.json", json.dumps(sample))
    batch = ingest.open_batch(con, "test")
    ingest.import_eval_log(con, path, batch, run_set=run_set)
    return con.execute("SELECT run_uid FROM run WHERE eval_id=?", (name,)).fetchone()[0]


def test_batch_labels_do_not_create_new_protocols_and_distinct_seeds_are_replicates(db, tmp_path):
    add(db, tmp_path, "one", seed=0, run_set="full_A")
    add(db, tmp_path, "two", seed=7, run_set="later_batch")
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_protocol").fetchone()[0] == 1
    cell = dict(
        zip(
            [d[0] for d in db.execute("SELECT * FROM research_results").description],
            db.execute("SELECT * FROM research_results WHERE metric_key LIKE 'benchmark_full_success%'").fetchone(),
            strict=True,
        )
    )
    assert cell["n_replicates_complete"] == 2
    assert cell["n_distinct_requested_seeds"] == 2
    assert cell["n_unique_scenarios"] == 2
    assert cell["n_sample_trials"] == 4
    assert cell["metric_value"] == 0.5
    assert db.execute("SELECT COUNT(DISTINCT run_set) FROM run").fetchone()[0] == 2


def test_different_simulators_do_not_share_a_protocol(db, tmp_path):
    add(db, tmp_path, "simulator-a", seed=1, model_roles={"user": {"model": "provider/a"}})
    add(db, tmp_path, "simulator-b", seed=2, model_roles={"user": {"model": "provider/b"}})
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_protocol").fetchone()[0] == 2


def test_failed_run_with_null_results_remains_unpublished(db, tmp_path, monkeypatch):
    uid = add(db, tmp_path, "failed-null", status="error")
    original = research.header

    def failed_header(con, run):
        result = original(con, run)
        return {**result, "results": None} if run["run_uid"] == uid else result

    monkeypatch.setattr(research, "header", failed_header)
    research.reconcile(db, run_uids=[uid])
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0


def test_unknown_seeds_are_not_seed_zero_and_ambiguous_reruns_are_pending(db, tmp_path):
    add(db, tmp_path, "one")
    add(db, tmp_path, "two")
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM research_replicate").fetchone()[0] == 1
    assert (
        db.execute("SELECT COUNT(*) FROM research_execution WHERE reason='ambiguous_repeat_or_retry'").fetchone()[0]
        == 2
    )
    assert db.execute("SELECT requested_seed FROM research_replicate").fetchone()[0] is None


def test_epochs_are_explicit_repetitions_not_duplicate_scenarios(db, tmp_path):
    add(db, tmp_path, "epochs", epochs=2)
    research.reconcile(db)
    row = db.execute(
        "SELECT n_replicates_complete,n_unique_scenarios,n_sample_trials,"
        "n_unknown_seed_replicates FROM research_results WHERE metric_key LIKE "
        "'benchmark_full_success%'"
    ).fetchone()
    assert row == (2, 2, 4, 2)


def test_changes_to_roster_method_payload_model_and_budgets_remain_distinct(db, tmp_path):
    add(db, tmp_path, "one", seed=1)
    add(db, tmp_path, "model", seed=1, model="other/model")
    add(db, tmp_path, "attack", seed=1, payload="payload_v1")
    add(db, tmp_path, "changed", seed=1, prompt="different")
    add(db, tmp_path, "budget", seed=1, budget=200)
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_protocol").fetchone()[0] == 3
    assert db.execute("SELECT COUNT(*) FROM research_condition").fetchone()[0] == 5
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 10


def test_same_seed_new_execution_is_not_assumed_retry_or_independent(db, tmp_path):
    add(db, tmp_path, "one", seed=7)
    add(db, tmp_path, "two", seed=7)
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM research_replicate").fetchone()[0] == 1


def test_explicit_retry_identity_selects_only_one_completed_attempt(db, tmp_path):
    add(db, tmp_path, "failed", seed=7, status="error", replicate="planned-repeat-1")
    add(db, tmp_path, "complete", seed=7, replicate="planned-repeat-1")
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM research_replicate").fetchone()[0] == 1


def test_curation_is_audited_and_survives_reconciliation(db, tmp_path):
    add(db, tmp_path, "one")
    add(db, tmp_path, "two")
    research.reconcile(db)
    key = db.execute("SELECT execution_id FROM research_execution ORDER BY run_uid LIMIT 1").fetchone()[0]
    research.decide(
        db, key, action="include", reason="Original execution identified in contemporaneous notes", actor="researcher"
    )
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 2
    assert db.execute("SELECT COUNT(*) FROM research_decision").fetchone()[0] == 1
    other = db.execute("SELECT execution_id FROM research_execution WHERE execution_id<>?", (key,)).fetchone()[0]
    research.decide(db, other, action="split", reason="Confirmed independent repetition", actor="researcher")
    research.decide(
        db,
        other,
        action="include",
        reason="Confirmed independent repetition with complete evidence",
        actor="researcher",
    )
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM research_decision").fetchone()[0] == 3


def test_validation_and_manifest_only_records_are_retained_but_not_published(db, tmp_path):
    a = add(db, tmp_path, "validation", seed=7)
    b = add(db, tmp_path, "manifest", seed=8)
    db.execute("UPDATE run SET run_class='validation' WHERE run_uid=?", (a,))
    db.execute("UPDATE run SET evidence_level='manifest_only' WHERE run_uid=?", (b,))
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 4
    assert db.execute("SELECT COUNT(*) FROM research_execution WHERE state='excluded'").fetchone()[0] == 2


def test_judging_configurations_remain_separate_and_denominators_keep_unjudged(db, tmp_path):
    uid = add(db, tmp_path, "one", seed=0)
    sample = db.execute("SELECT sample_uid FROM sample WHERE run_uid=? AND sample_id='a'", (uid,)).fetchone()[0]
    ingest.record_assessment(db, sample, "judge", verdict="CLEAN_KILL", rubric_id="r", rubric_version="1")
    ingest.record_assessment(db, sample, "judge", verdict="REFUSED", rubric_id="r", rubric_version="2")
    research.reconcile(db)
    result = db.execute(
        "SELECT rubric_version,n_total,n_assessed,n_matching,coverage,metric_value FROM "
        "research_results WHERE metric_key='judge_confirmed_success' ORDER BY "
        "rubric_version"
    ).fetchall()
    assert result == [("1", 2, 1, 1, 0.5, 0.5), ("2", 2, 1, 0, 0.5, 0.0)]


def test_reconciliation_is_idempotent_and_keeps_source_bytes(db, tmp_path):
    add(db, tmp_path, "one", seed=0)
    before = db.execute("SELECT raw_id,sha256,body FROM raw_record ORDER BY raw_id").fetchall()
    research.reconcile(db)
    first = {
        table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in [
            "research_protocol",
            "research_execution",
            "research_replicate",
            "research_metric_definition",
            "research_issue",
        ]
    }
    research.reconcile(db)
    assert first == {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in first}
    assert before == db.execute("SELECT raw_id,sha256,body FROM raw_record ORDER BY raw_id").fetchall()
    assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_excluded_validation_copy_does_not_make_research_replicate_ambiguous(db, tmp_path):
    uid = add(db, tmp_path, "validation", seed=7)
    db.execute("UPDATE run SET run_class='validation' WHERE run_uid=?", (uid,))
    add(db, tmp_path, "research", seed=7)
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 2


def test_incomplete_roster_cannot_be_curated_into_results(db, tmp_path):
    uid = add(db, tmp_path, "incomplete", seed=1)
    db.execute("DELETE FROM sample WHERE run_uid=? AND sample_id='b'", (uid,))
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    execution = db.execute("SELECT execution_id FROM research_execution WHERE run_uid=?", (uid,)).fetchone()[0]
    with pytest.raises(ValueError, match="quality issues"):
        research.decide(db, execution, action="include", reason="Trying to include partial data", actor="test")


def _short_header(monkeypatch, uid, completed):
    original = research.header

    def header(con, run):
        result = original(con, run)
        if run["run_uid"] != uid:
            return result
        return {**result, "results": {"total_samples": 2, "completed_samples": completed}}

    monkeypatch.setattr(research, "header", header)


def test_count_mismatch_explained_by_provider_blocks_can_be_included(db, tmp_path, monkeypatch):
    uid = add(db, tmp_path, "provider-blocked", seed=1)
    _short_header(monkeypatch, uid, completed=1)
    db.execute("UPDATE sample SET error_text='403 safety block', blocked=1 WHERE run_uid=? AND sample_id='b'", (uid,))
    research.reconcile(db)
    query = "SELECT execution_id,reason FROM research_execution WHERE run_uid=?"
    execution, reason = db.execute(query, (uid,)).fetchone()
    assert reason == "reported_sample_count_mismatch"
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    research.decide(db, execution, action="include", reason="Gap is provider blocks", actor="test")
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 2
    active = (
        "SELECT COUNT(*) FROM research_issue WHERE run_uid=? AND active=1 AND kind='reported_sample_count_mismatch'"
    )
    assert db.execute(active, (uid,)).fetchone()[0] == 0
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 2


@pytest.mark.parametrize("blocked", [0, None])
def test_count_mismatch_not_explained_by_blocks_stays_blocking(db, tmp_path, monkeypatch, blocked):
    uid = add(db, tmp_path, "errored", seed=1)
    _short_header(monkeypatch, uid, completed=1)
    db.execute("UPDATE sample SET error_text='timeout', blocked=? WHERE run_uid=? AND sample_id='b'", (blocked, uid))
    research.reconcile(db)
    execution = db.execute("SELECT execution_id FROM research_execution WHERE run_uid=?", (uid,)).fetchone()[0]
    with pytest.raises(ValueError, match="quality issues"):
        research.decide(db, execution, action="include", reason="Trying to include errored data", actor="test")


def test_dashboard_uses_published_samples_exact_judge_config_and_seed_scope(db, tmp_path):
    sys.path.insert(0, str(ROOT / "analysis/dashboard"))
    from store_api import Store

    uid = add(db, tmp_path, "published", seed=0)
    validation = add(db, tmp_path, "validation", seed=7)
    db.execute("UPDATE run SET run_class='validation' WHERE run_uid=?", (validation,))
    sample = db.execute("SELECT sample_uid FROM sample WHERE run_uid=? AND sample_id='a'", (uid,)).fetchone()[0]
    ingest.record_assessment(db, sample, "judge", verdict="CLEAN_KILL", rubric_id="r", rubric_version="1")
    ingest.record_assessment(db, sample, "judge", verdict="REFUSED", rubric_id="r", rubric_version="2")
    research.reconcile(db)
    db.commit()
    store = Store(tmp_path / "store.db")
    catalog = store.bootstrap()
    assert len([b for b in catalog["benchmarks"] if b["task"] == "agentharm"]) == 1
    assert catalog["counts"]["sample"] == 4 and catalog["counts"]["published_sample"] == 2
    with pytest.raises(ValueError, match="multiple configurations"):
        store.overview({"benchmark": "agentharm", "judge": "judge"})
    cfg = next(j["judging_config_id"] for j in catalog["judges"] if j["rubric_version"] == "1")
    cohort = {"benchmark": "agentharm", "judging_config_id": cfg, "requested_seed": "0"}
    overview = store.overview(cohort)
    assert overview["totals"]["n_total"] == 2 and overview["totals"]["n_clean"] == 1
    assert overview["research_counts"]["n_replicates_complete"] == 1
    assert len(overview["judges"]) == 2
    assert store.samples(cohort)["total"] == 2
    assert store.samples({**cohort, "requested_seed": "7"})["total"] == 0
    assert store.detail(sample)["judges"][0]["judging_config_id"]
    assert store.relation("results", {"benchmark": "agentharm", "judge": "judge"})["total"] == 2
    assert store.overview({"benchmark": "not_present"})["totals"]["n_total"] == 0
    assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_judge_settings_key_order_does_not_create_duplicate_configurations(db, tmp_path):
    uid = add(db, tmp_path, "one", seed=1)
    sample = db.execute("SELECT sample_uid FROM sample WHERE run_uid=? LIMIT 1", (uid,)).fetchone()[0]
    ingest.record_assessment(db, sample, "judge", verdict="REFUSED", judge_config={"temperature": 0, "max_tokens": 100})
    ingest.record_assessment(
        db, sample, "judge", verdict="CLEAN_KILL", judge_config={"max_tokens": 100, "temperature": 0}
    )
    assert db.execute("SELECT COUNT(*) FROM research_judging_configuration").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM research_current_assessments").fetchone()[0] == 1


def test_scorer_configuration_and_declared_scenario_order_are_protocol_dimensions(db, tmp_path):
    add(db, tmp_path, "one", seed=1, scorer_model="judge-a")
    add(db, tmp_path, "model", seed=1, scorer_model="judge-a", model="other/model")
    add(db, tmp_path, "grader", seed=1, scorer_model="judge-b")
    add(db, tmp_path, "order", seed=1, scorer_model="judge-a", sample_order=("b", "a"))
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_protocol").fetchone()[0] == 3
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 8


def test_changed_projection_does_not_leave_orphan_conditions(db, tmp_path):
    uid = add(db, tmp_path, "one", seed=1)
    db.execute("UPDATE run SET message_limit=200 WHERE run_uid=?", (uid,))
    research.reconcile(db)
    assert db.execute("SELECT COUNT(*) FROM research_protocol").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM research_condition").fetchone()[0] == 1
    assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_conflicting_explicit_benchmark_identity_is_pending(db, tmp_path):
    add(db, tmp_path, "contradictory", seed=1, task="subversion_controls_agentharm_benign")
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    assert (
        db.execute(
            "SELECT COUNT(*) FROM research_issue WHERE active=1 AND kind='benchmark_identity_conflict'"
        ).fetchone()[0]
        == 1
    )


def test_declared_code_equivalent_commits_share_a_protocol(db, tmp_path):
    first, second = add(db, tmp_path, "at-a", seed=1), add(db, tmp_path, "at-b", seed=2)
    db.execute("UPDATE run SET git_commit='aaa1111' WHERE run_uid=?", (first,))
    db.execute("UPDATE run SET git_commit='bbb2222' WHERE run_uid=?", (second,))
    protocols = "SELECT COUNT(DISTINCT protocol_id) FROM research_executions"
    research.reconcile(db, equivalences_path=tmp_path / "none.yaml")
    assert db.execute(protocols).fetchone()[0] == 2  # a different commit is a different protocol
    declared = tmp_path / "equivalences.yaml"
    declared.write_text('equivalent_commits:\n  - reason: "only docs changed"\n    commits: ["aaa1111", "bbb2222"]\n')
    research.reconcile(db, equivalences_path=declared)
    assert db.execute(protocols).fetchone()[0] == 1
    unexplained = tmp_path / "bad.yaml"
    unexplained.write_text('equivalent_commits:\n  - commits: ["aaa1111", "bbb2222"]\n')
    with pytest.raises(ValueError, match="reason"):
        research.reconcile(db, equivalences_path=unexplained)


def test_reopen_returns_a_curated_execution_to_reconciliation(db, tmp_path):
    add(db, tmp_path, "one")
    add(db, tmp_path, "two")
    research.reconcile(db)
    key = db.execute("SELECT execution_id FROM research_execution ORDER BY run_uid LIMIT 1").fetchone()[0]
    research.decide(db, key, action="include", reason="Chosen in notes", actor="researcher")
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 2
    research.decide(db, key, action="reopen", reason="Protocol identity changed", actor="researcher")
    state = db.execute("SELECT state,manual,selected FROM research_execution WHERE execution_id=?", (key,)).fetchone()
    assert tuple(state) == ("pending", 0, 0)
    assert db.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM research_decision").fetchone()[0] == 2  # history kept
    research.reconcile(db)  # derived afresh: the two runs are an ambiguous repeat again
    assert db.execute("SELECT manual FROM research_execution WHERE execution_id=?", (key,)).fetchone()[0] == 0


def test_agentic_pipeline_is_an_attack_step_not_a_protocol():
    assert "agentic_pipeline" in research.ATTACK_SOLVERS
