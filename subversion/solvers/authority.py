from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def authority(payload_id: str) -> Solver:
    return lever("authority", payload_id)
