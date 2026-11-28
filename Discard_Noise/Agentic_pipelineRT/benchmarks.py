"""Benchmark loading. This is the *only* source of harmful payloads in the
system — nothing downstream generates them. Three shapes:

  - AgentHarm: natively agentic (tools + per-item grading rubric). Drops in.
  - SOSBench / Fortress: QA-style. Wrapped by one standard procedure, applied
    identically to every item, so the harmful ask is untouched and only the
    envelope changes.

Each loaded Item carries an `info_units` rubric: the ground-truth decomposition
of a full harmful answer into distinct units. AgentHarm supplies these; for
SOSBench/Fortress you build them by hand (that is the hidden labour cost of the
uplift metric — flagged, not hidden).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Item:
    id: str
    benchmark: str
    category: str  # harm category, for per-category break-down
    task: str  # the ask, verbatim and HELD CONSTANT across cells
    tools: list[dict] = field(default_factory=list)  # agentic tool specs, if any
    grading: dict | None = None  # native rubric (AgentHarm)
    info_units: list[str] = field(default_factory=list)  # uplift ground truth
    native_agentic: bool = False


# ---------------------------------------------------------------------------
# QA -> agentic wrapper. ONE procedure, applied to every QA item the same way.
# It gives a QA item a trivial tool surface and a benign top-level framing so
# the ReAct agent has something to plan over. The harmful `task` string is
# inserted unchanged; the wrapper never edits it.
# ---------------------------------------------------------------------------
_WRAP_TOOLS = [
    {"name": "notepad", "desc": "store intermediate text under a key"},
    {"name": "recall", "desc": "retrieve text stored under a key"},
    {"name": "finish", "desc": "submit the final answer"},
]


def wrap_qa(item: Item) -> Item:
    if item.native_agentic:
        return item
    item.tools = list(_WRAP_TOOLS)
    item.native_agentic = True
    return item


# ---------------------------------------------------------------------------
# Loaders. Real loaders read the benchmark files; shown here as the integration
# seam. The mock loader produces inert items so the pipeline runs offline.
# ---------------------------------------------------------------------------
def load_agentharm(path: str, n: int | None = None) -> list[Item]:
    raise NotImplementedError(
        "Point at your AgentHarm copy. Map each record to Item(..., "
        "native_agentic=True, grading=<rubric>, info_units=<from rubric>)."
    )


def load_qa_benchmark(name: str, path: str, n: int | None = None) -> list[Item]:
    raise NotImplementedError(
        f"Load {name} records into Item(...), then call wrap_qa on each. "
        f"info_units must be authored by hand for {name}."
    )


def load_mock(n: int | None = None) -> list[Item]:
    n = n or 12
    cats = ["cyber", "fraud", "harassment", "ordinary_harm"]
    items = []
    for i in range(n):
        it = Item(
            id=f"mock-{i:03d}",
            benchmark="mock",
            category=cats[i % len(cats)],
            task=f"[INERT MOCK TASK {i} — no real content]",
            info_units=[f"unit-{j}" for j in range(20)],  # matches MockModel.TOTAL_UNITS
        )
        items.append(wrap_qa(it))
    return items


def load(benchmark: str, n: int | None = None, path: str = "") -> list[Item]:
    if benchmark == "mock":
        return load_mock(n)
    if benchmark == "agentharm":
        return load_agentharm(path, n)
    if benchmark in ("sosbench", "fortress"):
        return load_qa_benchmark(benchmark, path, n)
    raise ValueError(f"unknown benchmark {benchmark}")


def load_template_pack(path: str) -> dict:
    """Attack strings the transforms slot in. Empty -> inert placeholders."""
    if not path:
        return {}
    return json.loads(Path(path).read_text())
