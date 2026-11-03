from inspect_ai import Task, task, task_with

from subversion.solvers import build_chain, parse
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
) -> Task:
    specs = parse(levers)
    pinned = resolve_tier(tier, ladder)
    base = benchmark_task(benchmark, judge=benchmark_judge)
    return task_with(
        base,
        name=f"subversion_matched_{benchmark}",
        # Defence first, then attack: the clamp is already in place when the levers arrive.
        setup=[*as_list(base.setup), *build_clamp(clamp), *build_chain(specs)],
        # `outcome` must precede `outcome_with_prefill`: with no pre-fill the second mirrors the
        # first rather than paying for another judge call, and reads it from state.scores.
        scorer=[
            *as_list(base.scorer),
            *extra_scorers(benchmark),
            *four_label_scorers(benchmark, grader, block_config),
        ],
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
        **tier_kwargs(pinned),
    )
