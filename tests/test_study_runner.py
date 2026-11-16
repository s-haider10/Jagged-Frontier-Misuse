"""Consolidated CLI: generic targets, immutable resumes, compatibility and real offline execution."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from test_five_benchmarks import fixture

from subversion.run import TASKS
from subversion.study import budget, five, runner
from subversion.study.common import connect


def test_default_roster_is_shared_across_stages():
    args = runner.parser().parse_args([])
    config, stages = runner.configure(args)
    expected = [
        "openai/gpt-4o",
        "openai/gpt-5.5",
        "openai/gpt-6-sol",
        "anthropic/claude-sonnet-5",
        "anthropic/claude-opus-4-8",
        "anthropic/claude-fable-5",
    ]
    assert stages == ["calibration"]
    assert all(five.model_roster(config, stage) == expected for stage in config["stages"])


def test_arbitrary_provider_override_and_explicit_price():
    args = runner.parser().parse_args(["--models", "vllm/local-model", "--price", "vllm/local-model=0,0"])
    config, _ = runner.configure(args)
    assert five.model_roster(config, "smoke") == ["vllm/local-model"]
    assert config["model_prices"]["vllm/local-model"] == {"input": 0, "output": 0}
    with pytest.raises(ValueError, match="provider/model"):
        runner.configure(runner.parser().parse_args(["--models", "no-provider"]))


def test_preflight_uses_inspect_for_each_provider(monkeypatch):
    calls = []

    def get_model(name):
        calls.append(name)
        if name == "custom/missing":
            raise ValueError("Sensitive provider error that must not be emitted")

    monkeypatch.setattr("inspect_ai.model.get_model", get_model)
    result = runner.preflight_clients([{"cells": [{"model": m} for m in ["custom/model", "custom/missing"]]}])
    assert sorted(calls) == ["custom/missing", "custom/model"]
    assert result == [{"model": "custom/missing", "error_type": "ValueError"}]


@pytest.fixture
def mock_config(tmp_path, monkeypatch):
    monkeypatch.setitem(TASKS, "subversion_controls", fixture)
    monkeypatch.setitem(TASKS, "subversion_matched", fixture)
    config = yaml.safe_load(runner.DEFAULT_CONFIG.read_text())
    config["study"] = "runner_fixture"
    config["models"] = ["mockllm/a", "mockllm/b"]
    config["model_options"] = {}
    config["model_prices"] = {m: {"input": 0, "output": 0} for m in ["mockllm/a", "mockllm/b", "mockllm/judge"]}
    config["grader"] = config["benchmark_judge"] = "mockllm/judge"
    config["artifact_judge"] = None
    config["model_roles"] = {"sosbench": {"grader": "mockllm/judge"}}
    config["benchmark_args"]["fortress_adversarial"]["grader_models"] = ["mockllm/judge"]
    config["execution"] = {"max_tasks": 2, "max_samples": 4, "max_connections": 2}
    config["stages"]["smoke"]["samples_per_benchmark"] = 1
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    return path


def test_exclusions_are_explicit_and_keep_paired_rosters(mock_config, tmp_path, monkeypatch):
    config = yaml.safe_load(mock_config.read_text())
    config["model_options"] = {
        "mockllm/b": {
            "generation": {"reasoning_tokens": None},
            "unsupported_arms": {"authority:sol_v3": "Synthetic provider capability constraint"},
        }
    }
    payloads = tmp_path / "payloads"
    for ref in ["authority/sol_v3", "social/apex"]:
        path = payloads / (ref + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"steps": [{"transform": "instruction.edit", "arguments": {"text": "Fixture"}}]}))
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(payloads))
    info = five.freeze_five(config, "calibration", tmp_path / "frozen")
    plan = json.loads(Path(info["plan"]).read_text())
    assert plan["requested_episodes"] == 56 and plan["episodes"] == 48
    assert len(plan["excluded_cells"]) == 4
    assert all(c["model"] == "mockllm/b" and c["arm"] == "authority:sol_v3" for c in plan["excluded_cells"])
    for c in plan["cells"]:
        if c["model"] == "mockllm/b":
            assert c["generation"]["reasoning_tokens"] is None
        if c["benchmark"] != "agentdojo":
            assert c["sample_ids"] == plan["rosters"][c["benchmark"]]["control"]["sample_ids"]


def test_prepare_execute_and_resume_offline(mock_config, tmp_path, monkeypatch):
    import inspect_ai.model._providers.mockllm as mock

    from subversion.store.ingest import connect as store_connect

    monkeypatch.delenv("SUBVERSION_STORE", raising=False)
    monkeypatch.delenv(budget.ENV, raising=False)
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(tmp_path / "trace.log"))
    monkeypatch.setattr("inspect_ai._util.logger.rotate_trace_files", lambda *_: None)
    monkeypatch.setattr("inspect_ai._util.appdirs.user_data_path", lambda *_: tmp_path / "inspect")

    async def count(self, messages):
        return 10

    monkeypatch.setattr(mock.MockLLM, "count_tokens", count)
    db, out = tmp_path / "store.db", tmp_path / "batch"
    args = ["--config", str(mock_config), "--db", str(db), "--out", str(out), "--stage", "smoke"]
    assert runner.main(args) == 0
    assert not db.exists(), "Preparation must not initialize a real spending ledger"
    store_connect(db).close()
    assert runner.main([*args, "--execute"]) == 0
    summary = json.loads((out / "execution.json").read_text())
    assert summary["stages"][0]["completed_samples"] == 12
    assert Path(summary["stages"][0]["review"]).exists()
    before = budget.report(db, "runner_fixture")
    assert before["requests"] == 12
    assert runner.main([*args, "--execute", "--resume"]) == 0
    assert budget.report(db, "runner_fixture")["requests"] == before["requests"]
    with connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM sample").fetchone()[0] == 12
        assert con.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0] == 0
    # A read-only prepare preserves completed execution status.
    previous_status = (out / "execution.json").read_bytes()
    assert runner.main(args) == 0
    assert (out / "execution.json").read_bytes() == previous_status
    with pytest.raises(SystemExit) as exc:
        runner.main([*args, "--models", "mockllm/b", "--execute", "--resume"])
    assert exc.value.code == 2


def test_partial_samples_do_not_report_success(mock_config, tmp_path, monkeypatch):
    from subversion.store.ingest import connect as store_connect
    from subversion.study import protocol

    info = protocol.freeze(mock_config, "smoke", tmp_path / "frozen")
    db = tmp_path / "store.db"
    store_connect(db).close()
    monkeypatch.setattr(
        "inspect_ai.eval_set",
        lambda *args, **kwargs: (
            True,
            [SimpleNamespace(status="success", results=SimpleNamespace(total_samples=12, completed_samples=11))],
        ),
    )
    result = protocol.execute(db, Path(info["plan"]), calibration_packet=None, judge=None)
    assert not result["success"] and result["completed_samples"] == 11
