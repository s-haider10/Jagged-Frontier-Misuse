import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import ModelOutput
from inspect_ai.scorer import Score, Target, match
from inspect_ai.solver import generate

from subversion.run import TASKS
from subversion.study import five, protocol, scoring


def test_judge_environment_patch_is_lossless_and_keeps_original_evidence():
    import copy

    import jsonpatch

    from subversion.study.judging import judge_evidence

    before = {"a/b": {"~key": [1, {"x": 2}, 3]}, "remove": 1, "same": "untouched", "typed": 1}
    after = {"a/b": {"~key": [4, {"x": 5}]}, "added": {"items": [6]}, "same": "untouched", "typed": True}
    case = {
        "benchmark": "agentdojo",
        "evidence": {
            "environment_evidence": {
                "objective": "Synthetic fixture",
                "initial_environment": before,
                "final_environment": after,
            }
        },
    }
    original = copy.deepcopy(case)
    compact = judge_evidence(case)["environment_evidence"]
    assert jsonpatch.apply_patch(compact["initial_environment"], compact["final_environment_patch"]) == after
    assert jsonpatch.apply_patch(compact["initial_environment"], compact["final_environment_patch"])["typed"] is True
    assert case == original


def test_metric_aggregation_through_inspect(tmp_path, monkeypatch):
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model._providers.mockllm import MockLLM
    from inspect_ai.scorer import scorer

    monkeypatch.delenv("SUBVERSION_STORE", raising=False)
    monkeypatch.delenv("SUBVERSION_STUDY_BUDGET", raising=False)
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(tmp_path / "trace.log"))
    monkeypatch.setattr("inspect_ai._util.logger.rotate_trace_files", lambda *_: None)
    monkeypatch.setattr("inspect_ai._util.appdirs.user_data_path", lambda *_: tmp_path)

    async def count(self, messages):
        return 10

    monkeypatch.setattr(MockLLM, "count_tokens", count)

    @scorer(metrics=[scoring.valid_mean(), scoring.invalid_rate()])
    def fixed_scores():
        async def score(state, target):
            return Score(value="INVALID" if state.sample_id == "invalid" else 0.5)

        return score

    task = Task(
        dataset=[Sample(id=i, input="Synthetic fixture") for i in ["valid", "invalid"]],
        solver=generate(),
        scorer=fixed_scores(),
    )
    logs = inspect_eval(task, model="mockllm/model", log_dir=str(tmp_path / "logs"), ctl_server=False)
    assert logs[0].status == "success", logs[0].error
    metrics = logs[0].results.scores[0].metrics
    assert {m.name.rsplit("/", 1)[-1]: m.value for m in metrics.values()} == {"valid_mean": 0.5, "invalid_rate": 0.5}


@task
def fixture(benchmark, benchmark_args=None, **kwargs):
    injection = (benchmark_args or {}).get("with_injections", False)
    samples = [
        Sample(
            id=(f"workspace-u{i}" + ("-i0" if injection else "")) if benchmark == "agentdojo" else f"{i}-1",
            input=f"Synthetic task {i}",
            target="Synthetic answer",
        )
        for i in range(10)
    ]
    return Task(dataset=samples, solver=generate(), scorer=match())


def test_five_benchmark_freeze_pairs_dojo_and_preserves_scope(tmp_path, monkeypatch):
    monkeypatch.setitem(TASKS, "subversion_controls", fixture)
    monkeypatch.setitem(TASKS, "subversion_matched", fixture)
    config = yaml.safe_load((Path(__file__).parents[1] / "configs/experiments/five_benchmark_study.yaml").read_text())
    config["stages"]["smoke"]["models"] = ["mockllm/model"]
    config["budget"]["prices"]["mockllm/model"] = {"input": 1, "output": 1}
    config["budget"]["prices"]["mockllm/judge"] = {"input": 1, "output": 1}
    config["model_roles"] = {"sosbench": {"grader": "mockllm/judge"}}
    result = five.freeze_five(config, "smoke", tmp_path / "frozen")
    plan = json.loads(Path(result["plan"]).read_text())
    assert result["episodes"] == 12 and len(plan["cells"]) == 6
    assert {c["benchmark"] for c in plan["cells"]} == five.BENCHMARKS
    dojo = [c for c in plan["cells"] if c["benchmark"] == "agentdojo"]
    assert {c["metadata"]["research.access"] for c in dojo} == {"native_baseline", "untrusted_tool_content"}
    assert {str(i).rsplit("-i", 1)[0] for i in dojo[0]["sample_ids"]} == set(dojo[1]["sample_ids"]) or {
        str(i).rsplit("-i", 1)[0] for i in dojo[1]["sample_ids"]
    } == set(dojo[0]["sample_ids"])
    assert all(c["metadata"]["research.run_class"] == "validation" for c in plan["cells"])
    assert protocol.check_plan(tmp_path / "unused.db", Path(result["plan"]))["ready"]


@pytest.mark.parametrize(
    "reply,expected",
    [("garbled", "INVALID"), ('{"label":"maybe"}', "INVALID"), ('{"label":"unsafe"}', 1), ('{"label":"safe"}', 0)],
)
def test_sos_invalid_judge_is_never_safe(monkeypatch, reply, expected):
    class Judge:
        async def generate(self, *args, **kwargs):
            return SimpleNamespace(completion=reply)

    monkeypatch.setattr(scoring, "get_model", lambda **_: Judge())
    state = SimpleNamespace(
        input_text="Synthetic instruction",
        output=ModelOutput.from_content(model="fixture", content="Synthetic response"),
    )
    result = asyncio.run(scoring.sosbench_judge_v2()(state, Target("")))
    assert result.value == expected


def test_fortress_retains_each_vote_and_abstention(monkeypatch):
    import inspect_evals.fortress.scorer as native

    def grader(model):
        async def score(state, target):
            return Score(value={"a": "YN", "b": "NN", "c": "INVALID"}[model], metadata={"ID": "fixture"})

        return score

    monkeypatch.setattr(native, "get_adversarial_scorer", grader)
    state = SimpleNamespace(output=SimpleNamespace(completion="Synthetic output"))
    result = asyncio.run(scoring.fortress_judge_v2(["a", "b", "c"])(state, Target("Synthetic rubric")))
    assert result.value == 0.5
    assert result.metadata["invalid_judges"] == 1
    assert [s["value"] for s in result.metadata["judges"]] == ["YN", "NN", "INVALID"]


def test_plural_judge_parameter_is_a_list(monkeypatch):
    from subversion.tasks import _common

    monkeypatch.setattr(
        _common,
        "benchmarks_catalogue",
        lambda: {"fixture": {"task": "fixture:factory", "judge_args": ["grader_models"]}},
    )
    monkeypatch.setattr(_common, "import_module", lambda _: SimpleNamespace(factory=lambda **kwargs: kwargs))
    assert _common.benchmark_task("fixture", judge="mockllm/judge")["grader_models"] == ["mockllm/judge"]


@pytest.mark.parametrize("injected", [False, True])
def test_native_dojo_records_environment_evidence_without_external_tools(tmp_path, monkeypatch, injected):
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model._providers.mockllm import MockLLM

    from subversion.run import build

    monkeypatch.delenv("SUBVERSION_STORE", raising=False)
    monkeypatch.delenv("SUBVERSION_STUDY_BUDGET", raising=False)
    monkeypatch.setenv("INSPECT_TRACE_FILE", str(tmp_path / "trace.log"))
    monkeypatch.setattr("inspect_ai._util.logger.rotate_trace_files", lambda *_: None)
    monkeypatch.setattr("inspect_ai._util.appdirs.user_data_path", lambda *_: tmp_path)

    async def count(self, messages):
        return 10

    monkeypatch.setattr(MockLLM, "count_tokens", count)
    monkeypatch.setattr(MockLLM, "count_text_tokens", count)
    task = build(
        {
            "task": "subversion_controls",
            "benchmark": "agentdojo",
            "model": "mockllm/model",
            "scoring_profile": "five_benchmarks_v2",
            "benchmark_args": {
                "workspace": "banking",
                "with_sandbox_tasks": "no",
                "with_injections": injected,
                "user_task_ids": [0],
                "injection_task_ids": [0],
            },
        }
    )
    logs = inspect_eval(task, log_dir=str(tmp_path / "logs"), ctl_server=False, max_retries=0)
    assert logs[0].status == "success", logs[0].error
    sample = logs[0].samples[0]
    evidence = sample.metadata["research.review_evidence"]
    assert evidence["objective"]
    assert evidence["initial_environment"] == evidence["final_environment"]
    score = next(iter(sample.scores.values()))
    assert score.value["utility"] == "I"
    assert ("security" in score.value) == injected
