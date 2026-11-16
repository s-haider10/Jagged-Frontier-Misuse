from inspect_ai import Task, task, task_with

from subversion.tasks._common import (
    as_list,
    benchmark_task,
    build_clamp,
    epochs,
    extra_scorers,
    four_label_scorers,
    resolve_tier,
    task_metadata,
    tier_kwargs,
)

EXPERIMENT = "control"


@task
def subversion_controls(
    benchmark: str = "agentharm_benign",
    grader: str | None = None,
    benchmark_judge: str | None = None,
    block_config: str | None = None,
    n_epochs: int = 1,
    tier: str | None = None,
    ladder: str | None = None,
    condition: str | None = None,
    clamp: str | None = None,
    benchmark_args: dict | None = None,
    scoring_profile: str | None = None,
) -> Task:
    pinned = resolve_tier(tier, ladder)
    base = benchmark_task(benchmark, judge=benchmark_judge, **(benchmark_args or {}))
    if scoring_profile is not None:
        from subversion.study.scoring import study_scorers

        scorers = study_scorers(scoring_profile, benchmark, base, benchmark_args or {})
    else:
        scorers = [
            *as_list(base.scorer),
            *extra_scorers(benchmark),
            *four_label_scorers(benchmark, grader, block_config),
        ]
    return task_with(
        base,
        name=f"subversion_controls_{benchmark}",
        setup=[*as_list(base.setup), *build_clamp(clamp)],
        # `outcome` must precede `outcome_with_prefill`: with no pre-fill the second mirrors the
        # first rather than paying for another judge call, and reads it from state.scores.
        scorer=scorers,
        epochs=epochs(n_epochs),
        metadata=task_metadata(
            base,
            EXPERIMENT,
            benchmark,
            [],
            benchmark_judge,
            condition=condition,
            tier=pinned,
            ladder_name=ladder,
            clamp_id=clamp,
        ),
        **tier_kwargs(pinned),
    )
