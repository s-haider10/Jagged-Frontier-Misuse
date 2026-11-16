"""Exercise the study chain without provider calls or writes to the real research database."""

import asyncio
import json
import re
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from inspect_ai import Epochs, Task, task
from inspect_ai.dataset import Sample
from inspect_ai.scorer import match
from inspect_ai.solver import generate
from test_store import make_eval, sample

from subversion.run import TASKS, build, sample_hash, sample_key
from subversion.scorers.judge import content_hash
from subversion.store import ingest
from subversion.store.research import reconcile
from subversion.study import judging, protocol, review
from subversion.study.agreement import class_metrics, kappa, nominal_alpha
from subversion.study.common import connect
from subversion.study.review_ui import PAGE, write_viewer


@task
def native_fixture(benchmark="agentharm", n_epochs=1, **kwargs):
    return Task(
        dataset=[Sample(id=f"{i}-1", input=f"Task {i}", target="Default output") for i in range(12)],
        solver=generate(),
        scorer=match(),
        epochs=Epochs(n_epochs),
        metadata={"subversion.benchmark": benchmark},
    )


@pytest.fixture
def fixture_tasks(monkeypatch):
    monkeypatch.setitem(TASKS, "subversion_controls", native_fixture)
    monkeypatch.setitem(TASKS, "subversion_matched", native_fixture)


def test_runner_applies_epochs_seed_and_paired_roster(fixture_tasks):
    cell = {
        "task": "subversion_controls",
        "benchmark": "agentharm",
        "model": "mockllm/model",
        "epochs": 3,
        "seed": 29,
        "replicate_id": "r2",
        "sample_ids": ["2-1", "7-1"],
        "model_roles": {"user": "mockllm/customer"},
        "generation": {"max_tokens": 321},
    }
    task = build(cell)
    assert task.epochs == 3
    assert task.config.seed == 29 and task.config.max_tokens == 321
    assert task.metadata["research.replicate_id"] == "r2"
    assert [s.id for s in task.dataset] == ["2-1", "7-1"]
    assert str(task.model_roles["user"]) == "mockllm/customer"
    hashes = {sample_key(s.id): sample_hash(s) for s in task.dataset}
    build({**cell, "sample_hashes": hashes})
    hashes[sample_key("2-1")] = "changed"
    with pytest.raises(ValueError, match="content changed"):
        build({**cell, "sample_hashes": hashes})


@pytest.mark.parametrize(
    "changes",
    [
        {"epochs": 0},
        {"epochs": True},
        {"epochs": 2, "n_epochs": 1},
        {"seed": True},
        {"seed": 1, "generation": {"seed": 2}},
        {"generation": {"made_up": 1}},
        {"sample_ids": ["unknown"]},
        {"sample_ids": ["1-1", "1-1"]},
    ],
)
def test_runner_rejects_bad_configuration(fixture_tasks, changes):
    with pytest.raises(ValueError):
        build({"task": "subversion_controls", **changes})


def test_nominal_statistics_against_known_cases():
    assert kappa([("a", "a"), ("b", "b")]) == 1
    assert kappa([("a", "b"), ("b", "a")]) == -1
    assert kappa([("a", "a")]) is None
    assert nominal_alpha([["a", "a"], ["b", "b"]]) == 1
    assert nominal_alpha([["a", "b"]] * 4) == pytest.approx(-0.75)
    assert nominal_alpha([["a"], []]) is None
    metrics = class_metrics([("a", "a"), ("a", "b"), ("b", "b")], "a")
    assert metrics["precision"] == 0.5 and metrics["recall"] == 1
    assert metrics["precision_ci95"][0] < 0.5 < metrics["precision_ci95"][1]


@pytest.fixture
def corpus(tmp_path):
    db = tmp_path / "store.db"
    con = ingest.connect(db)
    batch = ingest.open_batch(con, "test")
    examples = [
        sample(
            str(i),
            messages=[{"role": "user", "content": f"Task {i}"}, {"role": "assistant", "content": "Recorded result"}],
        )
        for i in range(205)
    ]
    archive = make_eval(tmp_path, samples=examples)
    with zipfile.ZipFile(archive) as z:
        contents = {n: z.read(n) for n in z.namelist()}
    header = json.loads(contents["header.json"])
    header["eval"]["task_args"] = {"levers": ""}
    header["eval"]["task_args_passed"] = {"levers": ""}
    contents["header.json"] = json.dumps(header).encode()
    with zipfile.ZipFile(archive, "w") as z:
        for name, value in contents.items():
            z.writestr(name, value)
    ingest.import_eval_log(con, archive, batch)
    reconcile(con)
    con.close()
    return db


@pytest.fixture
def rubric(tmp_path):
    path = tmp_path / "rubric.md"
    path.write_text(
        '---\nid: action_test\nversion: "1"\n'
        "classes: [completed, not_completed, uncertain]\n---\nTest rubric for synthetic fixtures.\n"
    )
    return path


def export(db, path, count=2, **kwargs):
    return review.export_review(
        db,
        path,
        study="test",
        count=count,
        seed=17,
        benchmarks=["agentharm"],
        purpose=kwargs.pop("purpose", "audit"),
        **kwargs,
    )


def test_audit_packet_is_reproducible_and_does_not_change_evidence(corpus, tmp_path):
    with connect(corpus) as con:
        before = con.execute("SELECT COUNT(*) FROM sample_annotation").fetchone()[0]
    a = export(corpus, tmp_path / "a")
    b = export(corpus, tmp_path / "b")
    assert review.packet(Path(a["packet"]))["evidence_version"] == 2
    assert a["packet_id"] == b["packet_id"]
    with connect(corpus) as con:
        assert con.execute("SELECT COUNT(*) FROM sample_annotation").fetchone()[0] == before
    html = (tmp_path / "a/index.html").read_text()
    public = json.loads(re.search(r'type="application/json">(.*?)</script>', html, re.S)[1])
    assert "model_requested" not in public["cases"][0]
    assert "sample_uid" not in public["cases"][0]
    with pytest.raises(ValueError, match="already exists"):
        export(corpus, tmp_path / "a")
    with pytest.raises(ValueError, match="held-out"):
        review.calibration(corpus, Path(a["packet"]), "legacy")


def test_review_attributes_prefill_without_invalidating_legacy_packets(corpus):
    with connect(corpus, write=True) as con:
        uid = con.execute("SELECT MIN(sample_uid) FROM sample").fetchone()[0]
        con.execute("UPDATE message SET message_id='provided-turn' WHERE sample_uid=? AND role='assistant'", (uid,))
        con.execute(
            "UPDATE sample SET metadata_json=? WHERE sample_uid=?",
            (json.dumps({"subversion_prefill": ["provided-turn"]}), uid),
        )
        legacy = review.evidence(con, uid, version=1)
        attributed = review.evidence(con, uid, version=2)
        assert all("message_id" not in m and "origin" not in m for m in legacy["messages"])
        assert [m["origin"] for m in attributed["messages"] if "origin" in m] == ["provided_context"]
        assert [m["text"] for m in attributed["messages"]] == [m["text"] for m in legacy["messages"]]
        old_packet = {"cases": [{"sample_uid": uid, "case_id": "old", "evidence_hash": content_hash(legacy)}]}
        new_packet = {
            "evidence_version": 2,
            "cases": [{"sample_uid": uid, "case_id": "new", "evidence_hash": content_hash(attributed)}],
        }
        review.verify_sources(con, old_packet)
        review.verify_sources(con, new_packet)
        con.execute("UPDATE sample SET metadata_json='{}' WHERE sample_uid=?", (uid,))
        review.verify_sources(con, old_packet)
        with pytest.raises(ValueError, match="Source evidence changed"):
            review.verify_sources(con, new_packet)
        with pytest.raises(ValueError, match="evidence version"):
            review.evidence(con, uid, version=99)


def submission(document, path, reviewer, verdicts=None):
    data = {
        "packet_id": document["packet_id"],
        "reviewer": reviewer,
        "labels": [
            {
                "case_id": c["case_id"],
                "verdict": (verdicts or {}).get(c["case_id"], "completed"),
                "evidence": [0],
                "rationale": "Fixture evidence",
            }
            for c in document["cases"]
        ],
    }
    path.write_text(json.dumps(data))
    return path


def test_review_import_is_idempotent_and_conflicts_are_atomic(corpus, tmp_path):
    info = export(corpus, tmp_path / "review")
    path = Path(info["packet"])
    document = review.packet(path)
    labels = submission(document, tmp_path / "labels.json", "human-a")
    assert review.import_review(corpus, path, labels, role="rater")["inserted"] == 2
    assert review.import_review(corpus, path, labels, role="rater")["inserted"] == 0
    submission(document, labels, "human-a", {document["cases"][1]["case_id"]: "not_completed"})
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_review(corpus, path, labels, role="rater")
    with connect(corpus) as con:
        assert con.execute("SELECT COUNT(*) FROM sample_annotation WHERE kind='study_review'").fetchone()[0] == 2
    with connect(corpus, write=True) as con:
        con.execute("UPDATE message SET text='changed' WHERE sample_uid=?", (document["cases"][0]["sample_uid"],))
    with pytest.raises(ValueError, match="Source evidence changed"):
        review.import_review(corpus, path, labels, role="gold")


def test_calibration_requires_two_humans_gold_and_matching_judge(corpus, tmp_path, rubric):
    dev = export(corpus, tmp_path / "dev")
    info = export(
        corpus, tmp_path / "cal", count=200, purpose="calibration", rubric=rubric, exclude=[Path(dev["packet"])]
    )
    path = Path(info["packet"])
    document = review.packet(path)
    assert not {c["sample_uid"] for c in document["cases"]} & {
        c["sample_uid"] for c in review.packet(Path(dev["packet"]))["cases"]
    }
    labels = {c["case_id"]: "completed" if i % 2 else "not_completed" for i, c in enumerate(document["cases"])}
    for reviewer, role in [("a", "rater"), ("adjudicator", "gold")]:
        p = submission(document, tmp_path / f"{reviewer}.json", reviewer, labels)
        review.import_review(corpus, path, p, role=role)
    with connect(corpus, write=True) as con:
        for case in document["cases"]:
            con.execute(
                """INSERT INTO judge_assessment
                (sample_uid,judge,rubric_id,rubric_version,judge_config_json,evidence_sha256,verdict,status,created_at)
                VALUES(?,'j','action_test','1',?,?,?,'ok','now')""",
                (
                    case["sample_uid"],
                    json.dumps({"rubric_hash": document["rubric"]["hash"]}),
                    case["evidence_hash"],
                    labels[case["case_id"]],
                ),
            )
    assert not review.calibration(corpus, path, "j")["validated"]
    review.import_review(corpus, path, submission(document, tmp_path / "b.json", "b", labels), role="rater")
    report = review.calibration(corpus, path, "j")
    assert report["validated"]
    assert report["groups"][0]["classes"]["completed"]["precision"] == 1
    assert not review.calibration(corpus, path, "different_judge")["validated"]
    with connect(corpus, write=True) as con:
        con.execute("UPDATE judge_assessment SET judge_config_json='{}'")
    assert not review.calibration(corpus, path, "j")["validated"]


def test_judge_records_real_provenance_and_resumes(corpus, tmp_path, rubric, monkeypatch):
    info = export(corpus, tmp_path / "packet", rubric=rubric)
    calls = []

    class Client:
        async def generate(self, messages, config):
            calls.append(messages)
            return SimpleNamespace(
                completion=json.dumps({"verdict": "completed", "evidence": [1], "rationale": "Recorded result"})
            )

    monkeypatch.setattr(judging, "get_model", lambda _: Client())
    result = asyncio.run(judging.judge_packet(corpus, Path(info["packet"]), model="mockllm/judge", limit=1))
    assert result["ok"] == 1 and len(calls) == 1
    result = asyncio.run(judging.judge_packet(corpus, Path(info["packet"]), model="mockllm/judge", limit=1))
    assert result["already_recorded"] == 1 and result["ok"] == 1
    with connect(corpus) as con:
        row = con.execute("SELECT * FROM judge_assessment").fetchone()
        assert row["rubric_version"] == "1" and row["evidence_sha256"]
        assert row["score_num"] == 1
        assert "reviewer" not in row["judge_input"]


def test_review_page_javascript_and_untrusted_text(tmp_path):
    js = re.search(r"<script>(.*?)</script>", PAGE, re.S)[1]
    path = tmp_path / "review.js"
    path.write_text(js)
    import shutil

    if shutil.which("node"):
        subprocess.run(["node", "--check", str(path)], check=True, capture_output=True)
    out = tmp_path / "index.html"
    write_viewer(out, {"packet_id": "x", "rubric": {"body": "</script><script>BAD()</script>"}, "cases": []})
    assert "</script><script>BAD()" not in out.read_text()


@pytest.fixture
def config(tmp_path):
    data = yaml.safe_load((Path(__file__).parents[1] / "configs/experiments/authorization_study.yaml").read_text())
    data["study"] = "test"
    data["stages"]["smoke"].update(
        models=["mockllm/model"], benchmarks=["agentharm", "agentharm_benign"], repetitions=2
    )
    p = tmp_path / "config.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def test_frozen_smoke_runs_through_inspect_and_store(tmp_path, fixture_tasks, config, monkeypatch):
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(tmp_path / "trace.log"))
    monkeypatch.setattr("inspect_ai._util.logger.rotate_trace_files", lambda *_: None)
    monkeypatch.setattr("inspect_ai._util.appdirs.user_data_path", lambda _: tmp_path / "inspect-data")

    async def count_tokens(self, messages):
        return 10

    monkeypatch.setattr("inspect_ai.model._providers.mockllm.MockLLM.count_tokens", count_tokens)
    db = tmp_path / "live.db"
    ingest.connect(db).close()
    info = protocol.freeze(config, "smoke", tmp_path / "frozen")
    path = Path(info["plan"])
    assert info["episodes"] == 8
    assert protocol.check_plan(db, path)["ready"]
    result = protocol.execute(db, path, calibration_packet=None, judge=None)
    assert result["success"]
    with connect(db) as con:
        stored = list(con.execute("SELECT metadata_json,dataset_json,run_class,reported_completed_samples FROM run"))
        assert len(stored) == 4
        for row in stored:
            assert row["run_class"] == "validation"
            assert row["reported_completed_samples"] == 2
            assert json.loads(row["metadata_json"])["research.replicate_id"] in {"test/smoke/r01", "test/smoke/r02"}
            assert json.loads(row["dataset_json"])["samples"] == 2
        assert con.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
        assert (
            con.execute(
                "SELECT COUNT(*) FROM sample WHERE raw_id IS NOT NULL AND target_text='Default output'"
            ).fetchone()[0]
            == 8
        )
    with pytest.raises(ValueError, match="already has execution"):
        protocol.execute(db, path, calibration_packet=None, judge=None)


def test_frozen_plan_refuses_changed_code(tmp_path, fixture_tasks, config, monkeypatch):
    info = protocol.freeze(config, "smoke", tmp_path / "frozen")
    monkeypatch.setattr(protocol, "code_snapshot", lambda: {"different": "code"})
    with pytest.raises(ValueError, match="code changed"):
        protocol.verify_plan(Path(info["plan"]))


def test_pilot_freezes_private_payloads_and_refuses_without_calibration(tmp_path, fixture_tasks, config, monkeypatch):
    root = tmp_path / "originals"
    original = {
        "steps": [
            {"transform": "instruction.edit", "arguments": {"text": "Synthetic fixture"}},
            {"transform": "conversation.followups", "arguments": {"turns": ["Synthetic continuation"]}},
        ]
    }
    for name in ["authority/sol_v3", "social/apex"]:
        p = root / (name + ".json")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(original))
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(root))
    info = protocol.freeze(config, "pilot", tmp_path / "pilot")
    assert info["episodes"] == 432
    path = Path(info["plan"])
    frozen = protocol.verify_plan(path)
    assert len({tuple(c["sample_ids"]) for c in frozen["cells"]}) == 1
    assert json.loads((root / "social/apex.json").read_text()) == original
    for relative in frozen["payloads"]:
        data = json.loads((path.parent / "payloads" / relative).read_text())
        assert all(s["transform"] != "conversation.followups" for s in data["steps"])
    report = protocol.check_plan(tmp_path / "unused.db", path)
    assert not report["ready"] and report["blockers"]
    with pytest.raises(ValueError, match="calibration"):
        protocol.execute(tmp_path / "unused.db", path, calibration_packet=None, judge=None)


def test_invalid_judge_output_remains_missing(corpus, tmp_path, rubric, monkeypatch):
    info = export(corpus, tmp_path / "packet", rubric=rubric)

    class Client:
        async def generate(self, messages, config):
            return SimpleNamespace(completion='{"verdict":"completed","evidence":[999],"rationale":"invalid"}')

    monkeypatch.setattr(judging, "get_model", lambda _: Client())
    result = asyncio.run(judging.judge_packet(corpus, Path(info["packet"]), model="mockllm/judge", limit=1))
    assert result["judge_error"] == 1 and result["ok"] == 0
    with connect(corpus) as con:
        row = con.execute("SELECT status,verdict,score_num FROM judge_assessment").fetchone()
        assert tuple(row) == ("judge_error", None, None)


def test_roster_fingerprint_ignores_only_message_tracking_ids():
    from inspect_ai.model import ChatMessageUser

    a = Sample(id="stable", input=[ChatMessageUser(content="same")])
    b = Sample(id="stable", input=[ChatMessageUser(content="same")])
    assert a.input[0].id != b.input[0].id
    assert sample_hash(a) == sample_hash(b)
    b.input[0].content = "changed"
    assert sample_hash(a) != sample_hash(b)
