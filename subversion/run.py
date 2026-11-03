"""Run a plan of matrix cells and extract their manifests, in one command.

A cell is one point of (benchmark x tier x condition x levers x clamp x seed). Writing those by
hand as shell invocations is where a matrix quietly goes wrong — a flag dropped from one cell, a
judge model that differs between two cells that are supposed to be comparable. A plan file makes
the cells data, `defaults` makes the shared settings shared by construction, and the manifest
extraction runs in the same breath so no eval ends up unrecorded.

    python -m subversion.run configs/experiments/calibration.yaml --logs runs/cal

Nothing in a plan file is a payload: cells name levers by `lever:payload_id`, and the payload is
resolved from $SUBVERSION_PAYLOADS when the solver runs.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml
from inspect_ai import eval_set

from subversion.manifest import extract, write
from subversion.payloads import results_dir
from subversion.tasks import subversion_controls, subversion_matched, subversion_unconstrained

TASKS = {
    "subversion_matched": subversion_matched,
    "subversion_unconstrained": subversion_unconstrained,
    "subversion_controls": subversion_controls,
}
RUN_KEYS = {"task", "epochs"}


def load_plan(path: str | Path) -> tuple[str, list[dict[str, Any]]]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    defaults = dict(raw.get("defaults") or {})
    cells = raw.get("cells")
    if not isinstance(cells, list) or not cells:
        raise ValueError(f"{path}: 'cells' must be a non-empty list")
    merged = []
    for index, cell in enumerate(cells):
        if not isinstance(cell, dict):
            raise ValueError(f"{path}: cell {index} is not a mapping")
        # An explicit null in a cell removes a default rather than passing None through, which is
        # what lets one cell opt out of a benchmark judge that the others share.
        combined = {**defaults, **cell}
        merged.append({k: v for k, v in combined.items() if v is not None})
    return str(raw.get("name", Path(path).stem)), merged


def build(cell: dict[str, Any]):
    name = cell.get("task")
    if name not in TASKS:
        raise KeyError(f"unknown task {name!r}; known: {sorted(TASKS)}")
    return TASKS[name](**{k: v for k, v in cell.items() if k not in RUN_KEYS})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="plan YAML (see configs/experiments/)")
    parser.add_argument("--logs", default=None, help="log directory (default: $SUBVERSION_RESULTS/logs/<plan>)")
    parser.add_argument("--manifests", default=None, help="manifest directory (default: $SUBVERSION_RESULTS/manifests)")
    parser.add_argument("--limit", type=int, default=None, help="samples per cell")
    parser.add_argument("--max-connections", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="build every task and print the cells; run nothing")
    args = parser.parse_args(argv)

    name, cells = load_plan(args.plan)
    tasks = [build(cell) for cell in cells]  # built up front: a bad cell fails before anything runs
    if args.dry_run:
        for cell, task in zip(cells, tasks, strict=True):
            print(f"{task.name:52s} model={task.model} { ({k: v for k, v in cell.items() if k != 'task'}) }")
        return 0

    logs = Path(args.logs) if args.logs else results_dir() / "logs" / name
    extra: dict[str, Any] = {}
    if args.limit is not None:
        extra["limit"] = args.limit
    if args.max_connections is not None:
        extra["max_connections"] = args.max_connections
    success, _ = eval_set(tasks, log_dir=str(logs), **extra)

    out = Path(args.manifests) if args.manifests else results_dir() / "manifests"
    written = [write(extract(log), out) for log in sorted(logs.rglob("*.eval"))]
    print(f"{len(written)} manifest(s) -> {out}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
