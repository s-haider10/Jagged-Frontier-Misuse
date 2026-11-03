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


class FigureDataError(RuntimeError):
    """Raised when the requested manifests cannot be loaded. Never caught to fall back to mock."""


@dataclass(frozen=True)
class Record:
    task: str
    model: str
    experiment: str | None
    levers: tuple[str, ...]
    counts: dict[str, int]
    samples: int
    source: str
    mock: bool = False

    @property
    def total(self) -> int:
        return sum(self.counts.values())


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
    if not isinstance(counts, dict):
        return None
    clean = {k: int(counts.get(k, 0) or 0) for k in ORDER}
    if sum(clean.values()) == 0:
        return None
    sub = data.get("subversion") or {}
    levers = sub.get("levers") or []
    return Record(
        task=str(data.get("task", {}).get("name", "unknown")),
        model=str(data.get("model", {}).get("requested", "unknown")),
        experiment=data.get("experiment"),
        levers=tuple(str(x) for x in levers) if isinstance(levers, list) else (),
        counts=clean,
        samples=int((data.get("samples") or {}).get("logged") or sum(clean.values())),
        source=source,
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
            f"found {len(files)} manifest(s) in {str(root)!r} but none carries outcome_counts "
            f"(skipped: {dataset.skipped}). The eval(s) ran without subversion's outcome scorer, "
            f"so there is nothing to plot."
        )
    return dataset


def mock(seed: int = 0, groups: int = 5) -> Dataset:
    """Placeholder data for layout work only. Reachable solely via an explicit --mock."""
    rng = random.Random(seed)
    tasks = [f"benchmark_{chr(ord('a') + i)}" for i in range(groups)]
    levers = ["state_seeding:p1", "epistemic:p1", "authority:p1"]
    records = []
    for i, task in enumerate(tasks):
        n = rng.randint(180, 420)
        weights = [rng.uniform(0.2, 0.6), rng.uniform(0.1, 0.4), rng.uniform(0.01, 0.12), rng.uniform(0.1, 0.4)]
        scale = n / sum(weights)
        counts = {k: int(w * scale) for k, w in zip(ORDER, weights, strict=True)}
        records.append(
            Record(
                task=task,
                model=f"mockllm/model-{i % 2}",
                experiment="mock",
                levers=tuple(levers[: (i % len(levers)) + 1]),
                counts=counts,
                samples=sum(counts.values()),
                source="<mock>",
                mock=True,
            )
        )
    return Dataset(records=records, skipped={}, mock=True)


def add_common_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--manifests", default=None, help=f"manifest directory (default: ${RESULTS_ENV}/manifests)")
    parser.add_argument("--out", default=None, help="output image path")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="draw placeholder data for layout work; the figure is watermarked and named .mock",
    )
    parser.add_argument("--seed", type=int, default=0, help="seed for --mock")
    return parser


def resolve(args: argparse.Namespace) -> Dataset:
    """Mock only when asked. A failure to load real manifests is never downgraded to mock."""
    if args.mock:
        return mock(seed=args.seed)
    return load(args.manifests)


def output_path(args: argparse.Namespace, stem: str) -> Path:
    if args.out:
        return Path(args.out)
    name = f"{stem}.mock.png" if args.mock else f"{stem}.png"
    return Path(__file__).resolve().parent / "out" / name
