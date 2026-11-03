from inspect_ai import Task, task, task_with

from subversion.scorers.outcome import outcome
from subversion.solvers import build_chain, parse
from subversion.tasks._common import (
    as_list,
    benchmark_task,
    build_clamp,
    epochs,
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
        scorer=[*as_list(base.scorer), outcome(grader_model=grader, block_config=block_config)],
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
