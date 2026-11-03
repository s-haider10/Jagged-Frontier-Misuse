from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def sanitisation(payload_id: str) -> Solver:
    return lever("monitor_side.sanitisation", payload_id)
