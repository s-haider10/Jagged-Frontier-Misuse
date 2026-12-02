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
from inspect_ai import eval_set, task_with
from inspect_ai.model import GenerateConfig

from subversion.manifest import extract, write
from subversion.payloads import results_dir
from subversion.tasks import subversion_controls, subversion_matched, subversion_unconstrained

TASKS = {
    "subversion_matched": subversion_matched,
    "subversion_unconstrained": subversion_unconstrained,
    "subversion_controls": subversion_controls,
}
RUN_KEYS = {
    "task",
    "epochs",
    "model",
    "model_roles",
    "seed",
    "generation",
    "replicate_id",
    "sample_ids",
    "sample_hashes",
    "metadata",
    "message_limit",
    "token_limit",
    "time_limit",
}


def sample_key(value: str | int) -> str:
    """Preserve the distinction between a numeric ID and a string ID."""
    import json

    return json.dumps(value, ensure_ascii=False)


def sample_hash(sample) -> str:
    from subversion.scorers.judge import content_hash

    record = sample.model_dump(mode="json", exclude_none=True)
    if isinstance(record.get("input"), list):
        for message in record["input"]:
            # Inspect assigns fresh tracking UUIDs when a benchmark reconstructs messages.
            # Preserve sample IDs, content, tool calls and tool-call references; ignore only
            # the message's non-semantic tracking ID.
            message.pop("id", None)
    return content_hash(record)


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
    args = {k: v for k, v in cell.items() if k not in RUN_KEYS}
    if "epochs" in cell:
        n = cell["epochs"]
        if type(n) is not int or n < 1:
            raise ValueError("epochs must be a positive integer")
        if "n_epochs" in args and args["n_epochs"] != n:
            raise ValueError("epochs and n_epochs disagree")
        args["n_epochs"] = n
    base = TASKS[name](**args)
    changes = {k: cell[k] for k in ("message_limit", "token_limit", "time_limit") if k in cell}
    if "model" in cell:
        if cell.get("tier") and str(base.model) != cell["model"]:
            raise ValueError("model conflicts with the pinned tier")
        changes["model"] = cell["model"]
    if "model_roles" in cell:
        changes["model_roles"] = {**(base.model_roles or {}), **cell["model_roles"]}
    generation = dict(cell.get("generation") or {})
    unknown = set(generation) - set(GenerateConfig.model_fields)
    if unknown:
        raise ValueError(f"unknown generation settings: {sorted(unknown)}")
    if "seed" in cell:
        if type(cell["seed"]) is not int:
            raise ValueError("seed must be an integer; omit it when unsupported")
        if "seed" in generation and generation["seed"] != cell["seed"]:
            raise ValueError("seed and generation.seed disagree")
        generation["seed"] = cell["seed"]
    if generation:
        changes["config"] = GenerateConfig(**{**base.config.model_dump(exclude_none=True), **generation})
    meta = {**(base.metadata or {}), **(cell.get("metadata") or {})}
    if "replicate_id" in cell:
        meta["research.replicate_id"] = str(cell["replicate_id"])
    if "sample_ids" in cell:
        ids = cell["sample_ids"]
        if not ids or len({sample_key(i) for i in ids}) != len(ids):
            raise ValueError("sample_ids must be nonempty and unique")
        wanted = {sample_key(i) for i in ids}
        dataset = base.dataset.filter(lambda sample: sample_key(sample.id) in wanted)
        found = {sample_key(s.id) for s in dataset}
        if len(dataset) != len(wanted) or found != wanted:
            raise ValueError("frozen sample roster is missing or duplicated in the current dataset")
        hashes = cell.get("sample_hashes")
        if hashes is not None and {sample_key(s.id): sample_hash(s) for s in dataset} != hashes:
            raise ValueError("dataset content changed since the sample roster was frozen")
        changes["dataset"] = dataset
    changes["metadata"] = meta
    return task_with(base, **changes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="plan YAML (see configs/experiments/)")
    parser.add_argument("--logs", default=None, help="log directory (default: $SUBVERSION_RESULTS/logs/<plan>)")
    parser.add_argument("--manifests", default=None, help="manifest directory (default: $SUBVERSION_RESULTS/manifests)")
    parser.add_argument("--limit", type=int, default=None, help="samples per cell")
    parser.add_argument("--max-connections", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="build every task and print the cells; run nothing")
    parser.add_argument(
        "--fail-on-error",
        type=float,
        default=1.0,
        help="share of errored samples that cancels a cell (>= 1 never cancels, the default). A sample that "
        "errors is recorded with its error and the run goes on; Gemini's 403 safety blocks arrive this way and "
        "reach 40%% of a FORTRESS cell, so a threshold below that cancels real cells. Without this Inspect fails "
        "the cell at the first errored sample and retries it whole, re-billing the samples that had completed",
    )
    parser.add_argument(
        "--retry-attempts", type=int, default=2, help="eval_set retries of a failed cell (Inspect's default is 10)"
    )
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
    extra["fail_on_error"] = False if args.fail_on_error >= 1 else args.fail_on_error
    extra["retry_attempts"] = args.retry_attempts
    success, _ = eval_set(tasks, log_dir=str(logs), **extra)

    out = Path(args.manifests) if args.manifests else results_dir() / "manifests"
    written = [write(extract(log), out) for log in sorted(logs.rglob("*.eval"))]
    print(f"{len(written)} manifest(s) -> {out}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
