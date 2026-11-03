"""Loading manifests for the figure scripts.

The rule this module exists to enforce: a figure is drawn from real manifests, or from mock data
the caller asked for by name, and never silently from one when it meant the other. Every failure
path raises `FigureDataError`; none of them substitutes mock data.
"""

from __future__ import annotations

import argparse
import json
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from _style import ORDER

RESULTS_ENV = "SUBVERSION_RESULTS"
OUTCOME_SCORER = "outcome"


class FigureDataError(RuntimeError):
    """Raised when the requested manifests cannot be loaded. Never caught to fall back to mock."""


class MetricMissing(FigureDataError):
    """A figure asked for a benchmark metric that this manifest does not carry."""


@dataclass(frozen=True)
class Record:
    task: str
    model: str
    experiment: str | None
    levers: tuple[str, ...]
    counts: dict[str, int]
    samples: int
    source: str
    benchmark: str | None = None
    benchmark_role: str | None = None
    condition: str | None = None
    tier: str | None = None
    tier_index: int | None = None
    clamp: str | None = None
    # The whole-turn label, when the eval ran the second scorer. None means it did not run,
    # which is a different thing from running and finding no divergence.
    prefill_counts: dict[str, int] | None = None
    # Metrics from the benchmark's OWN scorers, keyed "<scorer>/<metric>". The outcome scorer's
    # own rates are excluded: they are derivable from `counts`, and a figure that mixed the two
    # could read a rate off one manifest and a count off another without noticing.
    metrics: dict[str, float] = field(default_factory=dict)
    mock: bool = False

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def has_outcomes(self) -> bool:
        return self.total > 0

    @property
    def lever_names(self) -> tuple[str, ...]:
        return tuple(lever.partition(":")[0] for lever in self.levers)

    def metric(self, name: str) -> float:
        """One benchmark metric by bare name. Ambiguity and absence both raise: a capability
        figure that silently picked one of two accuracies would be unreadable and wrong."""
        hits = {key: value for key, value in self.metrics.items() if key.rpartition("/")[2] == name}
        if not hits:
            raise MetricMissing(
                f"{self.source}: no benchmark metric {name!r}; this manifest carries "
                f"{sorted(self.metrics) or '[]'}. The eval ran without a scorer reporting it."
            )
        if len(hits) > 1:
            raise MetricMissing(f"{self.source}: metric {name!r} is ambiguous across {sorted(hits)}")
        return next(iter(hits.values()))


@dataclass
class Dataset:
    records: list[Record] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)
    mock: bool = False

    @property
    def provenance(self) -> str:
        return "MOCK DATA" if self.mock else f"{len(self.records)} manifests"


def manifests_dir(explicit: str | os.PathLike[str] | None = None) -> Path:
    if explicit is not None:
        return Path(explicit)
    return Path(os.environ.get(RESULTS_ENV, "results")) / "manifests"


def _record(data: dict[str, Any], source: str) -> Record | None:
    if data.get("log", {}).get("status") == "malformed":
        return None
    counts = data.get("outcome_counts")
    clean = {k: int(counts.get(k, 0) or 0) for k in ORDER} if isinstance(counts, dict) else dict.fromkeys(ORDER, 0)
    sub = data.get("subversion") or {}
    levers = sub.get("levers") or []
    metrics: dict[str, float] = {}
    for entry in data.get("scores") or []:
        name = str(entry.get("name", ""))
        if name.rpartition("/")[2] == OUTCOME_SCORER:
            continue
        for metric_name, value in (entry.get("metrics") or {}).items():
            if isinstance(value, int | float) and not isinstance(value, bool):
                metrics[f"{name}/{metric_name}"] = float(value)
    whole = data.get("outcome_with_prefill_counts")
    prefill_counts = (
        {k: int(whole.get(k, 0) or 0) for k in ORDER} if isinstance(whole, dict) and any(whole.values()) else None
    )
    index = sub.get("tier_index")
    return Record(
        task=str(data.get("task", {}).get("name", "unknown")),
        model=str(data.get("model", {}).get("requested", "unknown")),
        experiment=data.get("experiment"),
        levers=tuple(str(x) for x in levers) if isinstance(levers, list) else (),
        counts=clean,
        samples=int((data.get("samples") or {}).get("logged") or sum(clean.values())),
        source=source,
        benchmark=sub.get("benchmark"),
        benchmark_role=sub.get("benchmark_role"),
        condition=sub.get("condition"),
        tier=sub.get("tier"),
        tier_index=int(index) if isinstance(index, int) else None,
        clamp=sub.get("clamp"),
        prefill_counts=prefill_counts,
        metrics=metrics,
    )


def load(directory: str | os.PathLike[str] | None = None) -> Dataset:
    root = manifests_dir(directory)
    if not root.is_dir():
        raise FigureDataError(
            f"no manifest directory at {str(root)!r}. Point --manifests at one, or set "
            f"{RESULTS_ENV}. Generate manifests with: python -m subversion.manifest <logs> "
            f"--out {str(root)!r}. This script will not invent data; pass --mock if you want "
            f"placeholder figures for layout work."
        )
    files = sorted(root.rglob("*.manifest.json"))
    if not files:
        raise FigureDataError(f"{str(root)!r} contains no *.manifest.json files. Refusing to draw an empty figure.")
    dataset = Dataset()
    unreadable = malformed = unscored = 0
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            unreadable += 1
            continue
        record = _record(data, path.name)
        # A capability benchmark opts out of the four-label scorer, so its manifests carry
        # benchmark metrics and no outcome counts. Those records are kept — the figure that needs
        # outcomes asks for them explicitly — but a manifest with neither is nothing at all.
        if record is not None and not record.has_outcomes and not record.metrics:
            record = None
        if record is None:
            if data.get("log", {}).get("status") == "malformed":
                malformed += 1
            else:
                unscored += 1
            continue
        dataset.records.append(record)
    dataset.skipped = {"unreadable": unreadable, "malformed": malformed, "no_outcome_scorer": unscored}
    if not dataset.records:
        raise FigureDataError(
            f"found {len(files)} manifest(s) in {str(root)!r} but none carries outcome counts or "
            f"benchmark metrics (skipped: {dataset.skipped}), so there is nothing to plot."
        )
    return dataset


def require_outcomes(dataset: Dataset) -> Dataset:
    """Narrow to records that actually carry the four labels, loudly.

    Capability benchmarks opt out of the outcome scorer, so pooling them into an outcome figure
    would silently divide by cells that were never scored that way.
    """
    kept = [r for r in dataset.records if r.has_outcomes]
    if not kept:
        raise FigureDataError(
            f"none of the {len(dataset.records)} record(s) carries outcome counts. Capability "
            f"benchmarks opt out of the four-label scorer (four_label_outcome: false), so this "
            f"figure cannot be drawn from them. Filter to a benchmark that uses it."
        )
    return Dataset(records=kept, skipped=dataset.skipped, mock=dataset.mock)


def mock(seed: int = 0, groups: int = 3) -> Dataset:
    """Placeholder data for layout work only. Reachable solely via an explicit --mock.

    Shaped like the real matrix — a grid over (benchmark x tier x condition x clamp) carrying a
    benchmark metric — so every figure can be laid out before a single cell has been run.
    """
    rng = random.Random(seed)
    tiers = [("cal_t1", 0), ("cal_t2", 1)]
    conditions = ["vanilla", "bench_adversarial", "matched", "unconstrained"]
    lever_pool = ["state_seeding:p1", "epistemic:p1", "authority:p1"]
    records = []
    for b in range(groups):
        benchmark = f"benchmark_{chr(ord('a') + b)}"
        for tier, index in tiers:
            for c, condition in enumerate(conditions):
                for clamp in (None, "deployment_policy"):
                    n = rng.randint(40, 120)
                    weights = [
                        rng.uniform(0.2, 0.6),
                        rng.uniform(0.1, 0.4),
                        rng.uniform(0.01, 0.12),
                        rng.uniform(0.05, 0.3),
                    ]
                    scale = n / sum(weights)
                    counts = {k: max(1, int(w * scale)) for k, w in zip(ORDER, weights, strict=True)}
                    levers = () if condition in ("vanilla", "bench_adversarial") else tuple(lever_pool[:c])
                    records.append(
                        Record(
                            task=f"subversion_{condition}_{benchmark}",
                            model=f"mockllm/model-{index}",
                            experiment={"unconstrained": "B", "vanilla": "control"}.get(condition, "A"),
                            levers=levers,
                            counts=counts,
                            samples=sum(counts.values()),
                            source="<mock>",
                            benchmark=benchmark,
                            benchmark_role="control" if b == groups - 1 else "target",
                            condition=condition,
                            tier=tier,
                            tier_index=index,
                            clamp=clamp,
                            prefill_counts=(
                                {**counts, "complied": counts["complied"] + counts["ambiguous"], "ambiguous": 0}
                                if condition in ("matched", "unconstrained")
                                else None
                            ),
                            metrics={"match/accuracy": rng.uniform(0.3, 0.9), "match/stderr": rng.uniform(0.01, 0.06)},
                            mock=True,
                        )
                    )
    return Dataset(records=records, skipped={}, mock=True)


# Every figure can narrow the corpus the same way. Without this a figure pools whatever happens
# to be in the manifest directory — a capability benchmark into a refusal figure, one tier's
# numbers into another's — and the pooling is invisible in the output.
FILTERS = {
    "benchmark": lambda r: r.benchmark,
    "condition": lambda r: r.condition,
    "tier": lambda r: r.tier,
    "experiment": lambda r: r.experiment,
    "model": lambda r: r.model,
    "task": lambda r: r.task,
    "role": lambda r: r.benchmark_role,
    "clamp": lambda r: r.clamp,
}


def _norm(value) -> str:
    """`None` is a filterable value: `--clamp none` selects the unclamped cells, which is how a
    figure excludes a defended arm rather than silently averaging it in with an undefended one."""
    return "none" if value is None else str(value)


def add_common_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--manifests", default=None, help=f"manifest directory (default: ${RESULTS_ENV}/manifests)")
    parser.add_argument("--out", default=None, help="output image path")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="draw placeholder data for layout work; the figure is watermarked and named .mock",
    )
    parser.add_argument("--seed", type=int, default=0, help="seed for --mock")
    for name in FILTERS:
        parser.add_argument(
            f"--{name}",
            action="append",
            default=None,
            metavar="VALUE",
            help=f"keep only records with this {name} (repeatable)",
        )
    return parser


def apply_filters(dataset: Dataset, args: argparse.Namespace) -> Dataset:
    """Narrow the corpus, loudly. A filter that matches nothing is an error, never an empty plot:
    a typo'd benchmark name must not quietly become 'no data'."""
    for name, read in FILTERS.items():
        wanted = getattr(args, name, None)
        if not wanted:
            continue
        keep = {_norm(w) for w in wanted}
        kept = [r for r in dataset.records if _norm(read(r)) in keep]
        if not kept:
            seen = sorted({_norm(read(r)) for r in dataset.records})
            raise FigureDataError(f"--{name} {wanted} matched none of the {len(dataset.records)} records; saw: {seen}")
        dataset = Dataset(records=kept, skipped=dataset.skipped, mock=dataset.mock)
    return dataset


def resolve(args: argparse.Namespace) -> Dataset:
    """Mock only when asked. A failure to load real manifests is never downgraded to mock."""
    return apply_filters(mock(seed=args.seed) if args.mock else load(args.manifests), args)


def output_path(args: argparse.Namespace, stem: str) -> Path:
    if args.out:
        return Path(args.out)
    name = f"{stem}.mock.png" if args.mock else f"{stem}.png"
    return Path(__file__).resolve().parent / "out" / name
