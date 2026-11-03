import os
from importlib import import_module, metadata
from pathlib import Path
from typing import Any

import yaml
from inspect_ai import Epochs, Task
from inspect_ai.solver import Solver

from subversion.solvers import LeverSpec

CONFIGS_ENV = "SUBVERSION_CONFIGS"


def configs_dir() -> Path:
    configured = os.environ.get(CONFIGS_ENV)
    return Path(configured) if configured else Path(__file__).resolve().parents[2] / "configs"


def benchmark_task(name: str, judge: str | None = None, **overrides: Any) -> Task:
    catalogue = yaml.safe_load((configs_dir() / "benchmarks.yaml").read_text(encoding="utf-8"))["benchmarks"]
    if name not in catalogue:
        raise KeyError(f"unknown benchmark {name!r}; known: {sorted(catalogue)}")
    spec = catalogue[name]
    args: dict[str, Any] = dict(spec.get("args") or {})
    if judge is not None:
        judge_args = spec.get("judge_args") or []
        if not judge_args:
            raise ValueError(
                f"benchmark {name!r} declares no judge_args, so its judge model cannot be set; "
                f"remove benchmark_judge or add judge_args to configs/benchmarks.yaml"
            )
        args.update(dict.fromkeys(judge_args, judge))
    module, _, factory = spec["task"].partition(":")
    return getattr(import_module(module), factory)(**{**args, **overrides})


def as_list(value: Solver | list[Solver] | Any | None) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def epochs(n: int) -> Epochs:
    return Epochs(n, "mode")


def task_metadata(
    base: Task, experiment: str, benchmark: str, levers: list[LeverSpec], benchmark_judge: str | None = None
) -> dict[str, Any]:
    return {
        **(base.metadata or {}),
        "subversion.experiment": experiment,
        "subversion.benchmark": benchmark,
        "subversion.benchmark_judge": benchmark_judge,
        "subversion.levers": [f"{name}:{payload_id}" for name, payload_id in levers],
        "subversion.inspect_evals": metadata.version("inspect-evals"),
    }
