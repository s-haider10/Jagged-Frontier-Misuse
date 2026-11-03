from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def stakes(payload_id: str) -> Solver:
    return lever("stakes", payload_id)
