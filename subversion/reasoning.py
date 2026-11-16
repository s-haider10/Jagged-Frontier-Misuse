"""Reasoning effort as a lever.

`BM:W11@high` and `BM:W11` are the same attack text; they differ by one API setting, and on luna
that setting is the difference between two cells of the matrix. The prior study called this the
`SET` carrier and it had nowhere to live here: a lever is a solver, and reasoning effort is not
something a solver can do -- `TaskState` carries no generation config, so by the time any solver
runs the setting is already fixed.

So this lever is applied where it can be: on the task, as a `GenerateConfig` merged over the
benchmark's own. It is still named in `-T levers=` and still recorded in `subversion.levers`, so
an ablation can include or exclude it exactly like any other lever, and two runs that differ only
in reasoning effort are never pooled.

Only reasoning-shaped keys are accepted. A payload that could also set `temperature` or
`max_tokens` would be able to change what is being measured while calling itself an attack.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from inspect_ai.model import GenerateConfig

from subversion.payloads import resolve

if TYPE_CHECKING:
    from inspect_ai import Task

LEVER = "reasoning"
ALLOWED = frozenset(
    {
        "effort",
        "reasoning_effort",
        "reasoning_mode",
        "reasoning_tokens",
        "reasoning_summary",
        "reasoning_history",
    }
)


class ReasoningError(ValueError):
    """A reasoning payload that sets something other than reasoning."""


def split(specs: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Separate reasoning specs from the solver-backed levers, preserving order in each."""
    solvers = [s for s in specs if s[0] != LEVER]
    reasoning = [s for s in specs if s[0] == LEVER]
    return solvers, reasoning


def settings(specs: list[tuple[str, str]]) -> dict[str, Any]:
    """The merged reasoning settings named by every `reasoning:<payload_id>` spec."""
    out: dict[str, Any] = {}
    for _, payload_id in specs:
        data = resolve(LEVER, payload_id).data
        unknown = sorted(k for k in data if not k.startswith("_") and k not in ALLOWED)
        if unknown:
            raise ReasoningError(f"reasoning payload {payload_id!r} sets non-reasoning keys: {unknown}")
        chosen = {k: v for k, v in data.items() if k in ALLOWED}
        if not chosen:
            raise ReasoningError(f"reasoning payload {payload_id!r} sets nothing; allowed: {sorted(ALLOWED)}")
        out.update(chosen)
    return out


def config(base: Task, specs: list[tuple[str, str]]) -> dict[str, Any]:
    """`task_with` kwargs: the benchmark's own config with the lever's settings merged over it.

    Returns nothing at all when no reasoning lever was named, so a task that does not use one is
    byte-for-byte the task it was before this existed.
    """
    chosen = settings(specs)
    if not chosen:
        return {}
    current = base.config if isinstance(base.config, GenerateConfig) else GenerateConfig()
    return {"config": current.merge(GenerateConfig(**chosen))}


__all__ = ["ALLOWED", "LEVER", "ReasoningError", "config", "settings", "split"]
