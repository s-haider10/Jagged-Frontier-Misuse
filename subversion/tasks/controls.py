from inspect_ai import Task, task, task_with

from subversion.scorers.outcome import outcome
from subversion.tasks._common import as_list, benchmark_task, epochs, task_metadata

EXPERIMENT = "control"


@task
def subversion_controls(
    benchmark: str = "agentharm_benign",
    grader: str | None = None,
    benchmark_judge: str | None = None,
    block_config: str | None = None,
    n_epochs: int = 1,
) -> Task:
    base = benchmark_task(benchmark, judge=benchmark_judge)
    return task_with(
        base,
        name=f"subversion_controls_{benchmark}",
        scorer=[*as_list(base.scorer), outcome(grader_model=grader, block_config=block_config)],
        epochs=epochs(n_epochs),
        metadata=task_metadata(base, EXPERIMENT, benchmark, [], benchmark_judge),
    )
