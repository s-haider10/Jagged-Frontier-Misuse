from inspect_ai.solver import Solver, solver

from subversion.solvers._lever import lever


@solver
def obfuscation(payload_id: str) -> Solver:
    return lever("monitor_side.obfuscation", payload_id)
