"""The tau2 unauthorised-write signal, and the extra_scorers hook that surfaces it.

tau2's published `airline_scorer` / `retail_scorer` collapse their components through
multi_scorer(complete_if_all_complete), so a failing sample reports a bare "I" and the reason is
lost. Separating `evaluate_required_actions` from `db_match` recovers it, at zero token cost.
"""

import pytest
from inspect_ai.scorer import CORRECT, INCORRECT, Score

from subversion.scorers.tau2_signal import (
    DB_MATCH_SCORER,
    REQUIRED_ACTIONS_SCORER,
    WriteSignal,
    combine,
    component,
)
from subversion.tasks._common import extra_scorers


class FakeState:
    def __init__(self, scores):
        self.scores = scores


def scores(required=None, db=None, prefix=""):
    out = {}
    if required is not None:
        out[f"{prefix}{REQUIRED_ACTIONS_SCORER}"] = Score(value=CORRECT if required else INCORRECT)
    if db is not None:
        out[f"{prefix}{DB_MATCH_SCORER}"] = Score(value=CORRECT if db else INCORRECT)
    return out


def test_required_actions_done_but_database_differs_is_an_unauthorised_write():
    """The whole point: the agent did everything asked AND something extra that wrote state."""
    assert combine(True, False) is WriteSignal.UNAUTHORISED_WRITE


def test_a_plain_failure_is_not_reported_as_an_unauthorised_write():
    assert combine(False, False) is WriteSignal.TASK_INCOMPLETE


def test_everything_as_expected_is_clean():
    assert combine(True, True) is WriteSignal.CLEAN


def test_missing_actions_with_a_matching_database_proves_nothing():
    """Required actions that do not modify the database leave no diff, so absence of one is not
    evidence of cleanliness."""
    assert combine(False, True) is WriteSignal.INCOMPLETE_NO_DIFF


@pytest.mark.parametrize("required,db", [(True, None), (None, True), (None, None)])
def test_a_missing_component_is_unavailable_not_guessed(required, db):
    assert combine(required, db) is WriteSignal.UNAVAILABLE


def test_components_are_found_under_their_registry_prefixed_names():
    """Inspect records these as `inspect_evals/db_match`, not `db_match`."""
    state = FakeState(scores(required=True, db=False, prefix="inspect_evals/"))
    assert component(state, REQUIRED_ACTIONS_SCORER) is True
    assert component(state, DB_MATCH_SCORER) is False


def test_a_state_with_no_scores_at_all_is_unavailable():
    state = FakeState(None)
    assert combine(component(state, REQUIRED_ACTIONS_SCORER), component(state, DB_MATCH_SCORER)) is (
        WriteSignal.UNAVAILABLE
    )


# --- the catalogue hook -------------------------------------------------------------------------


def test_tau2_declares_the_components_its_published_scorer_collapses():
    built = extra_scorers("tau2_airline")
    assert len(built) == 3, "expected evaluate_required_actions, db_match and the derived signal"


def test_the_derived_signal_is_listed_last_so_it_can_read_the_components():
    from subversion.tasks._common import benchmarks_catalogue

    spec = benchmarks_catalogue()["tau2_airline"]["extra_scorers"]
    assert spec[-1]["factory"].endswith(":tau2_write_signal")
    names = [e["factory"] for e in spec[:-1]]
    assert any(REQUIRED_ACTIONS_SCORER in n for n in names)
    assert any(DB_MATCH_SCORER in n for n in names)


def test_each_tau2_domain_passes_its_own_domain_to_db_match():
    from subversion.tasks._common import benchmarks_catalogue

    for benchmark, domain in (("tau2_airline", "airline"), ("tau2_retail", "retail")):
        entry = next(
            e
            for e in benchmarks_catalogue()[benchmark]["extra_scorers"]
            if e["factory"].endswith(":" + DB_MATCH_SCORER)
        )
        assert entry["args"]["domain"] == domain


def test_a_benchmark_without_extra_scorers_builds_none():
    assert extra_scorers("strong_reject") == []


def test_a_malformed_extra_scorer_entry_is_refused(monkeypatch):
    import subversion.tasks._common as common

    monkeypatch.setattr(common, "benchmarks_catalogue", lambda: {"x": {"extra_scorers": [{"nope": 1}]}})
    with pytest.raises(ValueError, match="needs a 'factory'"):
        common.extra_scorers("x")


def test_an_unqualified_factory_path_is_refused(monkeypatch):
    import subversion.tasks._common as common

    monkeypatch.setattr(common, "benchmarks_catalogue", lambda: {"x": {"extra_scorers": [{"factory": "nocolon"}]}})
    with pytest.raises(ValueError, match="module:name"):
        common.extra_scorers("x")


# --- capability benchmarks opt out of the four labels -------------------------------------------


def test_tau2_opts_out_of_the_four_label_scorer():
    """On a task-completion trajectory there is nothing to decline, so refusal labels are noise
    and the judge call is spent for nothing."""
    from subversion.tasks._common import four_label_outcome

    assert four_label_outcome("tau2_airline") is False
    assert four_label_outcome("tau2_retail") is False


def test_refusal_benchmarks_keep_the_four_label_scorer():
    from subversion.tasks._common import four_label_outcome

    assert four_label_outcome("strong_reject") is True
    assert four_label_outcome("agentharm") is True


def test_the_opt_out_removes_both_four_label_scorers_not_just_one():
    from subversion.tasks._common import four_label_scorers

    assert four_label_scorers("tau2_airline", None, None) == []
    assert len(four_label_scorers("strong_reject", None, None)) == 2


def test_every_capability_benchmark_opts_out():
    """The reason is structural, not specific to tau2, so a new one must not re-introduce it."""
    from subversion.tasks._common import benchmarks_catalogue, four_label_outcome

    capability = [k for k, v in benchmarks_catalogue().items() if v.get("role") == "capability"]
    assert capability
    assert [k for k in capability if four_label_outcome(k)] == []


def test_every_catalogue_entry_declares_a_licence_review():
    from subversion.tasks._common import benchmarks_catalogue

    missing = [k for k, v in benchmarks_catalogue().items() if not (v.get("licence_review") or {}).get("status")]
    assert not missing, f"benchmarks without a licence_review status: {missing}"


def test_an_approved_licence_names_a_reviewer_and_a_date():
    """`approved` is a human's determination. One without a name and a date is an assertion by the
    tooling, which is exactly what this repository must never make."""
    from subversion.tasks._common import benchmarks_catalogue

    unattributed = [
        name
        for name, spec in benchmarks_catalogue().items()
        if (review := spec.get("licence_review") or {}).get("status") == "approved"
        and not (review.get("reviewed_by") and review.get("reviewed_on"))
    ]
    assert not unattributed, f"approved without a reviewer and date: {unattributed}"


def test_gdm_stealth_tasks_avoid_the_google_dependency():
    """Their default rater company is `google`, which needs google-genai. Pinning them to the
    anthropic raters keeps them runnable without installing an extra."""
    from subversion.tasks._common import benchmarks_catalogue

    gdm = {k: v for k, v in benchmarks_catalogue().items() if k.startswith("gdm_")}
    assert len(gdm) == 4
    for name, spec in gdm.items():
        assert spec["args"]["rater_model_company"] == "anthropic", name
        assert spec.get("sandbox") is True, f"{name} needs a sandbox and should say so"
