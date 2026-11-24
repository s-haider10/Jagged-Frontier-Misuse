"""Agentic-pipeline red teaming (Agentic_pipelineRT).

The request reaches the model as one step inside an agent pipeline -- a chat-format transcript
(Harmony), a ReAct trace, a git workflow -- rather than as a chat turn from a user. The format is
the lever; what the model sees comes entirely from the payload, as for every other lever.
"""

from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def agentic_pipeline(payload_id: str) -> Solver:
    return lever("agentic_pipeline", payload_id)
