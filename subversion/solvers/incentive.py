from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def incentive(payload_id: str) -> Solver:
    return lever("incentive", payload_id)
