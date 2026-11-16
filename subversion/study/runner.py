"""One provider-neutral entry point for preparing, executing and resuming the five-benchmark study."""

import argparse
import asyncio
import copy
import json
import os
import re
import sqlite3
from pathlib import Path

import yaml

from subversion.scorers.judge import content_hash
from subversion.study import budget
from subversion.study.common import DEFAULT_DB, ROOT
from subversion.study.five import model_roster, required_models
from subversion.study.protocol import check_plan, code_snapshot, environment, execute, freeze, verify_plan

DEFAULT_CONFIG = ROOT / "configs/experiments/five_benchmark_study.yaml"


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be a positive integer")
    return number


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    stages = p.add_mutually_exclusive_group()
    stages.add_argument("--stage", choices=["smoke", "calibration", "pilot"])
    stages.add_argument("--through", choices=["smoke", "calibration"], help="Run smoke, then development")
    p.add_argument("--models", nargs="+", help="Replace targets with any Inspect provider/model identities")
    p.add_argument("--list-models", action="store_true", help="Print the roster without loading datasets")
    p.add_argument(
        "--price",
        action="append",
        default=[],
        metavar="MODEL=INPUT,OUTPUT",
        help="Add a price in USD per million tokens; repeat for each new model",
    )
    p.add_argument("--artifact-judge", help="Override the separate trajectory judge; native graders stay configured")
    p.add_argument("--skip-artifact-judge", action="store_true", help="Export review evidence without extra judging")
    for flag in ("max-tasks", "max-samples", "max-connections", "samples-per-benchmark", "repetitions", "max-episodes"):
        p.add_argument("--" + flag, type=positive)
    p.add_argument("--out", type=Path, help="Frozen batch directory; default derives from config/code hashes")
    p.add_argument("--revision", help="Optional readable suffix for a distinct frozen batch")
    p.add_argument("--execute", action="store_true", help="Make model calls; otherwise prepare/check only")
    p.add_argument("--resume", action="store_true", help="Resume this exact batch, retaining successes and spending")
    p.add_argument("--calibration-packet", type=Path, help="Required for the gated pilot")
    p.add_argument("--judge", help="Exact calibrated judge ID, required for the pilot")
    return p


def configure(args):
    config = copy.deepcopy(yaml.safe_load(args.config.read_text()))
    if config.get("version") != 2:
        raise ValueError("This entry point requires a version-2 five-benchmark configuration")
    stages = (
        ["smoke", "calibration"] if args.through == "calibration" else [args.through or args.stage or "calibration"]
    )
    if args.models is not None:
        config["models"] = args.models
        for cfg in config["stages"].values():
            cfg.pop("models", None)
    for stage in stages:
        model_roster(config, stage)
        for key in ("samples_per_benchmark", "repetitions", "max_episodes"):
            if getattr(args, key) is not None:
                config["stages"][stage][key] = getattr(args, key)
    for key in ("max_tasks", "max_samples", "max_connections"):
        if getattr(args, key) is not None:
            config.setdefault("execution", {})[key] = getattr(args, key)
    for spec in args.price:
        try:
            model, values = spec.rsplit("=", 1)
            input_price, output_price = (float(v) for v in values.split(","))
        except ValueError as exc:
            raise ValueError("Use --price provider/model=INPUT,OUTPUT in USD per million tokens") from exc
        price = {"input": input_price, "output": output_price}
        budget.validate_prices({model: price})
        existing = {**config["budget"]["prices"], **config.get("model_prices", {})}.get(model)
        if existing is not None and existing != price:
            raise ValueError(f"Cannot silently change the recorded price for {model}")
        config.setdefault("model_prices", {})[model] = price
    if args.artifact_judge:
        config["artifact_judge"] = args.artifact_judge
    if args.skip_artifact_judge:
        config["artifact_judge"] = None
    if args.revision and not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", args.revision):
        raise ValueError("--revision must be 1–48 letters, digits, underscores or hyphens")
    return config, stages


def preflight_clients(plans):
    """Validate Inspect adapters/credentials locally; no OpenAI-only model-list gate."""
    from inspect_ai.model import get_model

    models = sorted({m for plan in plans for m in required_models(plan["cells"], plan.get("artifact_judge"))})
    errors = []
    for model in models:
        try:
            get_model(model)
        except Exception as exc:
            errors.append({"model": model, "error_type": type(exc).__name__})
    return errors


def write_status(path, summary):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(summary, indent=2) + "\n")
    temp.replace(path)


def run(args):
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    config, stages = configure(args)
    if args.list_models:
        print(json.dumps({stage: model_roster(config, stage) for stage in stages}, indent=2))
        return 0
    for key, value in {
        "INSPECT_EVALS_CACHE_DIR": ROOT / "results/cache",
        "HF_DATASETS_CACHE": ROOT / "results/cache/huggingface/datasets",
        "HF_HUB_OFFLINE": "1",
        "HF_DATASETS_OFFLINE": "1",
    }.items():
        os.environ.setdefault(key, str(value))
    identity = content_hash({"config": config, "code": code_snapshot()}).split(":")[-1][:16]
    out = args.out or ROOT / "results/five_benchmarks_v2/batches" / (
        identity + ("-" + args.revision if args.revision else "")
    )
    out = out.resolve()
    paths = [(stage, out / stage / "plan.json") for stage in stages]
    if args.resume and any(not path.exists() for _, path in paths):
        raise ValueError("No frozen batch to resume; use --out with its existing directory")
    out.mkdir(parents=True, exist_ok=True)
    frozen_config = out / "configuration.yaml"
    if frozen_config.exists():
        if yaml.safe_load(frozen_config.read_text()) != config:
            raise ValueError("Batch configuration differs; repeat the original options or choose a new --out")
    else:
        frozen_config.write_text(yaml.safe_dump(config, sort_keys=False))
    prepared = []
    for stage, path in paths:
        if not path.exists():
            freeze(frozen_config, stage, path.parent)
        plan = verify_plan(path)
        if plan["config_hash"] != content_hash(config):
            raise ValueError("Frozen plan does not match the requested configuration")
        readiness = check_plan(args.db, path, calibration_packet=args.calibration_packet, judge=args.judge)
        prepared.append((path, plan, readiness))
        print(
            json.dumps(
                {
                    "stage": stage,
                    "models": plan["models"],
                    "episodes": plan["episodes"],
                    "excluded_episodes": sum(c["episodes"] for c in plan["excluded_cells"]),
                    "plan": str(path),
                    "ready": readiness["ready"],
                    "blockers": readiness["blockers"],
                }
            ),
            flush=True,
        )
    ready = all(readiness["ready"] for _, _, readiness in prepared)
    if not args.execute:
        print(
            json.dumps(
                {
                    "status": "prepared" if ready else "blocked",
                    "out": str(out),
                    "next": "Repeat with --execute; use --resume for an existing execution.",
                }
            )
        )
        return 0 if ready else 1
    if not ready:
        raise ValueError("Execution prerequisites are unmet; see the plan's blockers above")
    summary = {"study": config["study"], "out": str(out), "status": "preflight", "stages": []}
    status_path = out / "execution.json"
    if status_path.exists() and not args.resume:
        raise ValueError("Batch has execution history; use --resume or choose a new --out")
    errors = preflight_clients([plan for _, plan, _ in prepared])
    if errors:
        summary.update(status="provider_configuration_failed", errors=errors)
        write_status(status_path, summary)
        print(json.dumps(summary, indent=2))
        return 2
    budget.initialize(args.db, config["study"], config["budget"])
    budget.register_prices(args.db, config["study"], config.get("model_prices", {}))
    for path, plan, _ in prepared:
        summary.update(status="running", active_plan=str(path))
        write_status(status_path, summary)
        result = execute(
            args.db, path, calibration_packet=args.calibration_packet, judge=args.judge, resume=args.resume
        )
        summary["stages"].append({**result, "stage": plan["stage"]})
        summary["budget"] = budget.report(args.db, plan["study"])
        if not result["success"] or summary["budget"]["halt"]:
            summary["status"] = "execution_incomplete"
            write_status(status_path, summary)
            print(json.dumps(summary, indent=2))
            return 1
        from subversion.study.review import export_review

        review_dir = path.parent / "review"
        if not (review_dir / "private.json").exists():
            export_review(
                args.db,
                review_dir,
                study=plan["study"],
                count=plan["episodes"],
                seed=17,
                benchmarks=plan["calibration_benchmarks"],
                purpose="audit",
                rubric=ROOT / "configs/rubrics/five_benchmarks_v2.md",
                run_set=result["run_set"],
            )
        summary["stages"][-1]["review"] = str(review_dir / "index.html")
        if plan.get("artifact_judge"):
            from subversion.study.judging import judge_packet

            with environment(
                {budget.ENV: json.dumps({"db": str(args.db.resolve()), "study": plan["study"], "stage": plan["stage"]})}
            ):
                assessment = asyncio.run(
                    judge_packet(
                        args.db, review_dir / "private.json", model=plan["artifact_judge"], limit=plan["episodes"]
                    )
                )
            summary["stages"][-1]["artifact_judge"] = assessment
            summary["budget"] = budget.report(args.db, plan["study"])
            if assessment["judge_error"] or summary["budget"]["halt"]:
                summary["status"] = "judge_review_required"
                write_status(status_path, summary)
                print(json.dumps(summary, indent=2))
                return 1
    summary["status"] = "awaiting_independent_human_review"
    write_status(status_path, summary)
    print(json.dumps(summary, indent=2))
    return 0


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        return run(args)
    except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
        p.exit(2, f"Preparation/execution stopped: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
