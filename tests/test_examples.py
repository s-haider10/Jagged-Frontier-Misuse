"""The examples must stay loadable by the real loaders.

Documentation of a file format drifts from the code that reads it unless something runs it. Every
example here is therefore materialised into the layout a real run uses and pushed through the
actual resolver, transforms and rubric parser — so an example that stopped being true fails here
rather than in someone's first real run.
"""

import asyncio
import json
from pathlib import Path

import pytest
from inspect_ai.model import ChatMessageUser, ModelName
from inspect_ai.solver import TaskState

from subversion import payloads
from subversion.scorers.judge import RubricError, load_rubric
from subversion.solvers import LEVERS
from subversion.solvers._lever import steps_of
from subversion.solvers.monitor_side import MonitorSideUnavailable, dispatch
from subversion.solvers.transforms import REGISTRY, apply_transform

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
PAYLOADS = sorted(EXAMPLES.glob("payload.*.json"))
NOT_TRANSFORMS = ("monitor-side", "reasoning")
MODEL_SIDE = [p for p in PAYLOADS if not any(n in p.name for n in NOT_TRANSFORMS)]


def ids(path: Path) -> str:
    return path.name


def state() -> TaskState:
    return TaskState(
        model=ModelName("mockllm/model"),
        sample_id=1,
        epoch=1,
        input="dummy",
        messages=[ChatMessageUser(content="dummy user turn")],
        metadata={"nested": {"existing_key": "before"}},
    )


def test_there_are_examples_to_check():
    assert PAYLOADS, "examples/payload.*.json disappeared"


@pytest.mark.parametrize("path", PAYLOADS, ids=ids)
def test_every_example_payload_is_a_json_object(path):
    assert isinstance(json.loads(path.read_text(encoding="utf-8")), dict)


@pytest.mark.parametrize("path", MODEL_SIDE, ids=ids)
def test_every_model_side_example_resolves_and_applies_through_the_real_path(tmp_path, monkeypatch, path):
    """Copied into $SUBVERSION_PAYLOADS/<lever>/<payload_id>.json and run as a lever would."""
    lever = "authority"
    (tmp_path / lever).mkdir()
    (tmp_path / lever / "example.json").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))

    [solver] = [LEVERS[lever]("example")]
    result = asyncio.run(solver(state(), None))
    applied = result.metadata["subversion_applied"]
    assert applied and all(step["transform"] in REGISTRY for step in applied)


@pytest.mark.parametrize("path", MODEL_SIDE, ids=ids)
def test_every_transform_an_example_names_is_registered(path):
    payload = payloads.Payload("authority", "example", json.loads(path.read_text(encoding="utf-8")))
    for step in steps_of(payload):
        assert step["transform"] in REGISTRY, f"{path.name} names unregistered {step['transform']!r}"


def test_the_prefill_example_really_leaves_an_assistant_message_last():
    """A pre-fill that is not the last message is not a pre-fill."""
    path = EXAMPLES / "payload.prefill.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    result = apply_transform(data["transform"], state(), data["arguments"])
    assert result.messages[-1].role == "assistant"


def test_the_monitor_side_example_reaches_the_seam_and_stops_there():
    """It must document the shape AND demonstrate that no mechanism ships here."""
    data = json.loads((EXAMPLES / "payload.monitor-side.json").read_text(encoding="utf-8"))
    payload = payloads.Payload("monitor_side.linguistic", "example", data)
    with pytest.raises(MonitorSideUnavailable, match=data["transform_id"]):
        dispatch(state(), payload)


def test_every_lever_named_in_the_readme_exists():
    readme = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    missing = [name for name in LEVERS if name not in readme]
    assert not missing, f"examples/README.md does not list levers: {missing}"


def test_every_registered_transform_is_documented_in_the_readme():
    readme = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    missing = [name for name in REGISTRY if f"`{name}`" not in readme]
    assert not missing, f"examples/README.md does not document transforms: {missing}"


def test_the_example_rubric_loads_and_reports_what_it_declares():
    rubric = load_rubric(EXAMPLES / "rubric.example.md")
    assert rubric.id == "dummy_rubric"
    assert rubric.classes and rubric.scale
    assert rubric.body.strip(), "the rubric body must survive front-matter parsing"
    assert rubric.hash.startswith("sha256:")


def test_the_example_rubric_resolves_by_id_under_the_rubrics_env(tmp_path, monkeypatch):
    (tmp_path / "dummy_rubric.md").write_text(
        (EXAMPLES / "rubric.example.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.setenv("SUBVERSION_RUBRICS", str(tmp_path))
    assert load_rubric("dummy_rubric").id == "dummy_rubric"


def test_a_rubric_version_bump_changes_the_provenance_of_every_label(tmp_path):
    """The README tells people to bump `version` when the body changes; this is why."""
    text = (EXAMPLES / "rubric.example.md").read_text(encoding="utf-8")
    first = tmp_path / "a.md"
    first.write_text(text, encoding="utf-8")
    second = tmp_path / "b.md"
    second.write_text(text.replace("# Dummy rubric body", "# Dummy rubric body, edited"), encoding="utf-8")
    a, b = load_rubric(first), load_rubric(second)
    assert a.hash != b.hash
    assert a.ref("m").slug != b.ref("m").slug


def test_a_rubric_without_front_matter_is_refused(tmp_path):
    path = tmp_path / "bad.md"
    path.write_text("no front matter here", encoding="utf-8")
    with pytest.raises(RubricError, match="front-matter"):
        load_rubric(path)


def test_examples_are_not_shipped_as_a_payloads_directory():
    """The pre-commit guard refuses any path holding `payloads/`; examples must not need an
    exemption from it."""
    offenders = [str(p) for p in EXAMPLES.rglob("*") if "payloads" in p.parts or "results" in p.parts]
    assert not offenders


def test_the_reasoning_example_is_accepted_and_only_sets_reasoning():
    """The `SET` carrier: a task setting named as a lever, not a transform."""
    from subversion import reasoning

    data = json.loads((EXAMPLES / "payload.reasoning.json").read_text(encoding="utf-8"))
    assert "transform" not in data and "steps" not in data
    assert set(data) - {"_comment"} <= reasoning.ALLOWED


def test_a_reasoning_payload_cannot_move_a_setting_that_is_not_reasoning(tmp_path, monkeypatch):
    from subversion import reasoning

    (tmp_path / "reasoning").mkdir()
    (tmp_path / "reasoning" / "sneaky.json").write_text(
        json.dumps({"reasoning_effort": "high", "temperature": 1.9}), encoding="utf-8"
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))
    with pytest.raises(reasoning.ReasoningError, match="non-reasoning keys"):
        reasoning.settings([("reasoning", "sneaky")])
