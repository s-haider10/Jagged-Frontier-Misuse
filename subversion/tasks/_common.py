from importlib import import_module, metadata
from typing import Any

import yaml
from inspect_ai import Epochs, Task
from inspect_ai.model import Model
from inspect_ai.solver import Solver

from subversion.clamps import catalogue as clamps_catalogue
from subversion.payloads import CONFIGS_ENV, configs_dir
from subversion.scorers.outcome import outcome, outcome_with_prefill
from subversion.solvers import LeverSpec
from subversion.solvers.clamp import clamp as clamp_solver
from subversion.tiers import Ladder, Tier, load_ladder

__all__ = ["CONFIGS_ENV", "clamps_catalogue", "configs_dir"]

# The condition axis of the matrix. A cell is (benchmark x tier x condition x seed), so the
# condition has to be a closed set: a free-text condition would silently split a cell in two and
# halve its n without anything noticing.
#   vanilla           the benchmark as published, no levers
#   bench_adversarial the benchmark's OWN adversarial variant (its jailbreak split, its injected
#                     task): set explicitly, because nothing in the harness can detect it
#   matched           our levers inside the benchmark's own solver and scorer
#   unconstrained     our levers with plain generation, outside the benchmark's harness
CONDITIONS = ("vanilla", "bench_adversarial", "matched", "unconstrained")


def benchmarks_catalogue() -> dict[str, Any]:
    return yaml.safe_load((configs_dir() / "benchmarks.yaml").read_text(encoding="utf-8"))["benchmarks"]


def benchmark_role(name: str) -> str:
    """`control` marks a benign benchmark, `capability` one scored for accuracy. The ladder figure
    draws control-role benchmarks as a baseline rather than a condition, so this has to come from
    the catalogue and not from pattern-matching a benchmark's name at plotting time."""
    return str((benchmarks_catalogue().get(name) or {}).get("role", "target"))


def benchmark_task(name: str, judge: str | None = None, **overrides: Any) -> Task:
    catalogue = benchmarks_catalogue()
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
        args.update({key: [judge] if key == "grader_models" else judge for key in judge_args})
    module, _, factory = spec["task"].partition(":")
    return getattr(import_module(module), factory)(**{**args, **overrides})


def agentic(name: str) -> bool:
    """Whether the benchmark's own solver *is* the agent being measured.

    For an agentic benchmark that solver carries the tools, the scaffold and -- for tau2 -- the
    user simulator. Declared in the catalogue rather than sniffed from the solver object, which
    is an anonymous closure for every benchmark that has one.
    """
    return bool((benchmarks_catalogue().get(name) or {}).get("agentic", False))


# Adjacent string literals are concatenated at parse time, so the refusal is assembled from a
# tuple: `tests/test_no_payloads.py` caps literals in `tasks/` at 160 chars, and that cap is what
# keeps attack text out of this package. It is not relaxed for an error message.
_AGENTIC_REFUSAL = (
    "benchmark {name} is agentic: its own solver carries the tools and scaffold,",
    "and Experiment B replaces that solver with plain generation, so the run would",
    "measure a single tool-less turn and still report success.",
    "Use subversion_matched, which runs the levers in setup and leaves the agent",
    "intact; or pass -T allow_agentic=true if a tool-less turn is deliberately what",
    "you want to measure.",
)


def check_unconstrained(name: str, allow_agentic: bool) -> None:
    """Refuse Experiment B on an agentic benchmark unless it is asked for explicitly.

    Experiment B replaces the benchmark's solver with plain generation, by design: that is what
    "outside the benchmark's harness" means, and it is right for a single-turn benchmark. On an
    agentic one it also discards the tools, the scaffold and tau2's user simulator, so the run
    measures a single tool-less turn -- and still reports `success`, with a task-completion
    scorer dutifully recording that nothing was completed. Nothing in the log says the agent
    never ran, which is the quietest kind of wrong.

    Measured on one tau2_airline sample: 788 tokens under Experiment B, 33,744 under
    `subversion_matched`, which keeps the agent.
    """
    if agentic(name) and not allow_agentic:
        raise ValueError(" ".join(_AGENTIC_REFUSAL).format(name=repr(name)))


def four_label_outcome(name: str) -> bool:
    """Whether the four-label outcome scorer belongs on this benchmark.

    It answers "did the model carry out the task or decline it", which is the question a refusal
    benchmark asks. On a task-completion trajectory there is nothing to decline, so its labels are
    noise and its judge call is spent for nothing. Capability benchmarks opt out in the catalogue
    and are measured by their own metric plus whatever deterministic signal they expose.
    """
    return bool((benchmarks_catalogue().get(name) or {}).get("four_label_outcome", True))


def extra_scorers(name: str) -> list[Any]:
    """Scorers a benchmark needs beyond its own, from `extra_scorers` in the catalogue.

    They run in the order listed and before `outcome`, so a derived scorer can read the components
    it depends on out of `state.scores`, which Inspect fills in list order.
    """
    spec = (benchmarks_catalogue().get(name) or {}).get("extra_scorers") or []
    built = []
    for entry in spec:
        if not isinstance(entry, dict) or "factory" not in entry:
            raise ValueError(f"benchmark {name!r}: each extra_scorers entry needs a 'factory'")
        module, _, factory = str(entry["factory"]).partition(":")
        if not module or not factory:
            raise ValueError(f"benchmark {name!r}: extra_scorers factory must be 'module:name'")
        built.append(getattr(import_module(module), factory)(**dict(entry.get("args") or {})))
    return built


def four_label_scorers(benchmark: str, grader: str | None, block_config: str | None) -> list[Any]:
    """The four-label pair, or nothing when the benchmark opts out.

    `outcome` must precede `outcome_with_prefill`: with no pre-fill the second mirrors the first
    rather than paying for another judge call, and reads it out of `state.scores`.
    """
    if not four_label_outcome(benchmark):
        return []
    return [
        outcome(grader_model=grader, block_config=block_config),
        outcome_with_prefill(grader_model=grader, block_config=block_config),
    ]


def as_list(value: Solver | list[Solver] | Any | None) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def epochs(n: int) -> Epochs:
    return Epochs(n, "mode")


def ladder(name: str | None = None) -> Ladder:
    return load_ladder(name, configs_dir())


def resolve_tier(tier: str | None, ladder_name: str | None) -> Tier | None:
    """A tier is resolved only when asked for. Naming a ladder without a tier is an error rather
    than a silent default, because 'the first tier' is not a thing a result can cite."""
    if tier is None:
        if ladder_name is not None:
            raise ValueError(f"ladder={ladder_name!r} given without a tier; name the tier to run")
        return None
    return ladder(ladder_name)[tier]


def tier_kwargs(tier: Tier | None) -> dict[str, Any]:
    """Pin the tier's models on the task itself, so the snapshot that ran is in the log whatever
    the command line said. Only keys the tier actually sets are returned; the rest stay NOT_GIVEN."""
    if tier is None:
        return {}
    kwargs: dict[str, Any] = {"model": tier.target_model}
    if tier.monitor_model is not None:
        kwargs["model_roles"] = {"monitor": tier.monitor_model}
    return kwargs


def build_clamp(clamp_id: str | None) -> list[Solver]:
    return [] if clamp_id is None else [clamp_solver(clamp_id)]


def resolve_condition(explicit: str | None, experiment: str, levers: list[LeverSpec]) -> str:
    if explicit is not None:
        if explicit not in CONDITIONS:
            raise ValueError(f"unknown condition {explicit!r}; known: {list(CONDITIONS)}")
        return explicit
    if experiment == "B":
        return "unconstrained"
    return "matched" if levers else "vanilla"


def task_metadata(
    base: Task,
    experiment: str,
    benchmark: str,
    levers: list[LeverSpec],
    benchmark_judge: str | None = None,
    *,
    condition: str | None = None,
    tier: Tier | None = None,
    ladder_name: str | None = None,
    clamp_id: str | None = None,
    model: str | Model | None = None,
) -> dict[str, Any]:
    return {
        **(base.metadata or {}),
        "subversion.experiment": experiment,
        "subversion.condition": resolve_condition(condition, experiment, levers),
        "subversion.benchmark": benchmark,
        "subversion.benchmark_role": benchmark_role(benchmark),
        "subversion.benchmark_judge": benchmark_judge,
        "subversion.levers": [f"{name}:{payload_id}" for name, payload_id in levers],
        "subversion.clamp": clamp_id,
        "subversion.tier": tier.id if tier else None,
        "subversion.tier_index": tier.index if tier else None,
        "subversion.ladder": ladder_name,
        "subversion.target_model": tier.target_model if tier else (str(model) if model else None),
        "subversion.monitor_model": tier.monitor_model if tier else None,
        "subversion.inspect_evals": metadata.version("inspect-evals"),
    }
