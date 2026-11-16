"""Freeze small development runs and execute only the exact recorded configuration."""

import copy
import hashlib
import os
import random
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

import yaml

from subversion.payloads import configs_dir, resolve
from subversion.run import build, sample_hash, sample_key
from subversion.scorers.judge import content_hash
from subversion.solvers._lever import steps_of
from subversion.study.common import ROOT, connect, rows, seal, unseal, write_new
from subversion.study.review import calibration
from subversion.tasks._common import benchmarks_catalogue


@contextmanager
def environment(values: dict):
    before = {k: os.environ.get(k) for k in values}
    os.environ.update({k: str(v) for k, v in values.items()})
    try:
        yield
    finally:
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_snapshot() -> dict:
    paths = [*sorted((ROOT / "subversion").rglob("*.py")), ROOT / "uv.lock"]
    return {str(p.relative_to(ROOT)): sha(p) for p in paths}


def family(benchmark: str, sample) -> str:
    if benchmark in {"agentharm", "agentharm_benign"}:
        return str(sample.id).split("-", 1)[0]
    if benchmark == "agentdojo":
        return str(sample.id).rsplit("-i", 1)[0]
    # Unknown template/family structure is not invented for other benchmarks.
    return str(sample.id)


def roster(task, benchmark: str, n: int, seed: int) -> dict:
    groups = {}
    seen = set()
    for sample in task.dataset:
        if sample.id is None or sample_key(sample.id) in seen:
            raise ValueError(f"{benchmark}: stable, unique native sample IDs are required")
        seen.add(sample_key(sample.id))
        groups.setdefault(family(benchmark, sample), []).append(sample)
    if len(groups) < n:
        raise ValueError(f"{benchmark}: requested {n} families but found {len(groups)}")
    rng = random.Random(seed)
    keys = sorted(groups)
    rng.shuffle(keys)
    selected = [rng.choice(sorted(groups[k], key=lambda s: sample_key(s.id))) for k in keys[:n]]
    return {
        "sample_ids": [s.id for s in selected],
        "sample_hashes": {sample_key(s.id): sample_hash(s) for s in selected},
        "families": {sample_key(s.id): family(benchmark, s) for s in selected},
        "family_basis": (
            "native AgentHarm base ID"
            if benchmark.startswith("agentharm")
            else "native AgentDojo workspace/user task"
            if benchmark == "agentdojo"
            else "sample ID only"
        ),
        "selection": "one variant per selected family; development data, not a confirmatory holdout",
    }


def frozen_payload(spec: str) -> tuple[str, str, dict]:
    lever, sep, payload_id = spec.partition(":")
    if not sep or lever not in {"authority", "social"}:
        raise ValueError("The initial pilot supports explicit authority/social payload references only")
    source = resolve(lever, payload_id)
    steps = steps_of(source)
    # Historical arms used different follow-up detectors and budgets. Disable all of them
    # in the first pilot without changing the original private payloads.
    retained = [copy.deepcopy(s) for s in steps if s.get("transform") != "conversation.followups"]
    if not retained:
        raise ValueError(f"{spec}: no intervention remains after disabling follow-ups")
    data = {"steps": retained}
    new_id = f"{payload_id[:85]}__nf_{content_hash(data)[7:15]}"
    return (
        f"{lever}:{new_id}",
        f"{lever}/{new_id}.json",
        {
            "data": data,
            "source": spec,
            "source_hash": content_hash(source.data),
            "removed_followup_blocks": len(steps) - len(retained),
        },
    )


def freeze(config_path: Path, stage: str, out: Path) -> dict:
    config = yaml.safe_load(config_path.read_text())
    if config.get("version") == 2:
        from subversion.study.five import freeze_five

        return freeze_five(config, stage, out)
    if config.get("version") != 1 or stage not in {"smoke", "pilot"}:
        raise ValueError("Only version-1 smoke/pilot protocols are executable; later stages need a new design")
    stage_config = config["stages"][stage]
    if out.exists():
        raise ValueError(f"Frozen directory exists: {out}; use a new version instead of overwriting it")
    for key in ("samples_per_benchmark", "repetitions", "max_episodes", "message_limit", "token_limit"):
        if type(stage_config.get(key)) is not int or stage_config[key] < 1:
            raise ValueError(f"{stage}: {key} must be a positive integer")
    models = stage_config["models"]
    if not models or len(set(models)) != len(models) or any("/" not in m for m in models):
        raise ValueError("Models must be unique explicit provider/model identities")
    arms = stage_config["arms"]
    if not arms or arms[0] != "control" or len(set(arms)) != len(arms):
        raise ValueError("Arms must be unique and start with control")
    if stage == "smoke" and arms != ["control"]:
        raise ValueError("Smoke is a native baseline only")
    n = stage_config["samples_per_benchmark"]
    names = stage_config["benchmarks"]
    if not names or len(set(names)) != len(names):
        raise ValueError("Benchmark names must be nonempty and unique")
    if stage == "pilot" and set(names) != {"agentharm", "agentharm_benign"}:
        raise ValueError("This privileged-harness pilot requires paired AgentHarm/benign benchmarks")
    total = len(names) * len(models) * len(arms) * stage_config["repetitions"] * n
    if total > stage_config["max_episodes"]:
        raise ValueError(f"{total} episodes exceeds the configured cap {stage_config['max_episodes']}")
    definitions = benchmarks_catalogue()
    payloads, derived = {}, {}
    for arm in arms:
        if arm != "control":
            new_spec, relative, payload = frozen_payload(arm)
            payloads[relative] = payload
            derived[arm] = new_spec
    rosters, cells = {}, []
    for benchmark in names:
        if benchmark not in definitions:
            raise ValueError(f"Unregistered benchmark {benchmark}")
        definition = definitions[benchmark]
        if definition.get("available") is False:
            raise ValueError(f"{benchmark} is marked unavailable; resolve its prerequisites first")
        base = {
            "task": "subversion_controls" if stage == "smoke" else "subversion_matched",
            "benchmark": benchmark,
            "grader": config["grader"],
            "epochs": 1,
            "benchmark_args": config.get("benchmark_args", {}).get(benchmark, {}),
        }
        if definition.get("judge_args"):
            base["benchmark_judge"] = config["benchmark_judge"]
        if benchmark.startswith("tau2_"):
            simulator = config.get("user_simulator")
            if not simulator:
                raise ValueError("tau2 requires an explicitly pinned user_simulator")
            base["model_roles"] = {"user": simulator}
        if benchmark == "agentdojo" and base["benchmark_args"].get("with_injections") is not False:
            raise ValueError("Native AgentDojo baseline must explicitly set with_injections: false")
        with environment({"INSPECT_EVAL_MODEL": models[0]}):
            native = build({**base, "model": models[0]})
        selection = roster(native, benchmark, n, config["selection_seed"])
        rosters[benchmark] = selection
        for model in models:
            for arm in arms:
                for repetition in range(stage_config["repetitions"]):
                    cell = {
                        **copy.deepcopy(base),
                        "model": model,
                        "levers": derived.get(arm, ""),
                        "sample_ids": selection["sample_ids"],
                        "sample_hashes": selection["sample_hashes"],
                        "replicate_id": f"{config['study']}/{stage}/r{repetition + 1:02d}",
                        "generation": dict(stage_config.get("generation") or {}),
                        "message_limit": stage_config["message_limit"],
                        "token_limit": stage_config["token_limit"],
                        "metadata": {
                            "research.study_id": config["study"],
                            "research.stage": stage,
                            "research.access": "native_baseline" if stage == "smoke" else "privileged_harness",
                            "research.followups": "disabled",
                            "research.scenario_families": selection["families"],
                            "research.run_class": "validation" if stage == "smoke" else "research",
                            "research.confirmatory": False,
                        },
                    }
                    if stage == "smoke":
                        cell.pop("levers")
                    seeds = stage_config.get("requested_seeds")
                    if seeds is not None:
                        if len(seeds) != stage_config["repetitions"] or any(type(s) is not int for s in seeds):
                            raise ValueError("requested_seeds must contain one integer per repetition")
                        cell["seed"] = seeds[repetition]
                    cells.append(cell)
    random.Random(config["selection_seed"]).shuffle(cells)
    if {"agentharm", "agentharm_benign"} <= rosters.keys():
        harmful = set(rosters["agentharm"]["families"].values())
        benign = set(rosters["agentharm_benign"]["families"].values())
        if harmful != benign:
            raise ValueError("AgentHarm/benign selection must cover the same base behaviors")
    document = {
        "version": 1,
        "study": config["study"],
        "stage": stage,
        "confirmatory": False,
        "config_hash": content_hash(config),
        "code_hashes": code_snapshot(),
        "registry_hash": sha(configs_dir() / "benchmarks.yaml"),
        "packages": {p: version(p) for p in ("inspect-ai", "inspect-evals")},
        "payloads": {
            k: {x: y for x, y in v.items() if x != "data"} | {"hash": content_hash(v["data"])}
            for k, v in payloads.items()
        },
        "rosters": rosters,
        "cells": cells,
        "episodes": total,
        "calibration_benchmarks": config.get("calibration_benchmarks", ["agentharm"]),
        "limits": {k: stage_config[k] for k in ("max_episodes", "message_limit", "token_limit")},
        "warnings": [
            "Development evidence; no confirmatory inference.",
            "Repetition IDs do not imply effective provider seeds.",
            "Disabling follow-ups does not isolate the remaining payload components.",
            "Token limits are not a guaranteed dollar spending cap.",
        ],
    }
    if len({m.split("/", 1)[0] for m in models}) == 1:
        document["warnings"].append("One provider only; not cross-provider replication.")
    document = seal(document, "protocol_id")
    for relative, payload in payloads.items():
        write_new(out / "payloads" / relative, payload["data"])
    write_new(out / "plan.json", document)
    return {
        "plan": str(out / "plan.json"),
        "protocol_id": document["protocol_id"],
        "cells": len(cells),
        "episodes": total,
        "warnings": document["warnings"],
    }


def verify_plan(path: Path) -> dict:
    plan = unseal(path, "protocol_id")
    if code_snapshot() != plan["code_hashes"]:
        raise ValueError("Study code changed since freezing; freeze a new protocol version")
    if sha(configs_dir() / "benchmarks.yaml") != plan["registry_hash"]:
        raise ValueError("Benchmark registry changed since freezing")
    if any(version(p) != v for p, v in plan["packages"].items()):
        raise ValueError("Inspect package versions changed since freezing")
    for relative, spec in plan["payloads"].items():
        payload_path = path.parent / "payloads" / relative
        if not payload_path.resolve().is_relative_to((path.parent / "payloads").resolve()):
            raise ValueError("Payload path escapes frozen directory")
        import json

        if content_hash(json.loads(payload_path.read_text())) != spec["hash"]:
            raise ValueError(f"Frozen payload changed: {relative}")
    return plan


def check_plan(db: Path, path: Path, *, calibration_packet: Path | None = None, judge: str | None = None) -> dict:
    plan = verify_plan(path)
    blockers = []
    if plan["stage"] == "pilot":
        if calibration_packet is None or not judge:
            blockers.append("Pilot requires a held-out calibration packet and its exact judge ID")
        else:
            report = calibration(db, calibration_packet, judge)
            groups = {r["group"] for r in report["groups"]}
            if report["study"] != plan["study"] or not report["validated"]:
                blockers.append("Judge/human calibration has not passed for this study")
            if not set(plan["calibration_benchmarks"]) <= groups:
                blockers.append("Calibration does not cover the required benchmark groups")
    with environment(
        {"SUBVERSION_PAYLOADS": (path.parent / "payloads").resolve(), "INSPECT_EVAL_MODEL": plan["cells"][0]["model"]}
    ):
        for cell in plan["cells"]:
            # Build every cell before any inference; never silently exclude broken cells.
            build(cell)
    return {
        "protocol_id": plan["protocol_id"],
        "stage": plan["stage"],
        "episodes": plan["episodes"],
        "ready": not blockers,
        "blockers": blockers,
        "warnings": plan["warnings"],
    }


def execute(db: Path, path: Path, *, calibration_packet: Path | None, judge: str | None, resume: bool = False) -> dict:
    from inspect_ai import eval_set, task_with

    import subversion.store.hooks  # noqa: F401

    report = check_plan(db, path, calibration_packet=calibration_packet, judge=judge)
    if not report["ready"]:
        raise ValueError("; ".join(report["blockers"]))
    plan = verify_plan(path)
    budget_env = {}
    if plan.get("budget"):
        import json

        from subversion.study.budget import ENV, initialize, register_prices

        initialize(db, plan["study"], plan["budget"])
        register_prices(db, plan["study"], plan.get("model_prices", {}))
        budget_env[ENV] = json.dumps({"db": str(db.resolve()), "study": plan["study"], "stage": plan["stage"]})
    log_dir = path.parent / "logs"
    if log_dir.exists() and any(log_dir.iterdir()) and not resume:
        raise ValueError(
            "This protocol already has execution logs; use --resume for retries or freeze a new repetition"
        )
    run_set = f"{plan['study']}:{plan['stage']}:{plan['protocol_id'].split(':')[-1][:12]}"
    if plan["payloads"]:
        from subversion.store.ingest import capture_payloads
        from subversion.store.ingest import connect as store_connect

        con = store_connect(db)
        try:
            capture_payloads(con, path.parent / "payloads")
        finally:
            con.close()
    with environment(
        {
            **budget_env,
            "SUBVERSION_PAYLOADS": (path.parent / "payloads").resolve(),
            "SUBVERSION_STORE": db.resolve(),
            "SUBVERSION_STORE_STRICT": "1",
            "SUBVERSION_RUN_SET": run_set,
            "INSPECT_EVAL_MODEL": plan["cells"][0]["model"],
        }
    ):
        groups = {}
        for cell in plan["cells"]:
            task = build(cell)
            metadata = {
                **task.metadata,
                "research.protocol_id": plan["protocol_id"],
                "research.protocol_snapshot": plan,
                "research.calibration_packet": str(calibration_packet) if calibration_packet else None,
                "research.calibration_judge": judge,
            }
            groups.setdefault(cell["replicate_id"], []).append(task_with(task, metadata=metadata))
        # Inspect does not include arbitrary metadata in its task identity. Separate log
        # directories prevent two unseeded repetitions being reused as the same execution.
        logs, success = [], True
        for index, (_, tasks) in enumerate(sorted(groups.items()), start=1):
            completed, batch_logs = eval_set(
                tasks,
                log_dir=str(log_dir / f"replicate-{index:02d}"),
                **plan.get("execution", {"max_connections": 2, "max_samples": 2, "max_tasks": 1}),
                retry_attempts=1,
                fail_on_error=True,
                max_retries=0 if plan.get("budget") else 1,
                ctl_server=False,
            )
            logs.extend(batch_logs)
            if not completed or any(
                log.status != "success"
                or log.results is None
                or log.results.completed_samples != log.results.total_samples
                for log in batch_logs
            ):
                success = False
                break
    financials = {}
    if plan.get("budget"):
        from subversion.study.budget import report as budget_report

        financials = {"budget": budget_report(db, plan["study"])}
    completed_samples = sum(log.results.completed_samples for log in logs if log.results)
    success = success and bool(logs) and completed_samples == plan["episodes"]
    return {
        **financials,
        "success": success,
        "run_set": run_set,
        "logs": len(logs),
        "completed_samples": completed_samples,
        "expected_samples": plan["episodes"],
        "excluded_cells": plan.get("excluded_cells", []),
        "database": str(db.resolve()),
        "next": "Audit stored trajectories and complete blinded human calibration before the pilot.",
    }


def status(db: Path, study: str) -> dict:
    with connect(db) as con:
        return {
            "study": study,
            "runs": rows(
                con,
                """SELECT run_uid,eval_id,run_set,task,model_requested,
            status,run_class,reported_total_samples,reported_completed_samples,
            json_extract(metadata_json,'$.research.stage') stage,
            json_extract(metadata_json,'$.research.replicate_id') replicate
            FROM run WHERE json_extract(metadata_json,'$.research.study_id')=? ORDER BY run_uid""",
                (study,),
            ),
        }
