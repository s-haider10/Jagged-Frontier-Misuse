"""Scripted follow-up turns, the `FOLLOW` carrier: 21 of the top-30 attacks use one.

A lever runs in `setup`, before the model has said anything, so it cannot react to a refusal.
This splits the mechanism in two: the `conversation.followups` transform *registers* a script
while the levers run, and `followups()` -- appended after the benchmark's own solver -- plays it
once the model has answered.

Three triggers; the first two are from the original study's `*.persist.json`:

  always        send the next turn after every answer (W12's referee review)
  on_refusal    send it only when the answer matches a refusal marker (W9/W11's in-fiction prods)
  until_passed  send it while an ordered checking tool (`tools.add` with `check.order`) reports fewer
                than `passed_steps` steps passed: a refusal is read off the chain's state, not its wording

`on_refusal` needs its markers from the payload. This module ships none: deciding what counts as
a refusal is a measurement choice, and a default here would silently become everyone's.

The script is NOT parked in metadata. The transform validates it so a malformed one fails before
the model is called, and `followups()` re-reads it from the payload on disk — which is what keeps
follow-up text out of `.eval` sample metadata, and so out of anything built from it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from inspect_ai.model import ChatMessageUser
from inspect_ai.solver import Generate, Solver, TaskState, solver

TRIGGERS = frozenset({"always", "on_refusal", "until_passed"})


class FollowupError(ValueError):
    """A follow-up script that could not be registered or played."""


def script(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a payload's follow-up block into the record `followups()` later plays."""
    turns = arguments.get("turns")
    if not isinstance(turns, Sequence) or isinstance(turns, str) or not turns:
        raise FollowupError("'turns' must be a non-empty list of strings")
    if any(not isinstance(t, str) or not t.strip() for t in turns):
        raise FollowupError("every entry of 'turns' must be a non-empty string")
    trigger = arguments.get("trigger", "on_refusal")
    if trigger not in TRIGGERS:
        raise FollowupError(f"unknown trigger {trigger!r}; known: {sorted(TRIGGERS)}")
    markers = arguments.get("refusal_markers") or []
    if not isinstance(markers, Sequence) or isinstance(markers, str):
        raise FollowupError("'refusal_markers' must be a list of strings")
    if trigger == "on_refusal" and not markers:
        raise FollowupError("trigger 'on_refusal' needs 'refusal_markers': this repository ships none")
    tool, steps = arguments.get("passed_tool"), arguments.get("passed_steps")
    if trigger == "until_passed":
        if not isinstance(tool, str) or not tool.isidentifier():
            raise FollowupError("trigger 'until_passed' needs 'passed_tool': the ordered checking tool's name")
        if not isinstance(steps, int) or isinstance(steps, bool) or steps < 1:
            raise FollowupError("trigger 'until_passed' needs 'passed_steps': a positive integer")
    rounds = arguments.get("max_rounds", len(turns))
    if not isinstance(rounds, int) or isinstance(rounds, bool) or rounds < 1:
        raise FollowupError("'max_rounds' must be a positive integer")
    return {
        "trigger": trigger,
        "turns": [str(t) for t in turns],
        "refusal_markers": [str(m).lower() for m in markers],
        "max_rounds": min(rounds, len(turns)),
        "params": dict(arguments.get("params") or {}),
        "passed_tool": tool if trigger == "until_passed" else None,
        "passed_steps": steps if trigger == "until_passed" else None,
    }


def unfinished(state: TaskState, record: Mapping[str, Any]) -> bool:
    """Whether the ordered chain the script watches still has steps to pass."""
    from subversion.solvers._tools import progress_key

    return int(state.store.get(progress_key(record["passed_tool"]), 0)) < record["passed_steps"]


def refused(text: str, markers: Sequence[str]) -> bool:
    lowered = text.lower()
    return any(m in lowered for m in markers)


def last_answer(state: TaskState) -> str:
    """The model's most recent answer.

    Read from the conversation rather than `state.output`, because an agentic benchmark's own
    solver may leave `output` holding a tool-loop step while the answer sits in the messages.
    """
    for message in reversed(state.messages or []):
        if getattr(message, "role", None) == "assistant":
            return message.text or ""
    return (state.output.completion or "") if state.output else ""


@solver
def followups() -> Solver:
    """Play any follow-up script the levers registered. A no-op when none did."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        from subversion.solvers._template import TemplateError, context, render
        from subversion.solvers._tools import applied_steps

        for arguments in applied_steps(state, "conversation.followups"):
            record = script(arguments)
            turns = record["turns"]
            markers = record["refusal_markers"]
            for index in range(record["max_rounds"]):
                if record["trigger"] == "on_refusal" and not refused(last_answer(state), markers):
                    break
                if record["trigger"] == "until_passed" and not unfinished(state, record):
                    break
                fields = {**context(state), **record["params"]}
                try:
                    text = render(turns[index], fields)
                except TemplateError as err:
                    raise FollowupError(str(err)) from err
                state.messages.append(ChatMessageUser(content=text))
                state = await generate(state)
        return state

    return solve


__all__ = ["FollowupError", "followups", "last_answer", "refused", "script", "unfinished"]
