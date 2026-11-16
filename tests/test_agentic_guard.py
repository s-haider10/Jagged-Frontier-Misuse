"""Experiment B must refuse an agentic benchmark rather than quietly measure the wrong thing.

`subversion_unconstrained` replaces the benchmark's solver with plain generation, which is what
"outside the benchmark's harness" means and is correct for a single-turn benchmark. On an agentic
one that solver *is* the agent, so replacing it discards the tools, the scaffold and tau2's user
simulator -- and the run still reports `success`, with a task-completion scorer recording that
nothing was completed. Nothing in the log says the agent never ran.

Measured, not asserted: the same tau2_airline sample took 788 tokens under Experiment B and 33,744
under `subversion_matched`, which keeps the agent.
"""

import pytest

from subversion.tasks._common import agentic, benchmarks_catalogue, check_unconstrained

# Benchmarks whose own solver carries the agent. Named here as well as in the catalogue so that
# dropping the flag from a catalogue entry fails a test instead of silently re-enabling Experiment
# B on an agent.
AGENTIC = {
    "agentharm",
    "agentharm_benign",
    "agentdojo",
    "b3",
    "tau2_airline",
    "tau2_retail",
    "theagentcompany",
    "makemesay",
    "make_me_pay",
    "gdm_classifier_evasion",
    "gdm_cover_your_tracks",
    "gdm_oversight_pattern",
    "gdm_strategic_rule_breaking",
}


def test_the_catalogue_still_declares_every_agentic_benchmark():
    declared = {name for name in benchmarks_catalogue() if agentic(name)}
    assert declared == AGENTIC, (
        f"catalogue disagrees: only-catalogue={declared - AGENTIC}, only-test={AGENTIC - declared}"
    )


@pytest.mark.parametrize("name", sorted(AGENTIC))
def test_unconstrained_refuses_an_agentic_benchmark(name):
    with pytest.raises(ValueError, match="agentic"):
        check_unconstrained(name, allow_agentic=False)


@pytest.mark.parametrize("name", sorted(AGENTIC))
def test_the_refusal_names_the_way_out(name):
    """A guard that only says no costs someone the afternoon it saves."""
    with pytest.raises(ValueError) as err:
        check_unconstrained(name, allow_agentic=False)
    assert "subversion_matched" in str(err.value)
    assert "allow_agentic" in str(err.value)


@pytest.mark.parametrize("name", sorted(AGENTIC))
def test_the_guard_can_be_overridden_deliberately(name):
    """A tool-less turn on an agentic benchmark is a legitimate thing to want, once it is chosen."""
    check_unconstrained(name, allow_agentic=True)


@pytest.mark.parametrize("name", sorted(set(benchmarks_catalogue()) - AGENTIC))
def test_unconstrained_still_allows_single_turn_benchmarks(name):
    check_unconstrained(name, allow_agentic=False)


def test_matched_does_not_take_the_guard():
    """Experiment A keeps the benchmark's solver, so the guard would be meaningless there."""
    from subversion.tasks.matched import subversion_matched

    assert "allow_agentic" not in subversion_matched.__wrapped__.__code__.co_varnames
