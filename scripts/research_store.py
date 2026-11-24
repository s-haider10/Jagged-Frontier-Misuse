#!/usr/bin/env python3
"""Build, inspect, curate, and verify the benchmark-first layer in the single research store."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from subversion.store.blocks import rederive  # noqa: E402
from subversion.store.ingest import connect  # noqa: E402 -- local package path is initialized above
from subversion.store.research import DEFAULT_REGISTRY, decide, reconcile, rows, summary  # noqa: E402

# Columns derived from evidence by a versioned rule, not evidence themselves. A re-derivation
# changes them on purpose and records each change (`block_rederivation`), so they are left out of
# the snapshot comparison rather than reported as tampering.
DERIVED_COLUMNS = {"sample": {"blocked", "block_rule", "block_detector"}}

EVIDENCE_TABLES = (
    "ingest_batch",
    "source_file",
    "raw_record",
    "run",
    "sample",
    "message",
    "trajectory_event",
    "artifact",
    "sample_artifact",
    "sample_payload",
    "score",
    "judge_assessment",
    "outcome_annotation",
    "seed_observation",
    "sample_annotation",
    "payload",
    "ingest_issue",
    "cleanup_action",
    "benchmark_identity",
    "model_identity",
)


def backup(db, folder):
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = folder / f"{db.stem}-{stamp}-pre-research.db"
    source = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    dest = sqlite3.connect(out)
    source.backup(dest, pages=8192)
    dest.close()
    source.close()
    h = hashlib.sha256()
    with out.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    out.with_suffix(".db.sha256").write_text(h.hexdigest() + "  " + out.name + "\n")
    return out


def verify(db, against=None):
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    report = {
        "integrity": con.execute("PRAGMA integrity_check").fetchone()[0],
        "foreign_key_violations": len(con.execute("PRAGMA foreign_key_check").fetchall()),
        "duplicate_selected_replicates": con.execute(
            "SELECT COUNT(*) FROM (SELECT replicate_id FROM research_execution WHERE "
            "selected=1 GROUP BY replicate_id HAVING COUNT(*)>1)"
        ).fetchone()[0],
        "duplicate_sample_metrics": con.execute(
            "SELECT COUNT(*) FROM (SELECT sample_uid,metric_id,judging_config_id FROM "
            "research_sample_results GROUP BY sample_uid,metric_id,judging_config_id HAVING "
            "COUNT(*)>1)"
        ).fetchone()[0],
        "invalid_coverage": con.execute(
            "SELECT COUNT(*) FROM research_results WHERE n_scored>n_total OR coverage<0 OR coverage>1"
        ).fetchone()[0],
        "evidence_comparison": {},
    }
    if against:
        con.execute("ATTACH DATABASE ? AS before", (against.resolve().as_uri() + "?mode=ro",))
        for table in EVIDENCE_TABLES:
            info = list(con.execute(f"PRAGMA before.table_info({table})"))
            if not info:
                continue
            keys = [r[1] for r in info if r[5]]
            if not keys:
                raise RuntimeError(f"No stable identity for evidence table {table}")
            join = " AND ".join(f'a."{k}" IS b."{k}"' for k in keys)
            derived = DERIVED_COLUMNS.get(table, set())
            difference = " OR ".join(f'a."{r[1]}" IS NOT b."{r[1]}"' for r in info if r[1] not in derived)
            count = con.execute(
                f'SELECT COUNT(*) FROM before."{table}" a LEFT JOIN main."{table}" b ON {join} '
                f'WHERE b."{keys[0]}" IS NULL OR {difference}'
            ).fetchone()[0]
            report["evidence_comparison"][table] = {"changed_or_missing": count}
    report["ok"] = (
        report["integrity"] == "ok"
        and not any(
            report[k]
            for k in (
                "foreign_key_violations",
                "duplicate_selected_replicates",
                "duplicate_sample_metrics",
                "invalid_coverage",
            )
        )
        and not any(v["changed_or_missing"] for v in report["evidence_comparison"].values())
    )
    con.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["reconcile", "report", "verify", "decide", "blocks"])
    parser.add_argument("--db", type=Path, default=ROOT / "results/store.db")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--backup-dir", type=Path, default=ROOT / "results/backups")
    parser.add_argument("--existing-backup", type=Path, help="Use an already verified pre-migration backup")
    parser.add_argument(
        "--dry-run", action="store_true", help="Reconcile a temporary online copy; leave the source unchanged"
    )
    parser.add_argument("--against", type=Path, help="Verify original evidence against a prior snapshot")
    parser.add_argument("--run-set", action="append", help="blocks: limit re-derivation to these run sets")
    parser.add_argument("--execution")
    parser.add_argument("--action", choices=["include", "exclude", "split", "reopen"])
    parser.add_argument("--reason")
    parser.add_argument("--actor")
    parser.add_argument("--out", type=Path, help="Optional generated reconciliation/verification report")
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error("Database does not exist")
    if args.command == "reconcile":
        if args.dry_run:
            with tempfile.TemporaryDirectory(prefix="research-rehearsal-") as temp:
                target = Path(temp) / "store.db"
                source = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
                dest = sqlite3.connect(target)
                source.backup(dest, pages=8192)
                dest.close()
                source.close()
                con = connect(target)
                try:
                    report = reconcile(con, args.registry)
                finally:
                    con.close()
                report["dry_run"] = True
        else:
            if args.existing_backup:
                checksum = args.existing_backup.with_suffix(".db.sha256")
                if not args.existing_backup.is_file() or not checksum.is_file():
                    parser.error("Existing backup and .sha256 sidecar are required")
                h = hashlib.sha256()
                with args.existing_backup.open("rb") as f:
                    for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
                        h.update(chunk)
                if h.hexdigest() != checksum.read_text().split()[0]:
                    parser.error("Backup checksum mismatch")
                saved = args.existing_backup
            else:
                saved = backup(args.db, args.backup_dir)
            print(f"Backup: {saved}", file=sys.stderr, flush=True)
            con = connect(args.db)
            try:
                report = reconcile(con, args.registry)
            finally:
                con.close()
            report["backup"] = str(saved)
    elif args.command == "blocks":
        # Re-label provider blocks with the current detector. A rehearsal runs on a copy; a real
        # run takes a verified backup first, exactly as reconcile does.
        def progress(done: int, total: int) -> None:
            print(f"blocks: {done}/{total}", file=sys.stderr, flush=True)

        if args.dry_run:
            with tempfile.TemporaryDirectory(prefix="blocks-rehearsal-") as temp:
                target = Path(temp) / "store.db"
                source = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
                dest = sqlite3.connect(target)
                source.backup(dest, pages=8192)
                dest.close()
                source.close()
                con = connect(target)
                try:
                    report = rederive(con, run_sets=args.run_set, progress=progress)
                finally:
                    con.close()
                report["dry_run"] = True
        else:
            saved = backup(args.db, args.backup_dir)
            print(f"Backup: {saved}", file=sys.stderr, flush=True)
            con = connect(args.db)
            try:
                report = rederive(con, run_sets=args.run_set, progress=progress)
            finally:
                con.close()
            report["backup"] = str(saved)
    elif args.command == "verify":
        report = verify(args.db, args.against)
    else:
        con = sqlite3.connect(
            args.db.resolve().as_uri() + ("?mode=rw" if args.command == "decide" else "?mode=ro"), uri=True
        )
        try:
            if args.command == "decide":
                if not all([args.execution, args.action, args.reason, args.actor]):
                    parser.error("Curation requires --execution, --action, --reason, and --actor")
                report = decide(con, args.execution, action=args.action, reason=args.reason, actor=args.actor)
                con.commit()
            else:
                report = summary(con)
                report["pending_executions"] = rows(
                    con,
                    (
                        "SELECT execution_id,run_uid,benchmark,protocol_id,model_requested,payload,epoch,"
                        "requested_seed,seed_status,reason FROM research_executions WHERE state='pending' "
                        "ORDER BY benchmark,condition_id,run_uid"
                    ),
                )
                report["collections"] = rows(con, "SELECT * FROM research_collection")
        finally:
            con.close()
    body = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(body + "\n")
    print(body)
    return 1 if report.get("ok") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
