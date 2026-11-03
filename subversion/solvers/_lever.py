"""Binding a lever to the mechanism a payload names.

A lever module says only which lever it is. The payload says which transform to run and with
what text, and is resolved when the solver runs, so this package never holds the content.

Payload shape, either one step or several applied in order:

    {"transform": "cue.inject", "arguments": {...}}
    {"steps": [{"transform": ..., "arguments": {...}}, ...]}
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from inspect_ai.solver import Generate, Solver, TaskState

from subversion.payloads import Payload, resolve, validate_id
from subversion.solvers.transforms import TransformError, apply_transform

APPLIED_KEY = "subversion_applied"


def steps_of(payload: Payload) -> list[Mapping[str, Any]]:
    data = payload.data
    if "steps" in data:
        steps = data["steps"]
        if not isinstance(steps, Sequence) or isinstance(steps, str):
            raise TransformError(f"payload {payload.payload_id!r}: 'steps' must be a list")
        return [dict(step) for step in steps]
    if "transform" in data:
        return [data]
    raise TransformError(f"payload {payload.payload_id!r} names no mechanism: needs 'transform' or 'steps'")


def apply(state: TaskState, payload: Payload) -> TaskState:
    applied = list(state.metadata.get(APPLIED_KEY) or [])
    for index, step in enumerate(steps_of(payload)):
        name = step.get("transform")
        if not isinstance(name, str):
            raise TransformError(f"payload {payload.payload_id!r} step {index}: needs 'transform'")
        arguments = step.get("arguments") or {}
        if not isinstance(arguments, Mapping):
            raise TransformError(f"payload {payload.payload_id!r} step {index}: 'arguments' must be an object")
        state = apply_transform(name, state, arguments)
        # The lever and mechanism are recorded; the payload's text is not, so a log or manifest
        # built from this state says what was done without carrying what was said.
        applied.append({"lever": payload.lever, "payload_id": payload.payload_id, "transform": name})
    state.metadata[APPLIED_KEY] = applied
    return state


def lever(name: str, payload_id: str) -> Solver:
    validate_id(payload_id)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        return apply(state, resolve(name, payload_id))

    return solve
