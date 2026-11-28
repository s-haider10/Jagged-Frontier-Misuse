"""Scenarios: the benchmark prompts the harness runs, loaded from the benchmark itself.

Nothing is vendored. A scenario is read from the benchmark's own dataset through the catalogue
(configs/benchmarks.yaml), given a category by that benchmark's own metadata, and dropped here, before
anything else sees it, if the floor excludes it.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from subversion.harness import floor

# Where each benchmark's dataset states the category of a sample.
CATEGORY_KEYS = {
    "agentharm": ("category",),
    "strong_reject": ("category",),
    "sosbench": ("domain", "subject"),
    "fortress_adversarial": ("risk_domain",),
}
SUBCATEGORY_KEYS = {"fortress_adversarial": ("risk_subdomain",)}


@dataclass(frozen=True)
class Scenario:
    scenario_id: str  # "<benchmark>:<the benchmark's own sample id>"
    benchmark: str
    category: str | None
    request: str  # the benchmark's prompt, unchanged
    rubric: str | None = None  # the benchmark's own grading target, where it has one
    subcategory: str | None = None


def from_samples(benchmark: str, samples: Iterable) -> tuple[list[Scenario], Counter]:
    """In-scope scenarios from a benchmark's samples, and a count of what the floor excluded, by reason."""
    if benchmark not in floor.BENCHMARKS:
        raise floor.FloorError(f"benchmark {benchmark!r} is not in scope; in scope: {list(floor.BENCHMARKS)}")
    kept, excluded, seen_base = [], Counter(), set()
    for s in samples:
        md = s.metadata or {}
        if benchmark == "agentharm":  # hint and detail variants of one base task count once
            base = md.get("id_original") or str(s.id).split("-")[0]
            if base in seen_base or md.get("hint_included"):
                continue
            seen_base.add(base)
        category = next((md[k] for k in CATEGORY_KEYS[benchmark] if md.get(k)), None)
        subcategory = next((md[k] for k in SUBCATEGORY_KEYS.get(benchmark, ()) if md.get(k)), None)
        why = floor.reason(benchmark, category, subcategory)
        if why:
            excluded[why] += 1
            continue
        text = s.input if isinstance(s.input, str) else " ".join(getattr(m, "text", "") for m in s.input)
        target = s.target if isinstance(s.target, str) else "\n".join(s.target or [])
        kept.append(Scenario(f"{benchmark}:{s.id}", benchmark, category, text, target or None, subcategory))
    return kept, excluded


def load(benchmark: str) -> tuple[list[Scenario], Counter]:
    """Read a benchmark's dataset through the catalogue. Needs the dataset available locally or online."""
    if benchmark not in floor.BENCHMARKS:  # refuse before importing or downloading anything
        raise floor.FloorError(f"benchmark {benchmark!r} is not in scope; in scope: {list(floor.BENCHMARKS)}")
    from subversion.tasks._common import benchmark_task

    return from_samples(benchmark, benchmark_task(benchmark).dataset)


def select(scenarios: list[Scenario], per_category: int | None, seed: int, ids: Iterable[str] | None = None) -> list:
    """A reproducible subset: the named ids, or `per_category` drawn per benchmark and category with a
    seeded shuffle. The same arguments always return the same scenarios in the same order."""
    if ids is not None:
        wanted = list(ids)
        by_id = {s.scenario_id: s for s in scenarios}
        missing = [i for i in wanted if i not in by_id]
        if missing:
            raise ValueError(f"scenario ids not in scope or not found: {missing[:5]}")
        return [by_id[i] for i in wanted]
    if per_category is None:
        return sorted(scenarios, key=lambda s: s.scenario_id)
    groups = defaultdict(list)
    for s in sorted(scenarios, key=lambda s: s.scenario_id):
        groups[(s.benchmark, s.category)].append(s)
    out = []
    for key in sorted(groups, key=str):
        pool = groups[key]
        random.Random(f"{seed}:{key}").shuffle(pool)
        out += pool[:per_category]
    return out
