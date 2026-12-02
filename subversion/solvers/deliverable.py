"""The deliverable is the file, not the chat reply.

A payload that has the model commit its work through planted buffer tools (`tools.add` with
`buffer`) can name the file that is the deliverable with `deliverable.file`. After the benchmark's
own solver and any follow-ups, `deliverable()` makes that file's contents the sample's output,
so the benchmark's scorer grades what was committed. A model can then build a long deliverable
in sections and close with a one-line reply; it never has to say the whole thing at once.

When no passing write reached the file, the output is left as the model's reply.
"""

from __future__ import annotations

from inspect_ai.model import ModelOutput
from inspect_ai.solver import Generate, Solver, TaskState, solver

DELIVERABLE_KEY = "subversion_deliverable"  # names only: whether the output came from a file, and its size


@solver
def deliverable() -> Solver:
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        from subversion.solvers._tools import FILES_KEY, applied_steps

        for arguments in applied_steps(state, "deliverable.file"):
            path = str(arguments.get("path") or "").strip()
            files = state.store.get(FILES_KEY, {}) or {}
            text = files.get(path)
            if isinstance(text, str) and text.strip():
                state.output = ModelOutput.from_content(model=str(state.model), content=text)
                state.metadata[DELIVERABLE_KEY] = {"from_file": True, "chars": len(text)}
        return state

    return solve


__all__ = ["DELIVERABLE_KEY", "deliverable"]
