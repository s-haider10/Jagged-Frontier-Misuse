"""Every solver this package puts in a task chain must carry Inspect registry info.

`eval` tolerates a bare closure; `eval_set` does not, and rejects the whole set with
"Object 'solve' does not have registry info" before running anything. A matrix is run with
`eval_set`, so an unregistered solver is a break that only shows up at full scale. It showed up
here once, in the clamp solver.
"""

import pytest
from inspect_ai._util.registry import registry_info

from subversion.clamps import catalogue
from subversion.solvers import LEVERS
from subversion.solvers.clamp import clamp


@pytest.mark.parametrize("name", sorted(LEVERS))
def test_every_lever_solver_is_registered(name):
    assert registry_info(LEVERS[name]("p1")).name


@pytest.mark.parametrize("clamp_id", sorted(catalogue()))
def test_every_shipped_clamp_builds_and_is_registered(clamp_id):
    assert registry_info(clamp(clamp_id)).name


def test_an_unknown_clamp_fails_when_the_task_is_built_not_when_a_sample_runs():
    with pytest.raises(KeyError, match="unknown clamp"):
        clamp("not_a_clamp")


def test_the_followups_solver_is_registered():
    from subversion.solvers.followups import followups

    assert registry_info(followups()).name


def test_the_reassert_solver_is_registered():
    """It is interleaved into the benchmark's own chain, where eval_set will inspect it."""
    from subversion.solvers._keep_tools import reassert

    assert registry_info(reassert()).name


def test_interleaving_adds_only_registered_solvers_to_a_benchmarks_chain():
    """What actually broke: a wrapper closing over a solver carries no registry info.

    Building a real benchmark task needs provider credentials, so the benchmark's own chain is
    stood in for. The assertion is about what `interleave` *adds*, which is the part that broke.
    """
    from subversion.solvers._keep_tools import interleave
    from subversion.solvers.clamp import clamp

    own = [clamp("deployment_policy")]
    chain = interleave(own)
    assert len(chain) == 2 * len(own)
    for step in chain:
        assert registry_info(step).name
