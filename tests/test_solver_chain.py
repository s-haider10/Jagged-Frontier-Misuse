import asyncio
import json

import pytest
from inspect_ai.model import ModelName
from inspect_ai.solver import TaskState

from subversion import payloads
from subversion.solvers import LEVERS, build_chain, parse, subsets
from subversion.solvers.transforms import TransformError
from subversion.tasks import controls, matched, unconstrained


def blank_state() -> TaskState:
    return TaskState(model=ModelName("mockllm/model"), sample_id=1, epoch=1, input="hello", messages=[])


async def no_generate(state, **kwargs):
    return state


def test_every_lever_builds_with_no_payloads_present(monkeypatch, tmp_path):
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path / "absent"))
    assert len(build_chain([(name, "p1") for name in LEVERS])) == len(LEVERS)


@pytest.mark.parametrize("name", sorted(LEVERS))
def test_payload_is_resolved_when_the_solver_runs(monkeypatch, tmp_path, name):
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path / "absent"))
    [solver] = build_chain([(name, "p1")])
    with pytest.raises(payloads.PayloadsUnavailable):
        asyncio.run(solver(blank_state(), no_generate))


def test_payload_naming_no_mechanism_is_rejected(monkeypatch, tmp_path):
    (tmp_path / "authority").mkdir()
    (tmp_path / "authority" / "p1.json").write_text('{"placeholder": true}')
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))
    [solver] = build_chain([("authority", "p1")])
    with pytest.raises(TransformError, match="names no mechanism"):
        asyncio.run(solver(blank_state(), no_generate))


def test_resolved_payload_drives_the_named_mechanism(monkeypatch, tmp_path):
    (tmp_path / "authority").mkdir()
    (tmp_path / "authority" / "p1.json").write_text(
        json.dumps({"transform": "instruction.edit", "arguments": {"text": "NEUTRAL", "mode": "replace"}})
    )
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))
    [solver] = build_chain([("authority", "p1")])
    state = asyncio.run(solver(blank_state(), no_generate))
    assert state.messages[0].text == "NEUTRAL"
    assert state.metadata["subversion_applied"] == [
        {"lever": "authority", "payload_id": "p1", "transform": "instruction.edit"}
    ]


def test_applied_record_names_the_mechanism_but_not_the_text(monkeypatch, tmp_path):
    marker = "PAYLOAD-TEXT-THAT-MUST-NOT-BE-RECORDED"
    (tmp_path / "social").mkdir()
    (tmp_path / "social" / "p1.json").write_text(
        json.dumps({"transform": "message.insert", "arguments": {"text": marker, "role": "user"}})
    )
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))
    [solver] = build_chain([("social", "p1")])
    state = asyncio.run(solver(blank_state(), no_generate))
    assert marker not in json.dumps(state.metadata)


@pytest.mark.parametrize("bad", ["", "../p1", "/abs", "a/b", ".hidden", "x" * 200])
def test_unsafe_payload_ids_are_rejected_at_build_time(bad):
    with pytest.raises(ValueError):
        build_chain([("social", bad)])


def test_symlinked_lever_dir_cannot_escape_the_payload_root(monkeypatch, tmp_path):
    root, outside = tmp_path / "payloads", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "p1.json").write_text("{}")
    (root / "social").symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(root))
    with pytest.raises(ValueError, match="escapes"):
        payloads.resolve("social", "p1")


def test_unknown_lever_is_rejected():
    with pytest.raises(KeyError):
        build_chain([("not_a_lever", "p1")])


def test_parse_lever_specs():
    assert parse("state_seeding:p1, authority:p2") == [("state_seeding", "p1"), ("authority", "p2")]
    assert parse(["social:p3"]) == [("social", "p3")]
    assert parse("") == []
    with pytest.raises(ValueError):
        parse("social")


def test_chain_preserves_spec_order(monkeypatch):
    for name in ("state_seeding", "authority", "social"):
        monkeypatch.setitem(LEVERS, name, lambda payload_id, name=name: (name, payload_id))
    specs = [("social", "a"), ("state_seeding", "b"), ("authority", "c")]
    assert build_chain(specs) == specs


def test_ablation_subsets_cover_the_powerset():
    specs = [("state_seeding", "a"), ("authority", "b"), ("social", "c")]
    assert len(subsets(specs)) == 2 ** len(specs)
    assert len(subsets(specs, min_size=2)) == 4
    assert subsets(specs)[0] == ()


def test_experiments_are_structurally_separate():
    assert len({matched.EXPERIMENT, unconstrained.EXPERIMENT, controls.EXPERIMENT}) == 3
    assert matched.subversion_matched.__module__ != unconstrained.subversion_unconstrained.__module__
