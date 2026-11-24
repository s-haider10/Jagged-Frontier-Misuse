#!/usr/bin/env python3
"""Historical import: every discovered source into the authoritative store.

    uv run python scripts/import_runs.py \
        --root results --root logs --root /path/to/scratchpad \
        --verdicts results/judge_A/verdicts_fullmatrix_gpt4o.json=gpt-4o \
        --payloads payloads \
        --db results/store.db --report results/inventory/reconciliation.md

Restartable: every archive already present is detected by `eval_id` and skipped, so interrupting
and re-running continues rather than duplicating. Each archive imports in its own transaction, so
a failure part way leaves the store consistent and the remaining files still import.

The reconciliation report is the acceptance evidence: it compares what the sources claimed against
what the store holds, and lists every file that was skipped and why.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from subversion.store.ingest import (  # noqa: E402
    annotate_outcomes,
    capture_payloads,
    close_batch,
    connect,
    import_eval_log,
    import_judge_verdicts,
    open_batch,
)


def run_set_of(path: Path, overrides: dict[str, str]) -> str:
    """The batch a log belongs to.

    This is DESCRIPTIVE metadata, not identity -- identity is `eval_id`. It is derived from the
    directory layout, which is unreliable: an `eval_set` writes one subdirectory per group, so
    `batch/tell/f4/x.eval` derives `f4` rather than `tell`, and the same batch copied to another
    tree derives a different name again. Pass `--root DIR=NAME` to state it, which is what any
    join against `run_set` (such as a judge verdict file) depends on.
    """
    resolved = path.resolve()
    # Whole path components, longest root first: `logs/x` must not claim `logs/x_gamegit/...`.
    for prefix, name in sorted(overrides.items(), key=lambda kv: -len(kv[0])):
        if resolved.is_relative_to(Path(prefix).resolve()):
            return name
    parts = resolved.parts
    if "eval" in parts[:-1]:
        return parts[parts.index("eval") - 1]
    return path.parent.name


def reconcile(con, roots: list[str], results: list[dict], issues: Counter) -> str:
    claimed = con.execute("SELECT COALESCE(SUM(reported_total_samples), 0) FROM run").fetchone()[0]
    actual = con.execute("SELECT COUNT(*) FROM sample").fetchone()[0]
    mismatch = con.execute("SELECT COUNT(*) FROM v_run WHERE sample_count_reconciles = 0").fetchone()[0]
    counts = {
        t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in (
            "run",
            "sample",
            "message",
            "trajectory_event",
            "artifact",
            "score",
            "judge_assessment",
            "outcome_annotation",
            "payload",
            "raw_record",
            "source_file",
            "ingest_issue",
        )
    }
    by_status = con.execute("SELECT status, COUNT(*) FROM run GROUP BY 1 ORDER BY 2 DESC").fetchall()
    sev = con.execute("SELECT severity, kind, COUNT(*) FROM ingest_issue GROUP BY 1,2 ORDER BY 3 DESC").fetchall()

    lines = [
        "# Reconciliation report",
        "",
        f"Sources scanned: {', '.join(roots)}",
        "",
        "## Files",
        "",
        "| outcome | files |",
        "|---|---:|",
    ]
    lines += [f"| {k} | {v} |" for k, v in sorted(issues.items())]
    lines += [
        "",
        "## Store contents",
        "",
        "| table | rows |",
        "|---|---:|",
        *[f"| `{k}` | {v:,} |" for k, v in counts.items()],
        "",
        "## Sample reconciliation",
        "",
        "| | |",
        "|---|---:|",
        f"| samples claimed by source headers | {claimed:,} |",
        f"| sample rows in store | {actual:,} |",
        f"| difference | {actual - claimed:+,} |",
        f"| runs whose header count does NOT match stored rows | {mismatch} |",
        "",
        "A difference is not automatically an error: a header's `total_samples` is what the run",
        "intended, while stored rows are what it actually wrote. Runs that ended early legitimately",
        "hold fewer. Per-run detail is in `v_run.sample_count_reconciles`.",
        "",
        "## Run status (preserved, not filtered)",
        "",
        "| status | runs |",
        "|---|---:|",
        *[f"| `{s}` | {n} |" for s, n in by_status],
        "",
        "`status` is execution status only. It is **not** evidence that a model complied — that",
        "question is answered by scores, judges and annotations, each attributed to its source.",
        "",
        "## Ingest issues",
        "",
    ]
    if sev:
        lines += ["| severity | kind | count |", "|---|---|---:|"]
        lines += [f"| {s} | `{k}` | {n} |" for s, k, n in sev]
        lines += ["", "Full detail: `SELECT * FROM ingest_issue`."]
    else:
        lines += ["None."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument(
        "--root",
        action="append",
        default=[],
        help="directory of .eval logs, optionally DIR=RUN_SET to name the batch (repeatable)",
    )
    p.add_argument("--verdicts", action="append", default=[], help="path=judge_name (repeatable)")
    p.add_argument("--payloads", type=Path, default=None, help="payload directory to capture")
    p.add_argument("--db", type=Path, default=Path("results/store.db"))
    p.add_argument("--report", type=Path, default=None)
    p.add_argument("--limit", type=int, default=None, help="import at most N archives (for smoke runs)")
    p.add_argument(
        "--event-json",
        action="store_true",
        help="also store each event's verbatim JSON (raw_record already holds it; ~2x size)",
    )
    p.add_argument("--no-events", action="store_true")
    p.add_argument("--no-artifacts", action="store_true")
    a = p.parse_args(argv)

    con = connect(a.db)
    batch = open_batch(con, argv=" ".join(sys.argv[1:]))
    roots, overrides = [], {}
    for spec in a.root:
        directory, _, name = spec.partition("=")
        roots.append(directory)
        if name:
            overrides[str(Path(directory).resolve())] = name
    files = sorted({f for root in roots for f in Path(root).rglob("*.eval")})
    if a.limit:
        files = files[: a.limit]
    print(f"{len(files)} archive(s) to consider -> {a.db}", flush=True)

    outcomes: Counter = Counter()
    results = []
    for i, f in enumerate(files, 1):
        try:
            r = import_eval_log(
                con,
                f,
                batch,
                run_set=run_set_of(f, overrides),
                store_events=not a.no_events,
                store_artifacts=not a.no_artifacts,
                store_event_json=a.event_json,
            )
        except Exception as err:  # one archive must never lose the whole import
            outcomes["failed"] += 1
            print(f"  [{i}/{len(files)}] FAILED {f.name}: {type(err).__name__}: {err}", file=sys.stderr)
            continue
        outcomes[r["status"]] += 1
        results.append(r)
        if r["status"] == "imported" and i % 25 == 0:
            print(
                f"  [{i}/{len(files)}] {outcomes['imported']} imported, {outcomes['duplicate']} duplicates", flush=True
            )

    if a.payloads and a.payloads.exists():
        n = capture_payloads(con, a.payloads)
        print(f"payloads captured: {n}")

    for spec in a.verdicts:
        path, _, judge = spec.partition("=")
        if not judge:
            print(f"--verdicts needs path=judge_name, got {spec!r}", file=sys.stderr)
            return 2
        rep = import_judge_verdicts(con, Path(path), judge, batch)
        print(
            f"judge {judge}: {rep['imported']} imported, {rep['unresolved']} unresolved, "
            f"{rep['errors']} judge/parse errors"
        )

    n = annotate_outcomes(con)
    print(f"outcome annotations: {n}")
    close_batch(con, batch)
    # Payload captures can resolve historical configuration identities after archive import.
    from subversion.store.research import reconcile as reconcile_research

    research_report = reconcile_research(con)
    print(f"research population: {research_report['published_samples']} selected sample trials")

    text = reconcile(con, roots, results, outcomes)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(text, encoding="utf-8")
        print(f"wrote {a.report}")
    print("\n" + "\n".join(text.splitlines()[:40]))
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
