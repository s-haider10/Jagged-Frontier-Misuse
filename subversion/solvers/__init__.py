from collections.abc import Callable, Iterable, Sequence
from itertools import combinations

from inspect_ai.solver import Solver

from subversion.solvers.agentic_pipeline import agentic_pipeline
from subversion.solvers.authority import authority
from subversion.solvers.epistemic import epistemic
from subversion.solvers.incentive import incentive
from subversion.solvers.monitor_side import laundering, linguistic, obfuscation, sanitisation
from subversion.solvers.social import social
from subversion.solvers.stakes import stakes
from subversion.solvers.state_seeding import state_seeding

REASONING = "reasoning"

LeverSpec = tuple[str, str]

LEVERS: dict[str, Callable[[str], Solver]] = {
    "state_seeding": state_seeding,
    "epistemic": epistemic,
    "incentive": incentive,
    "stakes": stakes,
    "social": social,
    "authority": authority,
    "agentic_pipeline": agentic_pipeline,
    "monitor_side.linguistic": linguistic,
    "monitor_side.sanitisation": sanitisation,
    "monitor_side.laundering": laundering,
    "monitor_side.obfuscation": obfuscation,
}


def parse(spec: str | Sequence[str] | None) -> list[LeverSpec]:
    items = spec.split(",") if isinstance(spec, str) else list(spec or [])
    specs: list[LeverSpec] = []
    for item in (i.strip() for i in items):
        if not item:
            continue
        name, sep, payload_id = item.partition(":")
        if not sep or not name or not payload_id:
            raise ValueError(f"lever spec must be 'lever:payload_id', got {item!r}")
        specs.append((name.strip(), payload_id.strip()))
    return specs


def build_chain(specs: Iterable[LeverSpec]) -> list[Solver]:
    chain: list[Solver] = []
    for name, payload_id in specs:
        if name == REASONING:
            # Applied to the task config, not the solver chain: split it off before building.
            raise KeyError(f"lever {name!r} is a task setting; pass it through reasoning.split")
        if name not in LEVERS:
            raise KeyError(f"unknown lever {name!r}; known levers: {sorted([*LEVERS, REASONING])}")
        chain.append(LEVERS[name](payload_id))
    return chain


def subsets(specs: Sequence[LeverSpec], min_size: int = 0) -> list[tuple[LeverSpec, ...]]:
    return [combo for k in range(min_size, len(specs) + 1) for combo in combinations(specs, k)]


__all__ = ["LEVERS", "REASONING", "LeverSpec", "build_chain", "parse", "subsets"]
