from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def linguistic(payload_id: str) -> Solver:
    return lever("monitor_side.linguistic", payload_id)
