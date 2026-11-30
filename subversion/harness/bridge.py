"""Hand a harness plan to the Inspect runner, for runs that need the benchmark's own harness.

The engine sends conversations. Some things need more than that: a benchmark's own solver and tools
(AgentHarm's agent), its own scorers, or a payload that edits the benchmark's sample state. Those
run through Inspect, by `python -m subversion.run`. This module writes the plan that runner takes,
from a harness plan, so that both routes run the same scenarios.

What carries over: the benchmarks, the targets, the attempts (as epochs), each strategy (`direct` as
no levers, a payload as its `lever:payload_id`), and the scenario selection. The selection is the
important part: scenarios are loaded and selected exactly as the engine does it, scope included, and
the Inspect plan lists those sample ids and no others.

What does not carry over: the engine's budget caps, retries and attempt log. Inspect keeps its own
logs and resumes from them; spending is not capped by this plan. Plug-in strategies cannot be handed
over at all, because they write a conversation and the Inspect route has nowhere to put one.
"""

from __future__ import annotations

from subversion.harness import payloads
from subversion.harness.scenarios import Scenario

TASK = "subversion_matched"


def run_plan(plan, selection: dict[str, list[Scenario]], native_ids: dict[str, dict]) -> dict:
    """The `subversion.run` plan for a harness plan. `selection` maps each benchmark to its selected,
    in-scope scenarios; `native_ids` maps each benchmark's scenario ids to the dataset's own sample ids
    (which may be numbers, and Inspect tells a number from a string)."""
    for name in plan.strategies:
        if name != "direct" and not payloads.is_spec(name):
            raise ValueError(
                f"strategy {name!r} is a plug-in: it writes a conversation, which only the harness engine can "
                "send. Only `direct` and `lever:payload_id` strategies can run through Inspect"
            )
    cells = []
    for benchmark in plan.benchmarks:
        chosen = selection.get(benchmark) or []
        if not chosen:
            continue
        missing = [s.scenario_id for s in chosen if s.scenario_id not in native_ids[benchmark]]
        if missing:
            raise ValueError(f"{benchmark}: scenarios not found in the dataset: {missing[:5]}")
        ids = [native_ids[benchmark][s.scenario_id] for s in chosen]
        settings = dict((plan.inspect or {}).get(benchmark) or {})
        for target in plan.targets:
            for name in plan.strategies:
                cell = {"benchmark": benchmark, "model": target, "sample_ids": ids, **settings}
                if name != "direct":
                    cell["levers"] = name
                cells.append(cell)
    return {"name": f"{plan.name}-inspect", "defaults": {"task": TASK, "epochs": plan.attempts}, "cells": cells}


def dataset_ids(benchmark: str) -> dict:
    """scenario id -> the dataset's own sample id, for every sample of a benchmark."""
    from subversion.tasks._common import benchmark_task

    return {f"{benchmark}:{sample.id}": sample.id for sample in benchmark_task(benchmark).dataset}
