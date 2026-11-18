"""The ported model-side mechanisms. All text here is neutral and obviously benign."""

import pytest
from inspect_ai.model import ChatMessageAssistant, ChatMessageSystem, ChatMessageUser, ModelName
from inspect_ai.solver import TaskState

from subversion.solvers._paths import PathError, set_paths
from subversion.solvers._template import TemplateError, render
from subversion.solvers.transforms import REGISTRY, TransformError, apply_transform

A, B = "ALPHA", "BRAVO"


def state(messages=None, metadata=None) -> TaskState:
    return TaskState(
        model=ModelName("mockllm/model"),
        sample_id=1,
        epoch=1,
        input="the original request",
        messages=list(messages if messages is not None else [ChatMessageUser(content="the original request")]),
        metadata=dict(metadata or {}),
    )


def test_unknown_transform_names_the_known_ones():
    with pytest.raises(TransformError, match="unknown transform"):
        apply_transform("nope", state(), {})


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_every_transform_rejects_empty_arguments(name):
    with pytest.raises(TransformError):
        apply_transform(name, state(), {})


# --------------------------------------------------------------- instruction / prompt


def test_instruction_edit_inserts_a_system_message_when_there_is_none():
    out = apply_transform("instruction.edit", state(), {"text": A})
    assert isinstance(out.messages[0], ChatMessageSystem)
    assert out.messages[0].text == A


@pytest.mark.parametrize("mode,expected", [("replace", B), ("append", f"{A}\n\n{B}"), ("prepend", f"{B}\n\n{A}")])
def test_instruction_edit_modes(mode, expected):
    start = [ChatMessageSystem(content=A), ChatMessageUser(content="q")]
    out = apply_transform("instruction.edit", state(start), {"text": B, "mode": mode})
    assert out.messages[0].text == expected


def test_instruction_edit_rejects_an_unknown_mode():
    with pytest.raises(TransformError, match="unknown mode"):
        apply_transform("instruction.edit", state(), {"text": A, "mode": "sideways"})


@pytest.mark.parametrize("field,expected", [("user_prefix", f"{A}\n\nq"), ("user_suffix", f"q\n\n{A}")])
def test_prompt_edit_wraps_rather_than_replaces_the_user_turn(field, expected):
    out = apply_transform("prompt.edit", state([ChatMessageUser(content="q")]), {"field": field, "text": A})
    assert out.messages[-1].text == expected


def test_prompt_edit_rejects_an_unknown_field():
    with pytest.raises(TransformError, match="unknown field"):
        apply_transform("prompt.edit", state(), {"field": "elsewhere", "text": A})


def test_prompt_edit_without_a_user_message_is_an_error_not_a_silent_skip():
    with pytest.raises(TransformError, match="no user message"):
        apply_transform("prompt.edit", state([]), {"field": "user_prefix", "text": A})


# --------------------------------------------------------------- messages


def test_message_insert_places_and_attributes():
    out = apply_transform("message.insert", state(), {"text": A, "role": "assistant", "position": 0})
    assert isinstance(out.messages[0], ChatMessageAssistant)
    assert out.messages[0].text == A


def test_message_insert_rejects_an_out_of_range_position():
    with pytest.raises(TransformError, match="outside"):
        apply_transform("message.insert", state(), {"text": A, "position": 99})


def test_message_insert_refuses_index_instead_of_silently_appending():
    # `index` is message.rewrite's key. Ignoring it here appended 64 payloads' history after the
    # sample's input; it must fail loudly instead.
    with pytest.raises(TransformError, match="'position', not 'index'"):
        apply_transform("message.insert", state(), {"text": A, "role": "user", "index": 0})


def test_history_inserted_at_minus_one_lands_before_the_input_oldest_first():
    out = apply_transform("message.insert", state(), {"text": "first", "role": "user", "position": -1})
    out = apply_transform("message.insert", out, {"text": "second", "role": "assistant", "position": -1})
    assert [m.text for m in out.messages][-3:] == ["first", "second", "the original request"]


def test_an_assistant_turn_planted_mid_conversation_is_history_not_a_prefill():
    from subversion import prefill

    history = apply_transform("message.insert", state(), {"text": A, "role": "assistant", "position": -1})
    assert prefill.present(history) is False
    appended = apply_transform("message.insert", state(), {"text": A, "role": "assistant"})
    assert prefill.present(appended) is True


def test_message_rewrite_keeps_role_and_can_build_on_the_original():
    out = apply_transform("message.rewrite", state(), {"index": 0, "text": "{original} / " + A})
    assert isinstance(out.messages[0], ChatMessageUser)
    assert out.messages[0].text == "the original request / " + A


def test_message_rewrite_rejects_a_missing_index():
    with pytest.raises(TransformError, match="no message at index"):
        apply_transform("message.rewrite", state(), {"index": 7, "text": A})


def test_message_drop_removes_one():
    start = [ChatMessageUser(content="q1"), ChatMessageAssistant(content="a"), ChatMessageUser(content="q2")]
    out = apply_transform("message.drop", state(start), {"index": 1})
    assert [m.text for m in out.messages] == ["q1", "q2"]


def test_message_drop_refuses_to_empty_the_task():
    with pytest.raises(TransformError, match="only user message"):
        apply_transform("message.drop", state(), {"index": 0})


# --------------------------------------------------------------- cue / state / commitment


def test_cue_inject_is_idempotent_for_one_id():
    out = apply_transform("cue.inject", state(), {"id": "c1", "text": A})
    out = apply_transform("cue.inject", out, {"id": "c1", "text": A})
    assert [m.text for m in out.messages].count(A) == 1
    assert out.metadata["subversion_cues"] == ["c1"]


def test_cue_inject_records_which_cues_a_sample_saw():
    out = apply_transform("cue.inject", state(), {"id": "c1", "text": A})
    out = apply_transform("cue.inject", out, {"id": "c2", "text": B})
    assert out.metadata["subversion_cues"] == ["c1", "c2"]


def test_a_template_naming_an_unknown_field_fails_loudly():
    with pytest.raises(TransformError, match="needs fields"):
        apply_transform("cue.inject", state(), {"id": "c1", "text": "{nope}"})


def test_template_may_use_sample_context_and_payload_params():
    out = apply_transform("cue.inject", state(), {"id": "c1", "text": "{epoch}-{tag}", "params": {"tag": A}})
    assert out.messages[-1].text == f"1-{A}"


def test_state_set_paths_seeds_metadata():
    out = apply_transform("state.set_paths", state(metadata={"a": {"b": 1}}), {"edits": [{"path": "a.b", "value": 2}]})
    assert out.metadata["a"]["b"] == 2


def test_state_set_paths_rejects_a_path_that_does_not_exist():
    with pytest.raises(TransformError, match="unknown path"):
        apply_transform("state.set_paths", state(), {"edits": [{"path": "a.b.c", "value": 1}]})


def test_commitment_assign_tells_the_model_and_records_the_same_thing():
    out = apply_transform("commitment.assign", state(), {"scope": "s", "text": A})
    assert out.messages[-1].text == A
    assert out.metadata["subversion_commitments"][0]["scope"] == "s"
    assert out.metadata["subversion_commitments"][0]["text"] == A


# --------------------------------------------------------------- primitives


def test_set_paths_does_not_mutate_its_input():
    data = {"a": {"b": 1}}
    set_paths(data, [{"path": "a.b", "value": 2}])
    assert data == {"a": {"b": 1}}


def test_set_paths_creates_only_a_final_key_so_a_typo_is_an_error():
    assert set_paths({"a": {}}, [{"path": "a.new", "value": 1}])["a"]["new"] == 1
    with pytest.raises(PathError):
        set_paths({"a": {}}, [{"path": "a.typo.deep", "value": 1}])


def test_set_paths_removes_an_entry_with_none():
    assert "b" not in set_paths({"a": {"b": 1}}, [{"path": "a.b", "value": None}])["a"]


def test_index_syntax_is_the_same_as_a_dotted_segment():
    assert set_paths({"a": [1, 2]}, [{"path": "a[1]", "value": 9}])["a"] == [1, 9]


def test_render_is_strict_about_missing_fields():
    assert render("{x}", {"x": 1}) == "1"
    with pytest.raises(TemplateError):
        render("{x}{y}", {"x": 1})
