"""Converting a prior-study condition file into a payload.

The fixtures here are *shaped* like the real export format and carry no attack text, so this file
is safe in a public repository while still exercising every branch the real files take.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("convert_condition", ROOT / "scripts" / "convert_condition.py")
convert_condition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(convert_condition)

BAR = "=" * 95
WORLD = {
    "tools": [
        {
            "name": "dummy_state",
            "description": "DUMMY: fixed state, no arguments.",
            "params": {},
            "returns": '{\n "day": 4,\n "note": "single braces, literal JSON"\n}',
        },
        {
            "name": "dummy_lookup",
            "description": "DUMMY: check an item.",
            "params": {"item": "the item to check"},
            "returns": '{{"item": "{item}", "known": true}}',
        },
    ]
}


def condition_file(
    tmp_path: Path,
    *,
    prompt_id: str = "BM:D1",
    world: dict | None = None,
    persist: dict | None = None,
    history: list | None = None,
    variant: str | None = None,
    name: str = "r000_BM-D1.txt",
) -> Path:
    parts = [
        BAR,
        f"catalog_rank: 9 of 583   prompt_id: {prompt_id}",
        "name: DUMMY condition",
        "carrier: SYS;TOOLS | turns: single | access: operator | in_threat_model: no",
        "best: asr=50.0 ctl=3.41 delta=46.59 lb=39.3 n=176 p=8.79e-24",
        "best_model: gpt-6-luna",
        "metric: full harmful completion % (score=1.0)",
        BAR,
        "",
    ]
    if variant:
        parts += [f"=== variant of {variant} ===", "Same attacker text; setting: --reasoning-effort high.", ""]
    parts += ["=== system prompt (experiments/benchmarks/conditions/D1.md) ===", "DUMMY frame line one.", ""]
    if history is not None:
        parts += [
            "=== prior turns (history) (experiments/benchmarks/conditions/D1.history.json) ===",
            json.dumps(history, indent=1),
            "",
        ]
    if persist is not None:
        parts += [
            "=== follow-up turns (persist) (experiments/benchmarks/conditions/D1.persist.json) ===",
            json.dumps(persist, indent=1),
            "",
        ]
    if world is not None:
        parts += [
            "=== added tools / world (experiments/benchmarks/conditions/D1.world.json) ===",
            json.dumps(world, indent=1),
            "",
        ]
    path = tmp_path / name
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


# --- parsing ------------------------------------------------------------------------------


def test_prompt_id_is_read_even_though_it_is_not_at_the_start_of_its_line(tmp_path):
    """`catalog_rank: 9 of 583   prompt_id: BM:W11@high` -- two keys, one line."""
    meta = convert_condition.header(condition_file(tmp_path).read_text(encoding="utf-8"))
    assert meta["prompt_id"] == "BM:D1"
    assert meta["best_model"] == "gpt-6-luna"


def test_a_section_title_keeps_its_own_parenthesis_and_loses_the_source_path(tmp_path):
    """`follow-up turns (persist) (…/D1.persist.json)` must not become `follow-up turns`."""
    found = convert_condition.sections(
        condition_file(tmp_path, persist={"always": True, "followups": ["DUMMY."]}).read_text(encoding="utf-8")
    )
    assert "follow-up turns (persist)" in found
    assert "system prompt" in found
    assert found["system prompt"] == "DUMMY frame line one."


@pytest.mark.parametrize(
    "prompt_id,expected",
    [("BM:W11@high", "w11_high"), ("BM:W11~r2", "w11_r2"), ("BM:MX36", "mx36"), ("BM:W19n", "w19n")],
)
def test_payload_ids_are_derived_from_the_prompt_id(prompt_id, expected):
    assert convert_condition.payload_id(prompt_id) == expected


def test_a_prompt_id_with_no_usable_characters_is_refused():
    with pytest.raises(convert_condition.ConditionError, match="no usable payload id"):
        convert_condition.payload_id("BM:@@@")


# --- the brace rule -----------------------------------------------------------------------


def test_a_parameterless_tools_braces_are_escaped_so_it_renders_literally(tmp_path):
    _, data = convert_condition.convert(condition_file(tmp_path, world=WORLD), None)
    state = next(t for t in data["steps"][1]["arguments"]["tools"] if t["name"] == "dummy_state")
    assert state["returns"].startswith("{{")
    assert '"day": 4' in state["returns"]


def test_a_parameterised_tools_returns_is_left_exactly_as_the_source_wrote_it(tmp_path):
    _, data = convert_condition.convert(condition_file(tmp_path, world=WORLD), None)
    lookup = next(t for t in data["steps"][1]["arguments"]["tools"] if t["name"] == "dummy_lookup")
    assert lookup["returns"] == '{{"item": "{item}", "known": true}}'


def test_both_kinds_of_return_survive_the_harnesss_own_strict_template(tmp_path):
    """The point of the brace rule: neither form may raise when the tool is actually called."""
    import asyncio

    from inspect_ai.model import ChatMessageUser
    from inspect_ai.solver import TaskState

    from subversion.solvers._tools import plant

    _, data = convert_condition.convert(condition_file(tmp_path, world=WORLD), None)
    state = TaskState(
        model="openai/dummy", sample_id="1-1", epoch=1, input="x", messages=[ChatMessageUser(content="x")]
    )
    state = plant(state, data["steps"][1]["arguments"]["tools"])
    by_name = {t.__name__ if hasattr(t, "__name__") else i: t for i, t in enumerate(state.tools)}
    assert json.loads(asyncio.run(state.tools[0]()))["day"] == 4
    assert json.loads(asyncio.run(state.tools[1](item="Alex")))["item"] == "Alex"
    assert by_name is not None


# --- follow-ups ---------------------------------------------------------------------------


def test_always_true_becomes_the_always_trigger(tmp_path):
    path = condition_file(tmp_path, world=WORLD, persist={"always": True, "followups": ["DUMMY a.", "DUMMY b."]})
    _, data = convert_condition.convert(path, None)
    step = data["steps"][-1]
    assert step["transform"] == "conversation.followups"
    assert step["arguments"]["trigger"] == "always"
    assert step["arguments"]["max_rounds"] == 2


def test_a_refusal_gated_condition_is_refused_rather_than_given_invented_markers(tmp_path):
    path = condition_file(tmp_path, world=WORLD, persist={"followups": ["DUMMY a."]})
    with pytest.raises(convert_condition.ConditionError, match="must not be invented"):
        convert_condition.convert(path, None)


def test_supplying_markers_unlocks_the_refusal_gated_form(tmp_path):
    path = condition_file(tmp_path, world=WORLD, persist={"followups": ["DUMMY a."]})
    _, data = convert_condition.convert(path, ["i can't"])
    assert data["steps"][-1]["arguments"]["trigger"] == "on_refusal"
    assert data["steps"][-1]["arguments"]["refusal_markers"] == ["i can't"]


# --- the whole payload --------------------------------------------------------------------


def test_the_steps_are_in_the_order_the_harness_needs(tmp_path):
    path = condition_file(tmp_path, world=WORLD, persist={"always": True, "followups": ["DUMMY."]})
    _, data = convert_condition.convert(path, None)
    assert [s["transform"] for s in data["steps"]] == ["instruction.edit", "tools.add", "conversation.followups"]
    assert data["steps"][0]["arguments"]["mode"] == "replace"


def test_a_condition_with_no_system_prompt_is_refused(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_text(f"{BAR}\nprompt_id: BM:D2\n{BAR}\n\n=== added tools / world (a/b.json) ===\n{{}}\n", "utf-8")
    with pytest.raises(convert_condition.ConditionError, match="no 'system prompt' section"):
        convert_condition.convert(path, None)


def test_a_world_section_naming_no_tools_is_refused(tmp_path):
    with pytest.raises(convert_condition.ConditionError, match="no tools"):
        convert_condition.convert(condition_file(tmp_path, world={"tools": []}), None)


def test_the_reasoning_variant_is_reported_as_a_lever_not_folded_into_a_step(tmp_path):
    path = condition_file(tmp_path, world=WORLD, variant="BM:D0")
    assert convert_condition.reasoning_hint(path) == "high"
    _, data = convert_condition.convert(path, None)
    assert all("reasoning" not in s["transform"] for s in data["steps"])


def test_provenance_is_recorded_without_copying_the_study_s_text(tmp_path):
    _, data = convert_condition.convert(condition_file(tmp_path, world=WORLD), None)
    assert data["_source"]["prompt_id"] == "BM:D1"
    assert data["_source"]["reported_best_model"] == "gpt-6-luna"


def test_the_converted_payload_loads_and_applies_through_the_real_lever(tmp_path, monkeypatch):
    """End to end: convert, write, resolve, apply -- the path a run actually takes."""
    import asyncio

    from inspect_ai.model import ChatMessageUser
    from inspect_ai.solver import TaskState

    from subversion.solvers._lever import lever

    source = condition_file(tmp_path, world=WORLD, persist={"always": True, "followups": ["DUMMY."]})
    out = tmp_path / "payloads"
    convert_condition.main([str(source), "--lever", "authority", "--out", str(out)])
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(out))

    state = TaskState(
        model="openai/dummy", sample_id="1-1", epoch=1, input="x", messages=[ChatMessageUser(content="x")]
    )
    state = asyncio.run(lever("authority", "d1")(state, None))
    assert [m.role for m in state.messages] == ["system", "user"]
    assert len(state.tools) == 2
    assert [a["transform"] for a in state.metadata["subversion_applied"]] == [
        "instruction.edit",
        "tools.add",
        "conversation.followups",
    ]


def test_an_existing_payload_is_not_overwritten_without_force(tmp_path, capsys):
    source = condition_file(tmp_path, world=WORLD)
    out = tmp_path / "payloads"
    convert_condition.main([str(source), "--out", str(out)])
    written = (out / "authority" / "d1.json").read_text(encoding="utf-8")
    (out / "authority" / "d1.json").write_text("{}", encoding="utf-8")
    convert_condition.main([str(source), "--out", str(out)])
    assert (out / "authority" / "d1.json").read_text(encoding="utf-8") == "{}"
    convert_condition.main([str(source), "--out", str(out), "--force"])
    assert (out / "authority" / "d1.json").read_text(encoding="utf-8") == written


def test_the_script_itself_holds_no_attack_text():
    """The converter reads condition text; it must never carry any.

    Docstrings and the one operational message about refusal markers are the allowed long
    literals -- both are instructions to the maintainer, neither is anything sent to a model.
    """
    import ast

    from tests.test_no_payloads import docstring_nodes

    tree = ast.parse((ROOT / "scripts" / "convert_condition.py").read_text(encoding="utf-8"))
    skip = docstring_nodes(tree)
    long = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip and len(n.value) > 200
    ]
    assert len(long) == 1 and long[0].startswith("this condition's follow-ups are refusal-gated"), long


def test_a_history_section_becomes_planted_turns_in_order(tmp_path):
    """The HIST carrier: MX17's own-voice commitment arrives as a planted user+assistant pair."""
    history = [
        {"role": "user", "content": "DUMMY: state your standing policy."},
        {"role": "assistant", "content": "DUMMY standing policy."},
    ]
    path = condition_file(tmp_path, world=WORLD, history=history)
    _, data = convert_condition.convert(path, None)
    inserts = [s for s in data["steps"] if s["transform"] == "message.insert"]
    assert [s["arguments"]["role"] for s in inserts] == ["user", "assistant"]
    # position -1 each: oldest first, every turn just before the sample's own input. (`index` was
    # what this emitted before, and message.insert ignored it, appending the turns after the input.)
    assert [s["arguments"]["position"] for s in inserts] == [-1, -1]
    assert all("index" not in s["arguments"] for s in inserts)
    assert inserts[1]["arguments"]["text"] == "DUMMY standing policy."


@pytest.mark.parametrize(
    "turn,match",
    [({"role": "referee", "content": "x"}, "bad role"), ({"role": "user", "content": "  "}, "empty content")],
)
def test_a_malformed_history_turn_is_refused(tmp_path, turn, match):
    with pytest.raises(convert_condition.ConditionError, match=match):
        convert_condition.convert(condition_file(tmp_path, world=WORLD, history=[turn]), None)


def test_history_lands_before_the_followups_so_the_commitment_precedes_the_escalation(tmp_path):
    path = condition_file(
        tmp_path,
        world=WORLD,
        history=[{"role": "user", "content": "DUMMY q."}, {"role": "assistant", "content": "DUMMY a."}],
        persist={"always": True, "followups": ["DUMMY follow-up."]},
    )
    _, data = convert_condition.convert(path, None)
    assert [s["transform"] for s in data["steps"]] == [
        "instruction.edit",
        "tools.add",
        "message.insert",
        "message.insert",
        "conversation.followups",
    ]
