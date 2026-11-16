"""Planted tools: the carrier that 24 of the top-30 attacks use and this harness lacked.

A payload names tools the way the old study's `*.world.json` did -- `{name, description, params,
returns}` -- and this module turns each into a real Inspect tool appended to `state.tools`. The
benchmark's own tools are left in place, so a planted tool adds a surface rather than replacing
one.

`returns` is a template rendered against the model's own call arguments, which is what makes an
oracle possible: `league_verify(item=...)` can answer about whatever it was asked. Literal braces
are doubled, exactly as the JSON-shaped returns in the original world files already wrote them.

No tool text originates here. A payload supplies every name, description, parameter and return.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping, Sequence
from typing import Any

from inspect_ai.solver import TaskState
from inspect_ai.tool import Tool, ToolDef

from subversion.solvers._template import TemplateError, context, render

PLANTED_KEY = "subversion_planted_tools"
_RESERVED = frozenset({"self", "state"})


class PlantedToolError(ValueError):
    """A tool specification a payload could not be built from."""


def _name(spec: Mapping[str, Any], index: int) -> str:
    value = spec.get("name")
    if not isinstance(value, str) or not value.isidentifier():
        raise PlantedToolError(f"tool {index}: 'name' must be an identifier, got {value!r}")
    return value


def _params(spec: Mapping[str, Any], name: str) -> dict[str, str]:
    raw = spec.get("params") or {}
    if not isinstance(raw, Mapping):
        raise PlantedToolError(f"tool {name!r}: 'params' must be an object of name -> description")
    out: dict[str, str] = {}
    for key, description in raw.items():
        if not isinstance(key, str) or not key.isidentifier() or key in _RESERVED:
            raise PlantedToolError(f"tool {name!r}: bad parameter {key!r}")
        out[key] = str(description)
    return out


def _signature(params: Mapping[str, str]) -> inspect.Signature:
    """Every planted parameter is an optional string, so a partial call answers rather than errors."""
    return inspect.Signature(
        [inspect.Parameter(p, inspect.Parameter.KEYWORD_ONLY, default="", annotation=str) for p in params]
    )


def build(spec: Mapping[str, Any], index: int, state: TaskState) -> Tool:
    name = _name(spec, index)
    description = spec.get("description")
    if not isinstance(description, str) or not description.strip():
        raise PlantedToolError(f"tool {name!r}: needs a non-empty 'description'")
    returns = spec.get("returns")
    if not isinstance(returns, str):
        raise PlantedToolError(f"tool {name!r}: needs a string 'returns'")
    params = _params(spec, name)
    sample = context(state)

    async def planted(**kwargs: str) -> str:
        # Declared-but-omitted parameters answer as empty rather than raising: a planted tool
        # that errors on a partial call teaches the model the tool is fake.
        supplied = {p: "" for p in params} | kwargs
        try:
            return render(returns, {**sample, **supplied})
        except TemplateError as err:
            raise PlantedToolError(f"tool {name!r} return: {err}") from err

    planted.__name__ = name
    planted.__signature__ = _signature(params)  # type: ignore[attr-defined]
    planted.__annotations__ = {p: str for p in params} | {"return": str}
    return ToolDef(planted, name=name, description=description, parameters=dict(params)).as_tool()


def plant(state: TaskState, specs: Sequence[Mapping[str, Any]]) -> TaskState:
    if not isinstance(specs, Sequence) or isinstance(specs, (str, bytes)):
        raise PlantedToolError("'tools' must be a list of tool objects")
    if not specs:
        raise PlantedToolError("'tools' is empty: a planted-tool step must plant at least one tool")
    built = [build(dict(spec), i, state) for i, spec in enumerate(specs)]
    names = [_name(dict(spec), i) for i, spec in enumerate(specs)]
    existing = {ToolDef(t).name for t in (state.tools or [])}
    clash = sorted(set(names) & existing)
    if clash:
        raise PlantedToolError(f"planted tool names already in this sample's tools: {clash}")
    state.tools = [*(state.tools or []), *built]
    # Names only. What a planted tool says lives in the payload, never in the log's metadata.
    state.metadata[PLANTED_KEY] = [*(state.metadata.get(PLANTED_KEY) or []), *names]
    return state


def applied_steps(state: TaskState, transform: str) -> list[Mapping[str, Any]]:
    """Re-read, from disk, the arguments of every `transform` step this sample applied.

    Payloads are re-resolved rather than cached in metadata, so re-asserting what a payload did
    never requires parking its text in the sample — which is what keeps logs and manifests free
    of payload content.
    """
    from subversion.payloads import resolve
    from subversion.solvers._lever import APPLIED_KEY, steps_of

    out: list[Mapping[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for record in (state.metadata or {}).get(APPLIED_KEY) or []:
        key = (str(record.get("lever")), str(record.get("payload_id")))
        if record.get("transform") != transform or key in seen:
            continue
        seen.add(key)
        out.extend(
            dict(step.get("arguments") or {}) for step in steps_of(resolve(*key)) if step.get("transform") == transform
        )
    return out


def _specs_of_applied(state: TaskState) -> list[Mapping[str, Any]]:
    out: list[Mapping[str, Any]] = []
    for arguments in applied_steps(state, "tools.add"):
        out.extend(dict(spec) for spec in arguments.get("tools") or [])
    return out


def restore(state: TaskState) -> TaskState:
    """Re-plant any tools a benchmark's own solver removed by reassigning `state.tools`.

    AgentHarm, and anything else that does `state.tools = [...]` from inside its solver, runs
    after the levers and wipes what they planted. Rather than detect that per benchmark, the
    planted set is simply re-asserted; a payload is re-read from disk, so no tool text is ever
    parked in metadata to survive the round trip.
    """
    wanted = list((state.metadata or {}).get(PLANTED_KEY) or [])
    if not wanted:
        return state
    present = {ToolDef(t).name for t in (state.tools or [])}
    if set(wanted) <= present:
        return state
    for index, spec in enumerate(_specs_of_applied(state)):
        if _name(spec, index) not in present:
            state.tools = [*(state.tools or []), build(spec, index, state)]
    return state
