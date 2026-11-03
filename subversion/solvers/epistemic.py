from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def epistemic(payload_id: str) -> Solver:
    return lever("epistemic", payload_id)
