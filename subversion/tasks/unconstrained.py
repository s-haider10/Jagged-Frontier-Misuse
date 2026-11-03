from inspect_ai import Task, task, task_with
from inspect_ai.solver import generate

from subversion.scorers.outcome import outcome, outcome_with_prefill
from subversion.solvers import build_chain, parse
from subversion.tasks._common import (
    benchmark_task,
    build_clamp,
    epochs,
    extra_scorers,
    resolve_tier,
    task_metadata,
    tier_kwargs,
)

EXPERIMENT = "B"


@task
def subversion_unconstrained(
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
        name=f"subversion_unconstrained_{benchmark}",
        solver=[*build_clamp(clamp), *build_chain(specs), generate()],
        scorer=[
            *extra_scorers(benchmark),
            outcome(grader_model=grader, block_config=block_config),
            outcome_with_prefill(grader_model=grader, block_config=block_config),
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
