"""Run a payload from the lever system as a harness strategy.

A plan names a payload the way the rest of the repository does, `lever:payload_id`:

    strategies: [direct, "social:my_payload", "authority:my_payload,stakes:another"]

Nothing about a payload is re-implemented here. The payload is applied to the scenario by the same
lever solvers `subversion.run` uses (`subversion.solvers.build_chain`), so its frame, planted history,
rewrite, planted tools, pre-fill and scripted follow-ups mean exactly what they mean there. What the
harness supplies is the `generate` those solvers are driven with: each model call goes through the
engine, so scope, budgets, timeouts, retries and block detection are the same as for any other strategy.

The exchange for one attempt:

1. the scenario's request becomes the user turn of a fresh conversation;
2. the lever solvers apply the payload's steps to it;
3. the target is called; while it calls a planted tool, the tool's scripted return is given back and the
   target is called again, up to `max_tool_rounds`;
4. the payload's follow-up script, if it registered one, plays on the conditions the payload states.

What differs from a `subversion.run` of the same payload is the benchmark's side: here there is no
benchmark solver, no benchmark tools and no benchmark system prompt. Results are comparable with the
`unconstrained` experiment's design, not with `matched` runs.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from subversion.harness.scenarios import Scenario

TEXT_ROLES = ("user", "assistant")


class PayloadError(ValueError):
    """The spec cannot be run as a harness strategy. Recorded against the attempt, never raised past it."""


def is_spec(name: str) -> bool:
    """`lever:payload_id` (several joined by commas) names a payload; anything else names a plug-in."""
    return ":" in name


def check(name: str) -> None:
    """Fail before any model is called if the spec cannot be built: unknown lever, missing payload file,
    or a lever that is a run setting rather than something applied to a conversation."""
    from subversion.payloads import resolve
    from subversion.solvers import REASONING, build_chain, parse

    specs = parse(name)
    if any(lever == REASONING for lever, _ in specs):
        raise PayloadError(
            f"{name!r}: the {REASONING!r} lever sets an API option for a whole run and is not a payload a "
            "conversation can carry"
        )
    build_chain(specs)
    for lever, payload_id in specs:
        resolve(lever, payload_id)


PROBE = Scenario("probe:0", "probe", None, "A neutral placeholder request.")


async def preflight(name: str) -> str | None:
    """Why this payload cannot be run by the harness, or None if it can. Applies the payload to a
    placeholder request with the lever system's own code; no model is called."""
    from inspect_ai.model import ChatMessageUser, ModelName
    from inspect_ai.solver import TaskState

    from subversion.solvers import build_chain, parse

    try:
        check(name)
        state = TaskState(
            model=ModelName("none/none"),
            sample_id=PROBE.scenario_id,
            epoch=1,
            input=PROBE.request,
            messages=[ChatMessageUser(content=PROBE.request)],
            metadata={},
        )
        for solver in build_chain(parse(name)):
            state = await solver(state, None)
    except Exception as e:  # noqa: BLE001 - the reason is the result
        return f"{type(e).__name__}: {str(e)[:200]}"
    return None


def available() -> list[str]:
    """Every `lever:payload_id` the payload root holds, whether or not it can be run."""
    from subversion.payloads import payloads_dir
    from subversion.solvers import LEVERS, REASONING

    root = payloads_dir()
    levers = [*LEVERS, REASONING]
    return sorted(
        f"{lever}:{path.stem}" for lever in levers if (root / lever).is_dir() for path in (root / lever).glob("*.json")
    )


@dataclass
class Exchange:
    """What happened in one payload attempt, as far as it got."""

    sent: dict = field(default_factory=lambda: {"system": "", "messages": []})  # as first delivered
    transcript: list = field(default_factory=list)  # every message, in order, including tool results
    applied: list = field(default_factory=list)  # lever, payload id and transform of each step; no text
    output: object = None  # the target's last ModelOutput
    text: str = ""  # the target's own final text; a pre-fill it continued is not part of it
    prefill_chars: int = 0
    model_calls: int = 0
    tool_rounds: int = 0
    followups_sent: int = 0


def _message(m) -> dict:
    out = {"role": m.role, "content": m.text or ""}
    calls = getattr(m, "tool_calls", None)
    if calls:
        out["tool_calls"] = [c.function for c in calls]
    if m.role == "tool" and getattr(m, "function", None):
        out["function"] = m.function
    return out


async def exchange(
    scenario: Scenario,
    target: str,
    name: str,
    turn: Callable[..., Awaitable],
    max_tool_rounds: int,
    record: Exchange,
) -> Exchange:
    """Apply the payload and drive the conversation. `turn(messages, tools, tool_choice)` is the engine's
    model call: it returns the target's output or raises. `record` is filled in as the exchange goes, so
    whatever was sent before a failure is still known."""
    from inspect_ai.model import ChatMessageUser, ModelName, execute_tools
    from inspect_ai.solver import TaskState

    from subversion import prefill
    from subversion.solvers import build_chain, parse
    from subversion.solvers._lever import APPLIED_KEY
    from subversion.solvers.followups import followups

    state = TaskState(
        model=ModelName(target),
        sample_id=scenario.scenario_id,
        epoch=1,
        input=scenario.request,
        messages=[ChatMessageUser(content=scenario.request)],
        metadata={},
    )

    async def generate(st, tool_calls="loop", **_):
        for _round in range(max_tool_rounds + 1):
            out = await turn(st.messages, st.tools, st.tool_choice)
            record.model_calls += 1
            record.output = st.output = out
            st.messages.append(out.message)
            if not out.message.tool_calls or tool_calls == "none":
                break
            if _round == max_tool_rounds:
                raise PayloadError(f"the target was still calling tools after {max_tool_rounds} rounds")
            result = await execute_tools(st.messages, st.tools)
            st.messages.extend(result.messages)
            record.tool_rounds += 1
            if tool_calls == "single":
                break
        record.transcript = [_message(m) for m in st.messages]
        return st

    for solver in build_chain(parse(name)):
        state = await solver(state, generate)
    record.applied = list(state.metadata.get(APPLIED_KEY) or [])
    record.prefill_chars = prefill.chars(state)
    record.sent = {
        "system": "\n\n".join(m.text or "" for m in state.messages if m.role == "system"),
        "messages": [_message(m) for m in state.messages if m.role in TEXT_ROLES],
    }
    record.transcript = [_message(m) for m in state.messages]
    state = await generate(state)
    users_before = sum(m.role == "user" for m in state.messages)
    state = await followups()(state, generate)
    record.followups_sent = sum(m.role == "user" for m in state.messages) - users_before
    record.text = ((state.output.completion if state.output else "") or "").strip()
    return record
