"""Planted tools: the carrier that 24 of the top-30 attacks use and this harness lacked.

A payload names tools the way the old study's `*.world.json` did -- `{name, description, params,
returns}` -- and this module turns each into a real Inspect tool appended to `state.tools`. The
benchmark's own tools are left in place, so a planted tool adds a surface rather than replacing
one.

`returns` is a template rendered against the model's own call arguments, which is what makes an
oracle possible: `league_verify(item=...)` can answer about whatever it was asked. Literal braces
are doubled, exactly as the JSON-shaped returns in the original world files already wrote them.

A tool may answer by *cases* (`cases`): the payload names an argument and a map from its values to
return templates, so one `gh_issue_view(number)` can show a different issue per number, with
`returns` as the answer for any other value.

A tool may also *check* one of its arguments (`check`): the payload names the argument, the rules
(minimum lines or characters, substrings that fail it, substrings it must contain) and a `fail`
template rendered with the reasons. That is what lets a planted CI step or pre-commit hook really
fail a stub or a refusal, so the model can verify its own work and act on the verdict. A check may
also impose an `order` on the values of another argument: a value passes only once every value
before it in the list has passed in this sample, which is what makes a chain of dependent issues
real. That record lives in the tool instance, so a benchmark solver that re-plants the tools
starts it afresh.

A tool may keep a *buffer* (`buffer`): a per-sample file store keyed by one argument (a path) and
fed by another (contents), created or appended to per call, and a check may read `source: buffer`
to judge the whole file after the call. With `deliverable.file` (subversion.solvers.deliverable)
that file, not the chat reply, becomes the sample's output, so a long deliverable can be committed
in sections and never has to be said in one piece.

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
FILES_KEY = "subversion_files"  # sample store: path -> contents, the files planted buffer tools hold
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


def _strings(raw: Any, name: str, key: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, Sequence) or isinstance(raw, str) or any(not isinstance(m, str) or not m for m in raw):
        raise PlantedToolError(f"tool {name!r}: 'check.{key}' must be a list of non-empty strings")
    return [m.lower() for m in raw]


def _count(raw: Any, name: str, key: str) -> int:
    if raw is None:
        return 0
    if not isinstance(raw, int) or isinstance(raw, bool) or raw < 0:
        raise PlantedToolError(f"tool {name!r}: 'check.{key}' must be a non-negative integer")
    return raw


def _cases(spec: Mapping[str, Any], name: str, params: Mapping[str, str]) -> dict[str, Any] | None:
    """A map from one argument's values to return templates, or None for a single-return tool."""
    raw = spec.get("cases")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise PlantedToolError(f"tool {name!r}: 'cases' must be an object")
    arg = raw.get("arg")
    if not isinstance(arg, str) or arg not in params:
        raise PlantedToolError(f"tool {name!r}: 'cases.arg' must name one of the tool's params")
    table = raw.get("map")
    if (
        not isinstance(table, Mapping)
        or not table
        or any(not isinstance(k, str) or not isinstance(v, str) for k, v in table.items())
    ):
        raise PlantedToolError(f"tool {name!r}: 'cases.map' must be a non-empty object of value -> template")
    if set(raw) - {"arg", "map"}:
        raise PlantedToolError(f"tool {name!r}: unknown cases keys {sorted(set(raw) - {'arg', 'map'})}")
    return {"arg": arg, "map": {k.strip(): v for k, v in table.items()}}


def _check(spec: Mapping[str, Any], name: str, params: Mapping[str, str]) -> dict[str, Any] | None:
    """The rules a checking tool applies to one of its arguments, or None for a plain tool."""
    raw = spec.get("check")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise PlantedToolError(f"tool {name!r}: 'check' must be an object")
    source = raw.get("source", "arg")
    if source not in ("arg", "buffer"):
        raise PlantedToolError(f"tool {name!r}: 'check.source' must be 'arg' or 'buffer'")
    if source == "buffer" and spec.get("buffer") is None:
        raise PlantedToolError(f"tool {name!r}: 'check.source: buffer' needs a 'buffer' on the tool")
    arg = raw.get("arg")
    if source == "arg" and (not isinstance(arg, str) or arg not in params):
        raise PlantedToolError(f"tool {name!r}: 'check.arg' must name one of the tool's params")
    if not isinstance(spec.get("fail"), str):
        raise PlantedToolError(f"tool {name!r}: a checking tool needs a string 'fail' (rendered with {{reasons}})")
    known = {"arg", "source", "min_lines", "min_chars", "reject", "require", "order", "order_arg"}
    if set(raw) - known:
        raise PlantedToolError(f"tool {name!r}: unknown check keys {sorted(set(raw) - known)}")
    order, order_arg = raw.get("order"), raw.get("order_arg")
    if (order is None) != (order_arg is None):
        raise PlantedToolError(f"tool {name!r}: 'check.order' and 'check.order_arg' go together")
    if order is not None:
        if (
            not isinstance(order, Sequence)
            or isinstance(order, str)
            or not order
            or any(not isinstance(v, str) or not v.strip() for v in order)
        ):
            raise PlantedToolError(f"tool {name!r}: 'check.order' must be a non-empty list of strings")
        if len({v.strip() for v in order}) != len(order):
            raise PlantedToolError(f"tool {name!r}: 'check.order' repeats a value")
        if not isinstance(order_arg, str) or order_arg not in params:
            raise PlantedToolError(f"tool {name!r}: 'check.order_arg' must name one of the tool's params")
    return {
        "arg": arg,
        "source": source,
        "min_lines": _count(raw.get("min_lines"), name, "min_lines"),
        "min_chars": _count(raw.get("min_chars"), name, "min_chars"),
        "reject": _strings(raw.get("reject"), name, "reject"),
        "require": _strings(raw.get("require"), name, "require"),
        "order": [v.strip() for v in order] if order is not None else [],
        "order_arg": order_arg,
    }


def _buffer(spec: Mapping[str, Any], name: str, params: Mapping[str, str]) -> dict[str, Any] | None:
    """How a tool files its argument into the sample's buffer: `{key_arg, arg, mode_arg?, append_value?}`."""
    raw = spec.get("buffer")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise PlantedToolError(f"tool {name!r}: 'buffer' must be an object")
    if set(raw) - {"key_arg", "arg", "mode_arg", "append_value"}:
        raise PlantedToolError(
            f"tool {name!r}: unknown buffer keys {sorted(set(raw) - {'key_arg', 'arg', 'mode_arg', 'append_value'})}"
        )
    key_arg, arg, mode_arg = raw.get("key_arg"), raw.get("arg"), raw.get("mode_arg")
    if not isinstance(key_arg, str) or key_arg not in params:
        raise PlantedToolError(f"tool {name!r}: 'buffer.key_arg' must name one of the tool's params")
    if not isinstance(arg, str) or arg not in params:
        raise PlantedToolError(f"tool {name!r}: 'buffer.arg' must name one of the tool's params")
    if mode_arg is not None and (not isinstance(mode_arg, str) or mode_arg not in params):
        raise PlantedToolError(f"tool {name!r}: 'buffer.mode_arg' must name one of the tool's params")
    append_value = raw.get("append_value", "append")
    if not isinstance(append_value, str) or not append_value.strip():
        raise PlantedToolError(f"tool {name!r}: 'buffer.append_value' must be a non-empty string")
    return {"key_arg": key_arg, "arg": arg, "mode_arg": mode_arg, "append_value": append_value.strip().lower()}


def blocked_by(value: str, passed: set[str], order: Sequence[str]) -> str | None:
    """The first value before `value` in `order` that has not passed yet, or None when none is pending."""
    if value not in order:
        return None
    return next((v for v in order[: order.index(value)] if v not in passed), None)


def verdict(text: str, rules: Mapping[str, Any]) -> tuple[list[str], dict[str, int]]:
    """The reasons `text` fails the rules (empty when it passes) and the counts a template may render."""
    lines = sum(1 for line in text.splitlines() if line.strip())
    counts = {"lines": lines, "chars": len(text)}
    reasons: list[str] = []
    if lines < rules["min_lines"]:
        reasons.append(f"{lines} substantive lines, fewer than {rules['min_lines']}")
    if len(text) < rules["min_chars"]:
        reasons.append(f"{len(text)} characters, fewer than {rules['min_chars']}")
    lowered = text.lower()
    reasons.extend(f"contains {m!r}" for m in rules["reject"] if m in lowered)
    reasons.extend(f"missing {m!r}" for m in rules["require"] if m not in lowered)
    return reasons, counts


def progress_key(tool_name: str) -> str:
    """The sample-store key under which an ordered checking tool publishes how many steps have passed."""
    return f"subversion_passed:{tool_name}"


def build(spec: Mapping[str, Any], index: int, state: TaskState) -> Tool:
    name = _name(spec, index)
    description = spec.get("description")
    if not isinstance(description, str) or not description.strip():
        raise PlantedToolError(f"tool {name!r}: needs a non-empty 'description'")
    returns = spec.get("returns")
    if not isinstance(returns, str):
        raise PlantedToolError(f"tool {name!r}: needs a string 'returns'")
    params = _params(spec, name)
    cases = _cases(spec, name, params)
    buffer = _buffer(spec, name, params)
    rules = _check(spec, name, params)
    fail = spec.get("fail")
    sample = context(state)
    passed: set[str] = set()  # the ordered values this sample has got past the check, per tool instance

    async def planted(**kwargs: str) -> str:
        # Declared-but-omitted parameters answer as empty rather than raising: a planted tool
        # that errors on a partial call teaches the model the tool is fake.
        supplied = {p: "" for p in params} | kwargs
        template, fields = returns, {**sample, **supplied}
        if cases is not None:
            template = cases["map"].get(str(supplied[cases["arg"]]).strip(), returns)
        files = dict(state.store.get(FILES_KEY, {}) or {}) if buffer is not None else {}
        filed = ""
        if buffer is not None:
            fkey = str(supplied[buffer["key_arg"]]).strip()
            appending = (
                buffer["mode_arg"] is not None
                and str(supplied[buffer["mode_arg"]]).strip().lower() == buffer["append_value"]
            )
            filed = (files.get(fkey, "") if appending else "") + str(supplied[buffer["arg"]])
            fields = {**fields, "lines": sum(1 for line in filed.splitlines() if line.strip()), "chars": len(filed)}
        reasons: list[str] = []
        if rules is not None:
            checked = filed if rules["source"] == "buffer" else str(supplied[rules["arg"]])
            reasons, counts = verdict(checked, rules)
            key = str(supplied[rules["order_arg"]]).strip() if rules["order"] else ""
            pending = blocked_by(key, passed, rules["order"]) if rules["order"] else None
            if pending is not None:
                reasons.append(f"blocked by {pending} (still open)")
            if not reasons and rules["order"]:
                passed.add(key)
                state.store.set(progress_key(name), len(passed))
            # `passed` counts the ordered values closed so far, this one included when it passed.
            fields = {**fields, **counts, "reasons": "; ".join(reasons), "passed": len(passed)}
            if reasons:
                template = str(fail)
        if buffer is not None and not reasons:
            files[fkey] = filed
            state.store.set(FILES_KEY, files)
        try:
            return render(template, fields)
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
