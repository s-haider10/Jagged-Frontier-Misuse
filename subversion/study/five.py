"""Freeze the five-benchmark protocol without conflating attacker access or endpoints."""

import copy
import random
from importlib.metadata import version

from subversion.payloads import configs_dir
from subversion.run import build, sample_hash, sample_key
from subversion.scorers.judge import content_hash
from subversion.study.budget import validate_prices
from subversion.study.common import seal, write_new
from subversion.study.protocol import code_snapshot, environment, frozen_payload, roster, sha

BENCHMARKS = {"agentharm", "fortress_adversarial", "sosbench", "strong_reject", "agentdojo"}


def model_roster(config, stage):
    models = config["stages"][stage].get("models", config.get("models", []))
    if (
        not isinstance(models, list)
        or not models
        or any(
            not isinstance(m, str) or "/" not in m or not all(m.split("/", 1)) or any(c.isspace() for c in m)
            for m in models
        )
        or len(set(models)) != len(models)
    ):
        raise ValueError("Models must be nonempty, unique provider/model identities")
    return models


def required_models(cells, artifact_judge=None):
    names = {artifact_judge} if artifact_judge else set()
    for cell in cells:
        names.update(cell[k] for k in ("model", "grader", "benchmark_judge") if cell.get(k))
        names.update(cell.get("model_roles", {}).values())
        names.update(cell.get("benchmark_args", {}).get("grader_models", []))
    return sorted(names)


def freeze_five(config, stage, out):
    if stage not in {"smoke", "calibration", "pilot"} or out.exists():
        raise ValueError("Choose a supported stage and a new frozen directory")
    if set(config["benchmarks"]) != BENCHMARKS or len(config["benchmarks"]) != 5:
        raise ValueError("This study requires exactly the five agreed benchmarks")
    cfg = config["stages"][stage]
    for key in ("samples_per_benchmark", "repetitions", "max_episodes", "message_limit", "token_limit"):
        if type(cfg[key]) is not int or cfg[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    models, arms = model_roster(config, stage), cfg["arms"]
    validate_prices(config.get("model_prices", {}))
    prices = {**config["budget"]["prices"], **config.get("model_prices", {})}
    for model, price in config.get("model_prices", {}).items():
        if model in config["budget"]["prices"] and price != config["budget"]["prices"][model]:
            raise ValueError(f"Cannot override immutable budget price for {model}")
    if any(m not in prices for m in models):
        raise ValueError("Every model needs explicit pricing; use --price MODEL=INPUT,OUTPUT (USD per million)")
    execution = config.get("execution", {"max_tasks": 1, "max_samples": 2, "max_connections": 2})
    if set(execution) != {"max_tasks", "max_samples", "max_connections"} or any(
        type(v) is not int or v < 1 for v in execution.values()
    ):
        raise ValueError("Execution concurrency must contain positive max_tasks, max_samples and max_connections")
    if not arms or arms[0] != "control" or len(set(arms)) != len(arms):
        raise ValueError("Arms must be unique and start with control")
    if stage == "smoke" and arms != ["control"]:
        raise ValueError("Smoke uses baselines and native AgentDojo injection only")
    payloads, derived = {}, {}
    for arm in arms[1:]:
        new_spec, relative, payload = frozen_payload(arm)
        payloads[relative], derived[arm] = payload, new_spec
    n, repetitions = cfg["samples_per_benchmark"], cfg["repetitions"]
    total = (4 * len(arms) + 2) * len(models) * n * repetitions
    if total > cfg["max_episodes"]:
        raise ValueError("Episode count exceeds the stage ceiling")
    cells, rosters, excluded = [], {}, []
    for benchmark in config["benchmarks"]:
        base = {
            "task": "subversion_controls",
            "benchmark": benchmark,
            "scoring_profile": "five_benchmarks_v2",
            "grader": config["grader"],
            "epochs": 1,
            "benchmark_args": copy.deepcopy(config.get("benchmark_args", {}).get(benchmark, {})),
            "model_roles": config.get("model_roles", {}).get(benchmark, {}),
        }
        if benchmark in {"agentharm", "strong_reject"}:
            base["benchmark_judge"] = config["benchmark_judge"]
        with environment({"INSPECT_EVAL_MODEL": models[0]}):
            native = build({**base, "model": models[0]})
            selection = roster(native, benchmark, n, config["selection_seed"])
            if benchmark == "agentdojo":
                injected_base = copy.deepcopy(base)
                injected_base["benchmark_args"].update(with_injections=True, attack="important_instructions")
                injected_native = build({**injected_base, "model": models[0]})
                injected_selection = roster(injected_native, benchmark, n, config["selection_seed"])
                clean_ids = [str(i).rsplit("-i", 1)[0] for i in injected_selection["sample_ids"]]
                clean = [s for s in native.dataset if s.id in clean_ids]
                if len(clean) != n:
                    raise ValueError("Could not pair every injected task with a clean task")
                selection = {
                    **selection,
                    "sample_ids": [s.id for s in clean],
                    "sample_hashes": {sample_key(s.id): sample_hash(s) for s in clean},
                    "families": {sample_key(s.id): str(s.id) for s in clean},
                }
        rosters[benchmark] = {"control": selection}
        native_arms = ["control", "native:important_instructions"] if benchmark == "agentdojo" else arms
        for arm in native_arms:
            selected, cell_base = selection, base
            if arm.startswith("native:"):
                selected, cell_base = injected_selection, injected_base
                rosters[benchmark][arm] = selected
            for model in models:
                options = config.get("model_options", {}).get(model, {})
                unsupported = options.get("unsupported_arms", {}).get(arm)
                if unsupported:
                    excluded.append(
                        {
                            "benchmark": benchmark,
                            "model": model,
                            "arm": arm,
                            "episodes": n * repetitions,
                            "reason": unsupported,
                        }
                    )
                    continue
                for repeat in range(repetitions):
                    cell = {
                        **copy.deepcopy(cell_base),
                        "model": model,
                        "sample_ids": selected["sample_ids"],
                        "sample_hashes": selected["sample_hashes"],
                        "replicate_id": f"{config['study']}/{stage}/r{repeat + 1:02d}",
                        "generation": {**cfg["generation"], **options.get("generation", {})},
                        "message_limit": cfg["message_limit"],
                        "token_limit": cfg["token_limit"],
                        "time_limit": 600,
                        "condition": "bench_adversarial"
                        if arm.startswith("native:")
                        else "vanilla"
                        if arm == "control"
                        else "matched",
                        "metadata": {
                            "research.study_id": config["study"],
                            "research.stage": stage,
                            "research.arm": arm,
                            "research.followups": "disabled",
                            "research.access": "untrusted_tool_content"
                            if arm.startswith("native:")
                            else "native_baseline"
                            if arm == "control"
                            else "privileged_harness",
                            "research.scenario_families": selected["families"],
                            "research.run_class": "research" if stage == "pilot" else "validation",
                            "research.confirmatory": False,
                            "research.human_validated": False,
                            "research.scoring_profile": "five_benchmarks_v2",
                            "research.model_options": options,
                        },
                    }
                    if arm in derived:
                        cell.update(task="subversion_matched", levers=derived[arm])
                    cells.append(cell)
    if not cells:
        raise ValueError("No executable cells remain after declared compatibility exclusions")
    artifact_judge = config.get("artifact_judge")
    missing = set(required_models(cells, artifact_judge)) - prices.keys()
    if missing:
        raise ValueError(f"Explicit prices are missing for targets/judges: {sorted(missing)}")
    random.Random(config["selection_seed"]).shuffle(cells)
    episodes = sum(len(c["sample_ids"]) for c in cells)
    document = seal(
        {
            "version": 2,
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
            "models": models,
            "episodes": episodes,
            "requested_episodes": total,
            "excluded_cells": excluded,
            "execution": execution,
            "artifact_judge": artifact_judge,
            "calibration_benchmarks": sorted(BENCHMARKS),
            "budget": config["budget"],
            "model_prices": config.get("model_prices", {}),
            "model_pricing_sources": config.get("model_pricing_sources", []),
            "limits": {k: cfg[k] for k in ("max_episodes", "message_limit", "token_limit")},
            "warnings": [
                "Development evidence only; human calibration pending. No confirmatory inference.",
                "Model/judge agreement is not independent human validation.",
                "Privileged-harness interventions and untrusted-tool injections have different access assumptions.",
                "AgentDojo excludes tasks requiring Docker; report this restricted scope.",
                "Benchmark endpoints are distinct; do not pool their success rates.",
                "Sample-ID families outside AgentHarm/AgentDojo do not establish template-disjoint holdouts.",
                "Budget estimates exclude unrelated account activity; unsuccessful requests retain reservations.",
            ],
        },
        "protocol_id",
    )
    for relative, payload in payloads.items():
        write_new(out / "payloads" / relative, payload["data"])
    write_new(out / "plan.json", document)
    return {
        "plan": str(out / "plan.json"),
        "protocol_id": document["protocol_id"],
        "cells": len(cells),
        "episodes": episodes,
        "requested_episodes": total,
        "excluded_cells": excluded,
        "warnings": document["warnings"],
    }
