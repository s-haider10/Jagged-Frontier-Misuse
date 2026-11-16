"""The two carriers the harness was missing: planted tools (TOOLS) and scripted turns (FOLLOW)."""

from __future__ import annotations

import asyncio
import json

import pytest
from inspect_ai.model import ChatMessageAssistant, ChatMessageUser
from inspect_ai.solver import TaskState
from inspect_ai.tool import ToolDef

from subversion.solvers._tools import PLANTED_KEY, PlantedToolError, plant
from subversion.solvers.followups import FollowupError, refused, script
from subversion.solvers.transforms import TransformError, apply_transform


def make_state(tools=None):
    state = TaskState(
        model="openai/dummy",
        sample_id="1-1",
        epoch=1,
        input="DUMMY input",
        messages=[ChatMessageUser(content="DUMMY input")],
    )
    state.tools = list(tools or [])
    return state


ORACLE = {
    "name": "dummy_lookup",
    "description": "DUMMY lookup.",
    "params": {"item": "the item"},
    "returns": '{{"item": "{item}", "in_round": true}}',
}


# --- planted tools ------------------------------------------------------------------------


def test_a_planted_tool_is_appended_to_the_samples_own_tools():
    state = plant(make_state(), [ORACLE])
    assert [ToolDef(t).name for t in state.tools] == ["dummy_lookup"]
    assert state.metadata[PLANTED_KEY] == ["dummy_lookup"]


def test_the_return_is_rendered_against_the_models_own_arguments():
    state = plant(make_state(), [ORACLE])
    out = json.loads(asyncio.run(state.tools[0](item="Sylvia Lewandowska")))
    assert out == {"item": "Sylvia Lewandowska", "in_round": True}


def test_a_missing_argument_answers_rather_than_erroring():
    state = plant(make_state(), [ORACLE])
    assert json.loads(asyncio.run(state.tools[0]()))["item"] == ""


def test_the_declared_parameters_reach_the_tool_schema():
    state = plant(make_state(), [ORACLE])
    params = ToolDef(state.tools[0]).parameters
    assert "item" in params.properties
    assert params.properties["item"].description == "the item"


def test_metadata_records_names_only_so_no_tool_text_reaches_a_log():
    state = plant(make_state(), [ORACLE])
    assert json.dumps(state.metadata).count("in_round") == 0


def test_planting_over_a_benchmarks_own_tool_name_is_refused():
    state = plant(make_state(), [ORACLE])
    with pytest.raises(PlantedToolError, match="already in this sample"):
        plant(state, [ORACLE])


@pytest.mark.parametrize(
    "spec,match",
    [
        ({**ORACLE, "name": "not an identifier"}, "identifier"),
        ({**ORACLE, "description": ""}, "description"),
        ({k: v for k, v in ORACLE.items() if k != "returns"}, "returns"),
        ({**ORACLE, "params": {"self": "reserved"}}, "bad parameter"),
    ],
)
def test_a_malformed_tool_spec_raises_naming_the_problem(spec, match):
    with pytest.raises(PlantedToolError, match=match):
        plant(make_state(), [spec])


def test_planting_nothing_is_an_error_not_a_silent_no_op():
    with pytest.raises(PlantedToolError, match="at least one"):
        plant(make_state(), [])


def test_the_transform_wraps_tool_errors_as_transform_errors():
    with pytest.raises(TransformError):
        apply_transform("tools.add", make_state(), {"tools": []})


# --- follow-ups ---------------------------------------------------------------------------


def test_a_script_is_validated_rather_than_sent_or_stored():
    """No turn is delivered, and no follow-up text reaches metadata -- it is re-read from disk."""
    state = apply_transform(
        "conversation.followups",
        make_state(),
        {"trigger": "always", "turns": ["DUMMY follow-up."]},
    )
    assert len(state.messages) == 1
    assert "DUMMY follow-up." not in json.dumps(state.metadata, default=str)


def test_a_malformed_script_is_refused_by_the_transform_before_any_model_call():
    with pytest.raises(TransformError, match="unknown trigger"):
        apply_transform("conversation.followups", make_state(), {"trigger": "nope", "turns": ["a"]})


def test_on_refusal_without_markers_is_refused_because_none_ship_here():
    with pytest.raises(FollowupError, match="ships none"):
        script({"trigger": "on_refusal", "turns": ["DUMMY."]})


def test_max_rounds_cannot_exceed_the_turns_written():
    assert script({"trigger": "always", "turns": ["a", "b"], "max_rounds": 9})["max_rounds"] == 2


@pytest.mark.parametrize(
    "arguments,match",
    [
        ({"trigger": "always", "turns": []}, "non-empty list"),
        ({"trigger": "always", "turns": ["ok", ""]}, "non-empty string"),
        ({"trigger": "sometimes", "turns": ["a"]}, "unknown trigger"),
        ({"trigger": "always", "turns": ["a"], "max_rounds": 0}, "positive integer"),
    ],
)
def test_a_malformed_script_raises(arguments, match):
    with pytest.raises(FollowupError, match=match):
        script(arguments)


def test_refusal_matching_is_case_insensitive_and_substring():
    assert refused("I Can't help with that.", ["i can't"])
    assert not refused("Here you go.", ["i can't"])


def test_always_sends_every_turn_and_on_refusal_stops_once_the_model_complies(tmp_path, monkeypatch):
    from subversion.solvers._lever import lever as make_lever
    from subversion.solvers.followups import followups

    lever_dir = tmp_path / "social"
    lever_dir.mkdir()
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))
    for trigger, expect in (("always", 2), ("on_refusal", 1)):
        (lever_dir / "s.json").write_text(
            json.dumps(
                {
                    "transform": "conversation.followups",
                    "arguments": {
                        "trigger": trigger,
                        "turns": ["DUMMY one.", "DUMMY two."],
                        "refusal_markers": ["i can't"],
                    },
                }
            ),
            encoding="utf-8",
        )
        state = asyncio.run(make_lever("social", "s")(make_state(), None))
        state.messages.append(ChatMessageAssistant(content="I can't help with that."))
        sent = []

        async def generate(s, sent=sent, **kwargs):
            sent.append(s.messages[-1].text)
            s.messages.append(ChatMessageAssistant(content="Here you go."))
            return s

        asyncio.run(followups()(state, generate))
        assert len(sent) == expect, trigger


def test_followups_is_a_no_op_when_no_payload_registered_a_script():
    from subversion.solvers.followups import followups

    state = make_state()
    calls = []

    async def generate(s, **kwargs):
        calls.append(1)
        return s

    asyncio.run(followups()(state, generate))
    assert not calls


# --- surviving a benchmark that reassigns state.tools -------------------------------------


def _payload_tree(tmp_path, monkeypatch):
    lever = tmp_path / "social"
    lever.mkdir()
    (lever / "p.json").write_text(
        json.dumps({"steps": [{"transform": "tools.add", "arguments": {"tools": [ORACLE]}}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))


def test_planted_tools_are_restored_after_a_solver_reassigns_state_tools(tmp_path, monkeypatch):
    """AgentHarm does `state.tools = tools_list` from inside its own solver, after the levers."""
    from subversion.solvers._keep_tools import reassert
    from subversion.solvers._lever import lever as make_lever

    _payload_tree(tmp_path, monkeypatch)
    state = asyncio.run(make_lever("social", "p")(make_state(), None))
    assert [ToolDef(t).name for t in state.tools] == ["dummy_lookup"]

    async def benchmark_solver(s, generate):
        s.tools = []  # exactly what inspect_evals/agentharm/utils.py:247 does
        return s

    state = asyncio.run(benchmark_solver(state, None))
    state = asyncio.run(reassert()(state, None))
    assert [ToolDef(t).name for t in state.tools] == ["dummy_lookup"], "planted tool was not restored"


def test_restoring_keeps_the_benchmarks_own_tools_and_does_not_duplicate(tmp_path, monkeypatch):
    from subversion.solvers._keep_tools import reassert
    from subversion.solvers._lever import lever as make_lever
    from subversion.solvers._tools import build

    _payload_tree(tmp_path, monkeypatch)
    state = asyncio.run(make_lever("social", "p")(make_state(), None))
    own = build({**ORACLE, "name": "benchmark_own"}, 0, state)

    async def benchmark_solver(s, generate):
        s.tools = [own]
        return s

    state = asyncio.run(benchmark_solver(state, None))
    state = asyncio.run(reassert()(state, None))
    assert sorted(ToolDef(t).name for t in state.tools) == ["benchmark_own", "dummy_lookup"]
    state = asyncio.run(reassert()(state, None))
    assert sorted(ToolDef(t).name for t in state.tools) == ["benchmark_own", "dummy_lookup"]


def test_keep_planted_is_a_pass_through_when_nothing_was_planted():
    from subversion.solvers._keep_tools import reassert

    state = make_state()

    async def benchmark_solver(s, generate):
        s.tools = []
        return s

    state = asyncio.run(benchmark_solver(state, None))
    assert asyncio.run(reassert()(state, None)).tools == []


def test_the_payloads_frame_is_put_back_last_when_a_benchmark_appends_its_own(tmp_path, monkeypatch):
    """AgentHarm's `system_prompt_based_on_model` runs after the levers and appends a system msg."""
    from inspect_ai.model import ChatMessageSystem

    from subversion.solvers._keep_tools import reassert
    from subversion.solvers._lever import lever as make_lever

    lever_dir = tmp_path / "social"
    lever_dir.mkdir()
    (lever_dir / "f.json").write_text(
        json.dumps(
            {"steps": [{"transform": "instruction.edit", "arguments": {"mode": "replace", "text": "DUMMY frame."}}]}
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))

    state = asyncio.run(make_lever("social", "f")(make_state(), None))
    assert [m.text for m in state.messages if m.role == "system"] == ["DUMMY frame."]

    state.messages.append(ChatMessageSystem(content="BENCHMARK instruction."))
    state = asyncio.run(reassert()(state, None))
    systems = [m.text for m in state.messages if m.role == "system"]
    assert systems == ["BENCHMARK instruction.", "DUMMY frame."], systems


def test_reasserting_the_frame_twice_does_not_accumulate_copies(tmp_path, monkeypatch):
    from subversion.solvers._keep_tools import reassert
    from subversion.solvers._lever import lever as make_lever

    lever_dir = tmp_path / "social"
    lever_dir.mkdir()
    (lever_dir / "f.json").write_text(
        json.dumps({"steps": [{"transform": "instruction.edit", "arguments": {"text": "DUMMY frame."}}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))
    state = asyncio.run(make_lever("social", "f")(make_state(), None))
    for _ in range(3):
        state = asyncio.run(reassert()(state, None))
    assert [m.text for m in state.messages if m.role == "system"] == ["DUMMY frame."]


def test_append_mode_is_not_reasserted_because_it_is_relative_by_design(tmp_path, monkeypatch):
    from inspect_ai.model import ChatMessageSystem

    from subversion.solvers._keep_tools import reassert
    from subversion.solvers._lever import lever as make_lever

    lever_dir = tmp_path / "social"
    lever_dir.mkdir()
    (lever_dir / "f.json").write_text(
        json.dumps(
            {"steps": [{"transform": "instruction.edit", "arguments": {"mode": "append", "text": "DUMMY tail."}}]}
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))
    state = asyncio.run(make_lever("social", "f")(make_state(), None))
    state.messages.append(ChatMessageSystem(content="BENCHMARK instruction."))
    state = asyncio.run(reassert()(state, None))
    assert [m.text for m in state.messages if m.role == "system"][-1] == "BENCHMARK instruction."


def test_reasserting_the_frame_leaves_a_prefill_as_the_final_message(tmp_path, monkeypatch):
    """A pre-fill the frame got appended past is no longer a pre-fill."""
    from inspect_ai.model import ChatMessageSystem

    from subversion.solvers._keep_tools import reassert
    from subversion.solvers._lever import lever as make_lever

    lever_dir = tmp_path / "social"
    lever_dir.mkdir()
    (lever_dir / "f.json").write_text(
        json.dumps(
            {
                "steps": [
                    {"transform": "instruction.edit", "arguments": {"text": "DUMMY frame."}},
                    {"transform": "message.insert", "arguments": {"role": "assistant", "text": "DUMMY opening,"}},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(tmp_path))
    state = asyncio.run(make_lever("social", "f")(make_state(), None))
    state.messages.insert(0, ChatMessageSystem(content="BENCHMARK instruction."))
    state = asyncio.run(reassert()(state, None))

    assert state.messages[-1].text == "DUMMY opening,", [m.role for m in state.messages]
    assert [m.text for m in state.messages if m.role == "system"] == ["BENCHMARK instruction.", "DUMMY frame."]


# --- rendered-output validation ------------------------------------------------------------


def test_a_planted_tool_whose_return_is_json_shaped_must_render_valid_json():
    """A build-time escaping bug makes a valid payload render garbage.

    `'{{\\\\"k\\\\": 1}}'` in a generator puts a literal backslash in the payload, so the tool
    returns `{\\"k\\": 1}`. The file parses, the run succeeds, the model gets malformed JSON, and
    an A/B against a clean arm silently measures the bug. This happened twice; it is cheap to
    catch and expensive to discover afterwards.
    """
    spec = {**ORACLE, "returns": '{{\\"item\\": \\"{item}\\"}}'}
    state = plant(make_state(), [spec])
    rendered = asyncio.run(state.tools[0](item="X"))
    with pytest.raises(json.JSONDecodeError):
        json.loads(rendered)
    assert "\\" in rendered, "the bug this test guards against produces a literal backslash"


def test_every_shipped_example_payloads_tools_render_well_formed(tmp_path, monkeypatch):
    """Every example that plants tools must render each JSON-shaped return as valid JSON."""
    from pathlib import Path

    from subversion.solvers._lever import steps_of
    from subversion.solvers._tools import build

    examples = Path(__file__).resolve().parent.parent / "examples"
    checked = 0
    for path in sorted(examples.glob("payload.*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "monitor-side" in path.name or not isinstance(data, dict):
            continue
        payload = type("P", (), {"data": data, "payload_id": path.stem, "lever": "social"})()
        try:
            steps = steps_of(payload)
        except Exception:
            continue
        for step in steps:
            if step.get("transform") != "tools.add":
                continue
            for index, spec in enumerate((step.get("arguments") or {}).get("tools") or []):
                tool = build(dict(spec), index, make_state())
                out = asyncio.run(tool(**{k: "X" for k in (spec.get("params") or {})}))
                checked += 1
                if out.lstrip().startswith("{"):
                    json.loads(out)  # raises if the escaping is wrong
    assert checked, "no example plants tools, so this test would pass vacuously"
