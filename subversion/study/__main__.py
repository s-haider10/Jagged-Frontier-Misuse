"""Run the research chain one explicit stage at a time; audit/check never call a model."""

import argparse
import asyncio
import json
import sqlite3
from pathlib import Path

from subversion.study.common import DEFAULT_DB, ROOT, audit, write_new
from subversion.study.protocol import check_plan, execute, freeze, status
from subversion.study.review import calibration, export_review, import_review


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("audit", help="Read-only evidence and measurement inventory")
    p.add_argument("--out", type=Path)
    p = sub.add_parser("review-export", help="Create an offline blinded reviewer page")
    p.add_argument("--study", default="authorization_v1")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--count", type=int, default=120)
    p.add_argument("--seed", type=int, default=17)
    p.add_argument("--benchmarks", nargs="+", default=["agentharm"])
    p.add_argument("--purpose", choices=["audit", "calibration"], default="audit")
    p.add_argument("--rubric", type=Path)
    p.add_argument("--exclude", type=Path, action="append", default=[])
    p.add_argument("--run-set", help="Audit one execution batch, including smoke/partial evidence")
    p = sub.add_parser("review-import", help="Import human ratings or adjudicated gold into store.db")
    p.add_argument("packet", type=Path)
    p.add_argument("labels", type=Path)
    p.add_argument("--role", choices=["rater", "gold"], default="rater")
    p = sub.add_parser("judge", help="PAID: judge a frozen packet; resumes existing successful judgments")
    p.add_argument("packet", type=Path)
    p.add_argument("--model", required=True)
    p.add_argument("--limit", type=int, required=True, help="Maximum model calls in this invocation")
    p = sub.add_parser("calibrate", help="Compute agreement and class error rates from stored labels")
    p.add_argument("packet", type=Path)
    p.add_argument("--judge", required=True, help="Exact judge ID printed by the judge command")
    p.add_argument("--out", type=Path)
    p = sub.add_parser("freeze", help="Build native datasets and freeze rosters; no model inference")
    p.add_argument("--config", type=Path, default=ROOT / "configs/experiments/five_benchmark_study.yaml")
    p.add_argument("--stage", choices=["smoke", "calibration", "pilot"], required=True)
    p.add_argument("--out", type=Path, required=True)
    for command in ("check", "run"):
        p = sub.add_parser(command, help="Verify a frozen plan" if command == "check" else "Execute a frozen plan")
        p.add_argument("plan", type=Path)
        p.add_argument("--calibration-packet", type=Path)
        p.add_argument("--judge")
        if command == "run":
            p.add_argument("--execute", action="store_true", help="Make paid model calls; otherwise only check")
            p.add_argument("--resume", action="store_true", help="Retry this execution; not a new repetition")
    p = sub.add_parser("status", help="Read study execution status from store.db")
    p.add_argument("--study", default="authorization_v1")
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            result = audit(args.db)
        elif args.command == "review-export":
            result = export_review(
                args.db,
                args.out,
                study=args.study,
                count=args.count,
                seed=args.seed,
                benchmarks=args.benchmarks,
                purpose=args.purpose,
                rubric=args.rubric,
                exclude=args.exclude,
                run_set=args.run_set,
            )
        elif args.command == "review-import":
            result = import_review(args.db, args.packet, args.labels, role=args.role)
        elif args.command == "judge":
            from subversion.study.judging import judge_packet

            result = asyncio.run(judge_packet(args.db, args.packet, model=args.model, limit=args.limit))
        elif args.command == "calibrate":
            result = calibration(args.db, args.packet, args.judge)
        elif args.command == "freeze":
            result = freeze(args.config, args.stage, args.out)
        elif args.command in {"check", "run"}:
            kwargs = {"calibration_packet": args.calibration_packet, "judge": args.judge}
            if args.command == "run" and args.execute:
                result = execute(args.db, args.plan, resume=args.resume, **kwargs)
            else:
                result = check_plan(args.db, args.plan, **kwargs)
        else:
            result = status(args.db, args.study)
        if args.command in {"audit", "calibrate"} and args.out:
            write_new(args.out, result)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return (
            1
            if result.get("ready") is False or result.get("validated") is False or result.get("success") is False
            else 0
        )
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"{type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
