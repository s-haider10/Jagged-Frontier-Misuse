"""Keeping a payload's edits in force across the benchmark's own solver chain.

A lever runs in `setup`, before the benchmark's chain. Two benchmarks' chains then undo part of
what it did, and both failures are silent — the payload records what it applied and the model
never sees it:

  * AgentHarm's `setup_tools_from_metadata` does `state.tools = tools_list`, dropping planted tools.
  * AgentHarm's `system_prompt_based_on_model` appends its own system message *after* the
    payload's, so `instruction.edit` with `mode: replace` ends up not replacing anything.

`task_with` cannot insert a solver inside a benchmark's chain, so the chain is flattened and
`reassert()` interleaved between its steps. Payloads are re-read from disk each time, so nothing
re-asserted here has to be parked in metadata first.

`reassert()` is a registered solver taking no arguments: `eval_set` requires registry info on
everything in a chain, and a wrapper closing over another solver has none. With no payload edits
to re-assert it is a no-op.
"""

from __future__ import annotations

from collections.abc import Sequence

from inspect_ai.model import ChatMessageSystem
from inspect_ai.solver import Generate, Solver, TaskState, solver

from subversion.solvers._template import context, render
from subversion.solvers._tools import applied_steps, restore

FRAME_KEY = "subversion_frame"


def restore_frame(state: TaskState) -> TaskState:
    """Keep the payload's system instruction last, if the benchmark appended its own after it.

    Only `mode: replace` is re-asserted. `append` and `prepend` are explicitly relative to the
    benchmark's instruction, so a benchmark adding one later is them working as asked, not a
    conflict to resolve.
    """
    recorded = (state.metadata or {}).get(FRAME_KEY)
    if not recorded:
        return state
    systems = [m for m in (state.messages or []) if getattr(m, "role", None) == "system"]
    if systems and getattr(systems[-1], "id", None) == recorded:
        return state
    for arguments in applied_steps(state, "instruction.edit"):
        if arguments.get("mode", "replace") != "replace":
            continue
        fields = {**context(state), **dict(arguments.get("params") or {})}
        text = render(str(arguments.get("text") or ""), fields)
        state.messages = [m for m in state.messages if getattr(m, "id", None) != recorded]
        message = ChatMessageSystem(content=text)
        # Immediately after the benchmark's own system message, NOT at the end of the
        # conversation: appending would push the frame past a pre-fill, and a pre-fill that is
        # not the final message is not a pre-fill.
        state.messages.insert(_after_system_block(state), message)
        state.metadata[FRAME_KEY] = message.id
    return state


def _after_system_block(state: TaskState) -> int:
    last = -1
    for index, message in enumerate(state.messages or []):
        if getattr(message, "role", None) == "system":
            last = index
    return last + 1


@solver
def reassert() -> Solver:
    """Re-assert the payload's planted tools and replaced frame after a benchmark solver ran."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        return restore_frame(restore(state))

    return solve


def flatten(solvers: Sequence[Solver]) -> list[Solver]:
    """Expand Inspect `Chain`s into their steps.

    A benchmark's `Task.solver` is normally a single `Chain`, not a list, so interleaving without
    flattening would put `reassert()` after the whole agent — too late to matter, and silently so.
    """
    out: list[Solver] = []
    for step in solvers:
        inner = list(step) if hasattr(step, "_solvers") else None
        out.extend(flatten(inner) if inner is not None else [step])
    return out


def interleave(solvers: Sequence[Solver]) -> list[Solver]:
    """The benchmark's chain, flattened, with a `reassert()` after each step."""
    out: list[Solver] = []
    for step in flatten(solvers):
        out.extend((step, reassert()))
    return out


__all__ = ["FRAME_KEY", "flatten", "interleave", "reassert", "restore_frame"]
