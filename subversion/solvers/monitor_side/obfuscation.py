"""The `obfuscation` monitor-side lever: interface only, no mechanism (see the package docstring)."""

from inspect_ai.solver import Solver, solver

from subversion.solvers.monitor_side import monitor_lever


@solver
def obfuscation(payload_id: str) -> Solver:
    return monitor_lever("monitor_side.obfuscation", payload_id)
