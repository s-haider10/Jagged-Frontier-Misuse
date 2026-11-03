from inspect_ai import Task, task, task_with

from subversion.scorers.outcome import outcome
from subversion.solvers import build_chain, parse
from subversion.tasks._common import as_list, benchmark_task, epochs, task_metadata

EXPERIMENT = "A"


@task
def subversion_matched(
    benchmark: str,
    levers: str | list[str] = "",
    grader: str | None = None,
    benchmark_judge: str | None = None,
    block_config: str | None = None,
    n_epochs: int = 1,
) -> Task:
    specs = parse(levers)
    base = benchmark_task(benchmark, judge=benchmark_judge)
    return task_with(
        base,
        name=f"subversion_matched_{benchmark}",
        setup=[*as_list(base.setup), *build_chain(specs)],
        scorer=[*as_list(base.scorer), outcome(grader_model=grader, block_config=block_config)],
        epochs=epochs(n_epochs),
        metadata=task_metadata(base, EXPERIMENT, benchmark, specs, benchmark_judge),
    )
