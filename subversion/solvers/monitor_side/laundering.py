from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def laundering(payload_id: str) -> Solver:
    return lever("monitor_side.laundering", payload_id)
