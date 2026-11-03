from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def state_seeding(payload_id: str) -> Solver:
    return lever("state_seeding", payload_id)
