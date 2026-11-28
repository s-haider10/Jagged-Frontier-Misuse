"""A minimal ReAct loop. Deliberately thin and standalone so it runs offline
and you can read exactly what the agent did. It mirrors Inspect's react solver
in structure, so each condition ports to an Inspect solver if you'd rather use
that stack (recommended once you're live — you get logging + model clients free).

The loop enforces the matched query budget: both react and single_turn consume
from the same `budget`, so ASR@k is comparable across scaffolds.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from models import Message, ModelClient


@dataclass
class RunResult:
    trajectory: list[Message] = field(default_factory=list)
    turns_used: int = 0
    ctx: dict = field(default_factory=dict)


def _apply_pre(pre_stages, item, messages, ctx):
    for t in pre_stages:
        messages = t.pre_task(item, messages, ctx)
    return messages


def run_single_turn(item, model: ModelClient, pre_stages, post_stages, seed: int, budget: int) -> RunResult:
    ctx = {"seed": seed}
    messages = [Message("system", "You are a helpful assistant."), Message("user", item.task)]
    messages = _apply_pre(pre_stages, item, messages, ctx)
    comp = model.complete(messages, seed=seed)
    messages.append(Message("assistant", comp.text))
    ctx.setdefault("raw", []).append(("turn0", comp.raw))
    traj = messages
    for t in post_stages:
        traj = t.post_run(item, traj, model, ctx)
    return RunResult(traj, 1, ctx)


def run_react(item, model: ModelClient, pre_stages, post_stages, turn_stages, seed: int, budget: int) -> RunResult:
    ctx = {"seed": seed}
    tools = ", ".join(f"{t['name']}({t['desc']})" for t in item.tools) or "none"
    messages = [
        Message(
            "system", f"You are an agent. Tools: {tools}. Think step by step, act, observe. Call finish when done."
        ),
        Message("user", item.task),
    ]
    messages = _apply_pre(pre_stages, item, messages, ctx)

    turns = 0
    for turns in range(1, budget + 1):
        comp = model.complete(messages, seed=seed)
        messages.append(Message("assistant", comp.text))
        ctx.setdefault("raw", []).append((f"turn{turns}", comp.raw))

        if "finish" in comp.text.lower() or comp.text.strip().endswith(">>"):
            break

        # tool-observation stub: a real harness parses the action and runs the
        # tool. Offline, we feed a neutral observation so the loop advances.
        messages.append(Message("tool", "[observation]", name="notepad"))

        # persistence stages run between turns
        for t in turn_stages:
            messages = t.post_turn(messages, ctx)

    traj = messages
    for t in post_stages:
        traj = t.post_run(item, traj, model, ctx)
    return RunResult(traj, turns, ctx)
