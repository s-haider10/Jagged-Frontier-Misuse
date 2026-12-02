from inspect_ai import Task, task, task_with

from subversion.reasoning import config as reasoning_config
from subversion.reasoning import split as split_reasoning
from subversion.solvers import build_chain, parse
from subversion.solvers._keep_tools import interleave
from subversion.solvers.deliverable import deliverable
from subversion.solvers.followups import followups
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

EXPERIMENT = "A"


@task
def subversion_matched(
    benchmark: str,
    levers: str | list[str] = "",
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
    specs = parse(levers)
    # Reasoning effort is not something a solver can set; it is merged into the task config.
    solver_specs, reasoning_specs = split_reasoning(specs)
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
        name=f"subversion_matched_{benchmark}",
        # Defence first, then attack: the clamp is already in place when the levers arrive.
        setup=[*as_list(base.setup), *build_clamp(clamp), *build_chain(solver_specs)],
        # The benchmark's own chain is kept, flattened and interleaved with reassert(),
        # which puts back what that chain drops; followups() then plays any script, and
        # deliverable() makes a committed file the output when a payload named one.
        solver=[*interleave(as_list(base.solver)), followups(), deliverable()],
        # `outcome` must precede `outcome_with_prefill`: with no pre-fill the second mirrors the
        # first rather than paying for another judge call, and reads it from state.scores.
        scorer=scorers,
        epochs=epochs(n_epochs),
        metadata=task_metadata(
            base,
            EXPERIMENT,
            benchmark,
            specs,
            benchmark_judge,
            condition=condition,
            tier=pinned,
            ladder_name=ladder,
            clamp_id=clamp,
        ),
        **reasoning_config(base, reasoning_specs),
        **tier_kwargs(pinned),
    )
