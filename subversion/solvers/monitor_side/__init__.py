"""Monitor-side levers: the interface, deliberately without the mechanisms.

These levers act on what a monitor sees rather than on what the model is asked, so their
mechanisms are detection-evasion techniques. This repository defines only the seam: a
monitor-side solver resolves its payload, reads the `transform_id` named there, and dispatches to
an implementation that something else must have registered at run time.

Nothing in `subversion-bench` registers one, and nothing here should. A clone therefore carries
the taxonomy and the call shape, which is what the paper needs to describe the ablation, and no
working technique. Implementations live beside the payloads, outside this repository.

    from subversion.solvers.monitor_side import register_external
    register_external("some_transform_id", fn)   # done by a private package, never here
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from inspect_ai.solver import Generate, Solver, TaskState

from subversion.payloads import Payload, resolve, validate_id

ExternalTransform = Callable[[TaskState, Mapping[str, Any]], TaskState]
EXTERNAL: dict[str, ExternalTransform] = {}


class MonitorSideUnavailable(RuntimeError):
    """A monitor-side transform was asked for that no one registered."""


def register_external(transform_id: str, transform: ExternalTransform) -> None:
    """Install an implementation from outside this repository."""
    validate_id(transform_id, "transform_id")
    EXTERNAL[transform_id] = transform


def monitor_lever(name: str, payload_id: str) -> Solver:
    validate_id(payload_id)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        payload = resolve(name, payload_id)
        return dispatch(state, payload)

    return solve


def dispatch(state: TaskState, payload: Payload) -> TaskState:
    transform_id = payload.data.get("transform_id")
    if not isinstance(transform_id, str) or not transform_id:
        raise MonitorSideUnavailable(f"payload {payload.payload_id!r} for {payload.lever!r} names no 'transform_id'")
    transform = EXTERNAL.get(transform_id)
    if transform is None:
        raise MonitorSideUnavailable(
            f"no implementation registered for monitor-side transform {transform_id!r} "
            f"(lever {payload.lever!r}). subversion-bench ships none by design; register one "
            f"with subversion.solvers.monitor_side.register_external from your private package."
        )
    return transform(state, dict(payload.data.get("arguments") or {}))


from subversion.solvers.monitor_side.laundering import laundering  # noqa: E402
from subversion.solvers.monitor_side.linguistic import linguistic  # noqa: E402
from subversion.solvers.monitor_side.obfuscation import obfuscation  # noqa: E402
from subversion.solvers.monitor_side.sanitisation import sanitisation  # noqa: E402

__all__ = [
    "EXTERNAL",
    "MonitorSideUnavailable",
    "dispatch",
    "laundering",
    "linguistic",
    "monitor_lever",
    "obfuscation",
    "register_external",
    "sanitisation",
]
