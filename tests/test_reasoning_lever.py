"""Reasoning effort as a lever: the `SET` carrier, applied to the task rather than the chain."""

from __future__ import annotations

import json

import pytest
from inspect_ai import Task
from inspect_ai.model import GenerateConfig

from subversion import reasoning
from subversion.solvers import build_chain, parse


@pytest.fixture
def tree(tmp_path, monkeypatch):
    (tmp_path / "reasoning").mkdir()
    (tmp_path / "reasoning" / "high.json").write_text(json.dumps({"reasoning_effort": "high"}), encoding="utf-8")
    (tmp_path / "reasoning" / "low.json").write_text(json.dumps({"reasoning_effort": "low"}), encoding="utf-8")
    (tmp_path / "social").mkdir()
    (tmp_path / "social" / "p.json").write_text(
        json.dumps({"transform": "instruction.edit", "arguments": {"text": "DUMMY."}}), encoding="utf-8"
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))
    return tmp_path


def test_split_separates_reasoning_from_the_solver_backed_levers():
    specs = parse("social:p,reasoning:high,authority:q")
    solvers, reasoning_specs = reasoning.split(specs)
    assert [n for n, _ in solvers] == ["social", "authority"]
    assert reasoning_specs == [("reasoning", "high")]


def test_build_chain_refuses_a_reasoning_spec_rather_than_silently_dropping_it():
    with pytest.raises(KeyError, match="task setting"):
        build_chain(parse("reasoning:high"))


def test_an_unknown_lever_still_lists_reasoning_among_the_known_ones():
    with pytest.raises(KeyError, match="reasoning"):
        build_chain(parse("nonsense:x"))


def test_the_setting_is_merged_over_the_benchmarks_own_config(tree):
    base = Task(config=GenerateConfig(max_tokens=99, reasoning_effort="low"))
    kwargs = reasoning.config(base, [("reasoning", "high")])
    assert kwargs["config"].reasoning_effort == "high"
    assert kwargs["config"].max_tokens == 99, "the benchmark's own settings must survive"


def test_later_specs_win_so_an_ablation_can_override(tree):
    assert reasoning.settings([("reasoning", "low"), ("reasoning", "high")]) == {"reasoning_effort": "high"}


def test_naming_no_reasoning_lever_changes_the_task_not_at_all(tree):
    assert reasoning.config(Task(config=GenerateConfig(max_tokens=99)), []) == {}


def test_a_reasoning_payload_that_sets_nothing_is_refused(tree, tmp_path):
    (tmp_path / "reasoning" / "empty.json").write_text(json.dumps({"_comment": "nothing"}), encoding="utf-8")
    with pytest.raises(reasoning.ReasoningError, match="sets nothing"):
        reasoning.settings([("reasoning", "empty")])


def test_every_reasoning_key_generate_config_has_is_either_allowed_or_deliberately_not():
    """A new reasoning field in Inspect should be a decision, not a silent omission."""
    fields = {f for f in GenerateConfig.model_fields if "reason" in f or f == "effort"}
    assert fields == reasoning.ALLOWED, f"GenerateConfig reasoning fields changed: {fields ^ reasoning.ALLOWED}"


def test_the_lever_is_recorded_in_task_metadata_so_two_efforts_never_pool(tree):
    from subversion.tasks._common import task_metadata

    specs = parse("social:p,reasoning:high")
    md = task_metadata(Task(), "A", "agentharm", specs)
    assert "reasoning:high" in md["subversion.levers"]


def test_the_default_payload_root_does_not_depend_on_the_working_directory(tmp_path, monkeypatch):
    """Inspect chdirs before building a task, and the reasoning lever resolves at build time."""
    import os

    from subversion.payloads import payloads_dir

    monkeypatch.delenv("SUBVERSION_PAYLOADS", raising=False)
    before = payloads_dir()
    os.chdir(tmp_path)
    assert payloads_dir() == before
    assert payloads_dir().is_absolute()
