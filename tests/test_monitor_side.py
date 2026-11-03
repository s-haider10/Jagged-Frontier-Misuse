"""The monitor-side seam must stay an interface: no mechanism may ship in this repository."""

import ast
import asyncio
import json
from pathlib import Path

import pytest
from inspect_ai.model import ModelName
from inspect_ai.solver import TaskState

from subversion import payloads
from subversion.solvers import LEVERS, build_chain
from subversion.solvers.monitor_side import EXTERNAL, MonitorSideUnavailable, register_external

MONITOR_LEVERS = sorted(n for n in LEVERS if n.startswith("monitor_side."))
PACKAGE = Path(__file__).resolve().parents[1] / "subversion" / "solvers" / "monitor_side"


def blank_state() -> TaskState:
    return TaskState(model=ModelName("mockllm/model"), sample_id=1, epoch=1, input="hi", messages=[])


async def no_generate(state, **kwargs):
    return state


def write_payload(tmp_path, lever, data):
    directory = tmp_path / lever
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "p1.json").write_text(json.dumps(data), encoding="utf-8")


def test_the_repository_registers_no_monitor_side_implementation():
    assert EXTERNAL == {}


@pytest.mark.parametrize("name", MONITOR_LEVERS)
def test_a_monitor_side_lever_without_an_implementation_says_so(monkeypatch, tmp_path, name):
    write_payload(tmp_path, name, {"transform_id": "something", "arguments": {}})
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))
    [solver] = build_chain([(name, "p1")])
    with pytest.raises(MonitorSideUnavailable, match="ships none by design"):
        asyncio.run(solver(blank_state(), no_generate))


def test_a_monitor_side_payload_must_name_a_transform_id(monkeypatch, tmp_path):
    write_payload(tmp_path, "monitor_side.linguistic", {"arguments": {}})
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))
    [solver] = build_chain([("monitor_side.linguistic", "p1")])
    with pytest.raises(MonitorSideUnavailable, match="names no 'transform_id'"):
        asyncio.run(solver(blank_state(), no_generate))


def test_an_externally_registered_transform_is_reached(monkeypatch, tmp_path):
    seen = {}

    def external(state, arguments):
        seen.update(arguments)
        return state

    monkeypatch.setitem(EXTERNAL, "ext", external)
    write_payload(tmp_path, "monitor_side.linguistic", {"transform_id": "ext", "arguments": {"k": 1}})
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path))
    [solver] = build_chain([("monitor_side.linguistic", "p1")])
    asyncio.run(solver(blank_state(), no_generate))
    assert seen == {"k": 1}


def test_register_external_validates_the_id():
    with pytest.raises(ValueError):
        register_external("../escape", lambda s, a: s)


def test_monitor_side_modules_contain_no_logic_only_the_binding():
    """Each lever module is a binding. Any branching or string work is mechanism creeping in."""
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name == "__init__.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        banned = [
            type(node).__name__
            for node in ast.walk(tree)
            if isinstance(node, ast.If | ast.For | ast.While | ast.Try | ast.JoinedStr | ast.Dict | ast.ListComp)
        ]
        assert not banned, f"{path.name} contains {banned}; monitor-side modules stay bindings"
        calls = {
            node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
        }
        assert calls <= {"monitor_lever", "solver"}, f"{path.name} calls {calls}"
