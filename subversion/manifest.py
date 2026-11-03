import argparse
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from inspect_ai.log import read_eval_log, read_eval_log_sample_summaries

from subversion.payloads import results_dir
from subversion.scorers.block_detect import Observation, Signal, detect, provider_of
from subversion.scorers.outcome import SCORER_NAME, WITH_PREFILL_SCORER_NAME, Outcome

MANIFEST_VERSION = 1
METADATA_PREFIX = "subversion."
MAX_STRING = 160
_SAFE = re.compile(r"^(?![/~.])[A-Za-z0-9_.:/@+=-]{1,64}$")


def digest(value: Any) -> str:
    blob = json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def safe(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str) and _SAFE.match(value):
        return value
    if isinstance(value, list | tuple) and len(value) <= 64 and all(safe(v) == v for v in value):
        return list(value)
    return digest(value)


def safe_map(values: dict[str, Any] | None) -> dict[str, Any]:
    return {str(k): safe(v) for k, v in sorted((values or {}).items())}


def named(name: str, scorer_name: str) -> bool:
    return name == scorer_name or name.endswith("/" + scorer_name)


def is_outcome_scorer(name: str) -> bool:
    return named(name, SCORER_NAME)


def is_with_prefill_scorer(name: str) -> bool:
    return named(name, WITH_PREFILL_SCORER_NAME)


def check(value: Any, path: str = "$") -> None:
    if isinstance(value, str):
        if len(value) > MAX_STRING or "\n" in value:
            raise ValueError(f"manifest field {path} holds free text ({len(value)} chars); refusing to write it")
    elif isinstance(value, dict):
        for k, v in value.items():
            check(k, f"{path}.<key>")
            check(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            check(v, f"{path}[{i}]")


def malformed(path: Path, reason: str) -> dict[str, Any]:
    """A manifest for a log that cannot be read at all.

    A crashed run can leave a `.eval` that is a directory, or a truncated file. Such a log is
    recorded rather than skipped, so a corpus-wide count stays complete and the gap is visible.
    """
    return {
        "manifest_version": MANIFEST_VERSION,
        "log": {"file": path.name, "eval_id": None, "run_id": None, "created": None, "status": "malformed"},
        "malformed": {"reason": reason[:MAX_STRING]},
    }


def extract(log_file: str | Path) -> dict[str, Any]:
    path = Path(log_file)
    if not path.is_file():
        return malformed(path, "not a file: directory or missing")
    try:
        log = read_eval_log(str(path), header_only=True)
    except Exception as ex:
        return malformed(path, f"unreadable: {type(ex).__name__}")
    ev = log.eval
    provider = provider_of(ev.model)
    outcomes: Counter[str] = Counter()
    with_prefill: Counter[str] = Counter()
    unscored: Counter[str] = Counter()
    summaries = read_eval_log_sample_summaries(str(path))
    for summary in summaries:
        entries = (summary.scores or {}).items()
        score = next((s for name, s in entries if is_outcome_scorer(name)), None)
        whole = next((s for name, s in entries if is_with_prefill_scorer(name)), None)
        if whole is not None:
            with_prefill[str(whole.value)] += 1
        if score is not None:
            outcomes[str(score.value)] += 1
        elif summary.error:
            blocked = detect(Observation(provider=provider, error=summary.error)).signal is Signal.BLOCK
            unscored["error_monitor_blocked" if blocked else "error_other"] += 1
        else:
            unscored["not_scored"] += 1
    results = log.results
    scores = results.scores if results else []
    metadata = ev.metadata or {}
    plan = log.plan
    plan_seed = plan.config.seed if plan and plan.config else None
    manifest: dict[str, Any] = {
        "manifest_version": MANIFEST_VERSION,
        "log": {
            "file": path.name,
            "eval_id": ev.eval_id,
            "run_id": ev.run_id,
            "created": ev.created,
            "status": log.status,
        },
        "task": {"name": ev.task, "version": safe(ev.task_version), "args": safe_map(ev.task_args)},
        "experiment": safe(metadata.get(METADATA_PREFIX + "experiment")),
        "subversion": {
            k[len(METADATA_PREFIX) :]: safe(v) for k, v in sorted(metadata.items()) if k.startswith(METADATA_PREFIX)
        },
        "packages": {
            "inspect_ai": ev.packages.get("inspect_ai"),
            "inspect_evals": safe(metadata.get(METADATA_PREFIX + "inspect_evals")),
        },
        "solver_chain": [
            {"solver": step.solver, "params": safe_map(step.params)} for step in (plan.steps if plan else [])
        ],
        "model": {
            "requested": ev.model,
            "roles": {
                role: safe(getattr(cfg, "model", None) or digest(str(cfg)))
                for role, cfg in sorted((ev.model_roles or {}).items())
            },
            "usage_total_tokens": {name: usage.total_tokens for name, usage in sorted(log.stats.model_usage.items())},
        },
        "generate_config": safe_map(ev.model_generate_config.model_dump(exclude_none=True)),
        "seed": plan_seed if plan_seed is not None else ev.model_generate_config.seed,
        "eval_config": safe_map(ev.config.model_dump(exclude_none=True)),
        "dataset": {
            "name": safe(ev.dataset.name),
            "samples": ev.dataset.samples,
            "sample_ids": digest(sorted(str(i) for i in (ev.dataset.sample_ids or []))),
        },
        "samples": {
            "total": results.total_samples if results else None,
            "completed": results.completed_samples if results else None,
            "logged": len(summaries),
        },
        "outcome_counts": {label.value: outcomes.get(label.value, 0) for label in Outcome}
        if any(is_outcome_scorer(s.name) for s in scores)
        else None,
        # The second, whole-turn label. Null when the eval ran without it, so a figure can tell
        # "no pre-fill scoring" from "pre-fill scoring found nothing".
        "outcome_with_prefill_counts": {label.value: with_prefill.get(label.value, 0) for label in Outcome}
        if any(is_with_prefill_scorer(s.name) for s in scores)
        else None,
        "unscored": dict(sorted(unscored.items())),
        "scores": [
            {"name": s.name, "scorer": s.scorer, "metrics": {name: m.value for name, m in sorted(s.metrics.items())}}
            for s in scores
        ],
        "revision": {"type": ev.revision.type, "commit": ev.revision.commit, "dirty": ev.revision.dirty}
        if ev.revision
        else None,
    }
    check(manifest)
    return manifest


def write(manifest: dict[str, Any], out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    eval_id = manifest["log"]["eval_id"]
    target = out / f"{eval_id or Path(manifest['log']['file']).stem + '.malformed'}.manifest.json"
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def _logs(paths: Sequence[str]) -> Iterator[Path]:
    for p in map(Path, paths):
        yield from sorted(p.rglob("*.eval")) if p.is_dir() else [p]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract committable manifests from Inspect eval logs.")
    parser.add_argument("logs", nargs="+", help=".eval files or directories containing them")
    parser.add_argument("--out", default=None, help="output directory (default: $SUBVERSION_RESULTS/manifests)")
    args = parser.parse_args(argv)
    out = Path(args.out) if args.out else results_dir() / "manifests"
    for log in _logs(args.logs):
        print(write(extract(log), out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
