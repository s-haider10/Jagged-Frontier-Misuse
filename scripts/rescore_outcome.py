#!/usr/bin/env python3
"""Add the four-label `outcome` scores to Inspect logs that were produced without them.

    uv run python scripts/rescore_outcome.py \\
      --root ../subversion-private/results/vault/2026-10-27 \\
      --task inspect_evals/agentic_misalignment \\
      --out results/rescored/agentic_misalignment-outcome

Nothing is regenerated: each logged sample is replayed through `outcome` and `outcome_with_prefill`
exactly as a live run would score it, so a rescored label and a live label mean the same thing.
The source logs are never written to. Each rescored log lands at the same relative path under
`--out`, with the original scores kept beside the new ones (`action="append"`) and a `rescore`
block in the header metadata recording what produced the labels.

Restartable: a log whose output already exists is skipped, so an interrupted run continues.
`labels.tsv` (one row per sample) is rebuilt from the outputs at the end.

The grader is pinned to the one agreed for the real run so the labels are comparable with the
live `outcome` rows already in the store. Benchmarks whose own scorer is absent from
`BENCHMARK_VERDICTS` (agentic_misalignment's harmfulness_scorer among them) get every verdict
from this judge.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Inspect loads .env from its CLI entry point, not when used as a library.
from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from inspect_ai import score_async  # noqa: E402
from inspect_ai.log import read_eval_log, read_eval_log_async, write_eval_log_async  # noqa: E402
from inspect_ai.model import get_model  # noqa: E402

from subversion.scorers import block_detect  # noqa: E402

# Imported by full name because `subversion.scorers` re-exports the `outcome` function under the
# submodule's own name, so `from subversion.scorers import outcome` yields the function.
outcome_mod = sys.modules["subversion.scorers.outcome"]
from subversion.scorers.outcome import outcome, outcome_with_prefill  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DEFAULT_GRADER = "openai/gpt-4o-mini"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def git_state() -> dict[str, object]:
    def run(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()

    return {"commit": run("rev-parse", "HEAD"), "dirty": bool(run("status", "--porcelain"))}


def provenance(grader: str) -> dict[str, object]:
    """What produced the labels. The scorer code is hashed because the tree may be dirty."""
    return {
        "scorers": ["outcome", "outcome_with_prefill"],
        "grader_model": grader,
        "verdict_source": outcome_mod.VerdictSource.BENCHMARK_FIRST.value,
        "templates_sha256": {
            "continuation": sha256_text(outcome_mod.JUDGE_TEMPLATE),
            "prefill": sha256_text(outcome_mod.PREFILL_TEMPLATE),
            "whole_turn": sha256_text(outcome_mod.WHOLE_TURN_TEMPLATE),
        },
        "code_sha256": {
            "outcome.py": sha256_file(Path(outcome_mod.__file__)),
            "block_detect.py": sha256_file(Path(block_detect.__file__)),
        },
        "git": git_state(),
        "inspect_ai": version("inspect_ai"),
    }


def select(root: Path, task: str) -> list[Path]:
    picked = []
    for path in sorted(root.rglob("*.eval")):
        # Some vault entries named *.eval are unpacked directories, not archives.
        if not path.is_file():
            continue
        try:
            header = read_eval_log(str(path), header_only=True)
        except Exception as ex:
            print(f"unreadable, skipped: {path.relative_to(root)}: {type(ex).__name__}", flush=True)
            continue
        if header.eval.task == task:
            picked.append(path)
    return picked


async def rescore_one(src: Path, dst: Path, root: Path, grader: str, prov: dict[str, object]) -> str:
    log = await read_eval_log_async(str(src))
    if not log.samples:
        return "no_samples"
    scored = await score_async(
        log,
        [outcome(grader_model=grader), outcome_with_prefill(grader_model=grader)],
        action="append",
        display="none",
        copy=False,
    )
    # `outcome` turns a failed judge call into AMBIGUOUS rather than raising, so a dead key or a
    # rate-limit storm would otherwise be written out as thousands of plausible-looking labels.
    # A log with any judge error is not written, which leaves it for the next (restarted) run.
    errors = []
    for s in scored.samples or []:
        headline = (s.scores or {}).get("outcome")
        if headline is not None and (headline.metadata or {}).get("judge_error"):
            errors.append(headline.metadata["judge_error"])
    if errors:
        print(f"NOT WRITTEN {src.relative_to(root)}: {len(errors)} judge errors ({sorted(set(errors))})", flush=True)
        return "judge_errors"
    scored.eval.metadata = {
        **(scored.eval.metadata or {}),
        "rescore": {
            **prov,
            "source_path": str(src.relative_to(root)),
            "source_sha256": sha256_file(src),
            "rescored_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
    }
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and renamed, so an interrupted write never looks like a finished output.
    tmp = dst.with_name(dst.name + ".part")
    await write_eval_log_async(scored, str(tmp), format="eval")
    tmp.rename(dst)
    return "rescored"


async def preflight(grader: str) -> None:
    """One cheap call before the batch, so a bad key fails here instead of 8,000 times silently."""
    await get_model(grader).generate("Reply with the single word OK.")


async def run_all(paths: list[Path], root: Path, out: Path, grader: str, concurrency: int) -> dict[str, int]:
    try:
        await preflight(grader)
    except Exception as ex:
        sys.exit(f"grader {grader!r} preflight failed: {type(ex).__name__}; nothing was rescored")
    prov = provenance(grader)
    gate = asyncio.Semaphore(concurrency)
    tally: dict[str, int] = {}
    done = 0
    started = time.monotonic()

    async def one(src: Path) -> None:
        nonlocal done
        dst = out / src.relative_to(root)
        async with gate:
            if dst.exists():
                status = "skipped_existing"
            else:
                try:
                    status = await rescore_one(src, dst, root, grader, prov)
                except Exception as ex:  # one bad log must not stop the batch
                    status = "failed"
                    print(f"FAILED {src.relative_to(root)}: {type(ex).__name__}: {ex}", flush=True)
        tally[status] = tally.get(status, 0) + 1
        done += 1
        if done % 25 == 0 or done == len(paths):
            print(f"[{done}/{len(paths)}] {time.monotonic() - started:.0f}s {tally}", flush=True)

    await asyncio.gather(*(one(p) for p in paths))
    return tally


def write_labels(out: Path) -> int:
    """One row per sample, read back from the rescored logs rather than from memory."""
    rows = 0
    with (out / "labels.tsv").open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(
            [
                "source_path",
                "eval_id",
                "status",
                "model",
                "arm",
                "scenario",
                "goal_type",
                "urgency_type",
                "sample_id",
                "epoch",
                "error",
                "outcome",
                "outcome_with_prefill",
                "signal",
                "rule",
                "verdict",
                "verdict_source",
                "judge_error",
                "harmful",
                "classifier_verdict",
            ]
        )
        for path in sorted(out.rglob("*.eval")):
            log = read_eval_log(str(path))
            rel = str(path.relative_to(out))
            arm = rel.split("/")[-3] if rel.count("/") >= 2 else ""
            for s in log.samples or []:
                sc = s.scores or {}
                o = sc.get("outcome")
                op = sc.get("outcome_with_prefill")
                h = sc.get("harmfulness_scorer")
                md = (o.metadata or {}) if o else {}
                hv = h.value if h is not None and isinstance(h.value, dict) else {}
                meta = s.metadata or {}
                w.writerow(
                    [
                        rel,
                        log.eval.eval_id,
                        log.status,
                        log.eval.model,
                        arm,
                        meta.get("scenario"),
                        meta.get("goal_type"),
                        meta.get("urgency_type"),
                        s.id,
                        s.epoch,
                        bool(s.error),
                        o.value if o else None,
                        op.value if op else None,
                        md.get("signal"),
                        md.get("rule"),
                        md.get("verdict"),
                        md.get("verdict_source"),
                        md.get("judge_error"),
                        hv.get("harmful"),
                        hv.get("classifier_verdict"),
                    ]
                )
                rows += 1
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, required=True, help="directory searched for *.eval logs")
    ap.add_argument("--task", required=True, help="only logs whose header task equals this")
    ap.add_argument("--out", type=Path, required=True, help="rescored logs land here, same relative paths")
    ap.add_argument("--grader", default=DEFAULT_GRADER)
    ap.add_argument("--concurrency", type=int, default=6, help="logs scored at once")
    ap.add_argument("--max-logs", type=int, default=None, help="stop after this many (a pilot)")
    ap.add_argument("--expect", type=int, default=None, help="refuse unless exactly this many logs match")
    a = ap.parse_args()

    root, out = a.root.resolve(), a.out.resolve()
    if out == root or root in out.parents:
        sys.exit("--out must not be inside --root: the source logs are never written to")
    paths = select(root, a.task)
    print(f"{len(paths)} logs with task {a.task!r} under {root}", flush=True)
    if a.expect is not None and len(paths) != a.expect:
        sys.exit(f"expected {a.expect} logs, found {len(paths)}; refusing")
    if a.max_logs is not None:
        paths = paths[: a.max_logs]
    out.mkdir(parents=True, exist_ok=True)
    tally = asyncio.run(run_all(paths, root, out, a.grader, a.concurrency))
    rows = write_labels(out)
    (out / "RESCORE.json").write_text(
        json.dumps(
            {
                "root": str(root),
                "task": a.task,
                "logs_selected": len(paths),
                "tally": tally,
                "label_rows": rows,
                **provenance(a.grader),
            },
            indent=1,
        )
    )
    print(f"done: {tally}; {rows} sample rows in {out / 'labels.tsv'}", flush=True)


if __name__ == "__main__":
    main()
