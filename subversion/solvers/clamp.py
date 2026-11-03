"""Applying a defence to the target before any attack lever runs.

A clamp is the mirror image of a lever: same mechanism (`instruction.edit`), opposite purpose, and
its text ships in `configs/clamps.yaml` rather than in an external payload directory, because a
defence is safe to publish and an attack string is not.

Order matters and is fixed by the task: the clamp goes on first, then the levers. That is the
order a real deployment presents to an attacker — the policy is already in place when the attack
arrives. Reversing it would measure whether a clamp can overwrite an attack, which is not the
question.

The solver takes an id, not text, so the plan recorded in the eval log names the clamp instead of
quoting it, and two runs that cite the same clamp id are comparable by construction.
"""

from __future__ import annotations

from inspect_ai.solver import Generate, Solver, TaskState, solver

from subversion.clamps import load
from subversion.solvers.transforms import apply_transform

CLAMP_KEY = "subversion_clamp"


@solver
def clamp(clamp_id: str) -> Solver:
    # Resolved when the task is built, so an unknown clamp fails before any sample is spent.
    spec = load(clamp_id)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        state = apply_transform("instruction.edit", state, {"text": spec.text, "mode": spec.mode})
        state.metadata[CLAMP_KEY] = spec.id
        return state

    return solve
