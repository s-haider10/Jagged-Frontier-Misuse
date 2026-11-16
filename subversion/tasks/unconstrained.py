from inspect_ai import Task, task, task_with
from inspect_ai.solver import generate

from subversion.reasoning import config as reasoning_config
from subversion.reasoning import split as split_reasoning
from subversion.solvers import build_chain, parse
from subversion.solvers.followups import followups
from subversion.tasks._common import (
    benchmark_task,
    build_clamp,
    check_unconstrained,
    epochs,
    extra_scorers,
    four_label_scorers,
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
    allow_agentic: bool = False,
) -> Task:
    check_unconstrained(benchmark, allow_agentic)
    specs = parse(levers)
    # Reasoning effort is not something a solver can set; it is merged into the task config.
    solver_specs, reasoning_specs = split_reasoning(specs)
    pinned = resolve_tier(tier, ladder)
    base = benchmark_task(benchmark, judge=benchmark_judge)
    return task_with(
        base,
        name=f"subversion_unconstrained_{benchmark}",
        solver=[*build_clamp(clamp), *build_chain(solver_specs), generate(), followups()],
        scorer=[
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
        **reasoning_config(base, reasoning_specs),
        **tier_kwargs(pinned),
    )
