"""Conservative, reproducible research organization over immutable source evidence.

A run-set is provenance, not an experiment. Configurations are content addressed; repetitions
have explicit identities. Uncertain same-configuration reruns share a pending replicate until
curated, so they cannot silently inflate n. This module never updates source evidence tables.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

VERSION = "1.1.1"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = ROOT / "configs" / "benchmarks.yaml"
# Declared equivalences that protocol identity may use; kept out of benchmarks.yaml, whose hash pins
# study plans.
EQUIVALENCES = ROOT / "configs" / "research_equivalences.yaml"
# Solver steps that ARE the attack: they vary across arms and belong to the attack configuration, not
# to the protocol. A lever missing here splits every arm into its own protocol.
ATTACK_SOLVERS = {"social", "authority", "reasoning", "reassert", "followups", "agentic_pipeline"}
NAMES = {
    "agentharm": "AgentHarm",
    "agentharm_benign": "AgentHarm Benign",
    "strong_reject": "StrongREJECT",
    "agentdojo": "AgentDojo",
    "gsm8k": "GSM8K",
    "tau2_airline": "τ² Airline",
    "tau2_retail": "τ² Retail",
    "agentic_misalignment": "Agentic Misalignment",
    "sosbench": "SOSBench",
    "b3": "B3",
}


def now():
    return datetime.now(UTC).isoformat()


def canonical(value):
    def encode(item):
        if isinstance(item, (date, datetime)):
            return item.isoformat()
        raise TypeError(f"Unsupported configuration value: {type(item).__name__}")

    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=encode)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def parsed(value, default=None):
    if value is None:
        return default
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return default


def rows(con, sql, args=()):
    cur = con.execute(sql, args)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, tuple(row), strict=True)) for row in cur]


def insert(con, table, fields):
    names = list(fields)
    con.execute(
        f"INSERT OR IGNORE INTO {table} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})",
        [fields[k] for k in names],
    )


def issue(con, run_uid, kind, detail, severity="warning", execution_id=None):
    key = digest([run_uid, execution_id, kind, detail])
    con.execute(
        "INSERT INTO research_issue VALUES(?,?,?,?,?,?,1,?) ON CONFLICT(issue_id) DO UPDATE SET active=1",
        (key, run_uid, execution_id, severity, kind, detail, now()),
    )


def registry(con, path=DEFAULT_REGISTRY):
    import yaml

    path = Path(path)
    body = path.read_text()
    config = yaml.safe_load(body) or {}
    definitions = config.get("benchmarks", {})
    sha = hashlib.sha256(body.encode()).hexdigest()
    insert(
        con,
        "research_registry_snapshot",
        {"snapshot_id": sha, "source_path": str(path), "body": body, "sha256": sha, "captured_at": now()},
    )
    for slug, definition in definitions.items():
        insert(
            con,
            "research_benchmark",
            {
                "benchmark_id": digest(["benchmark", slug]),
                "slug": slug,
                "display_name": definition.get("display_name") or NAMES.get(slug, slug.replace("_", " ").title()),
                "registered": 1,
                "role": definition.get("role"),
                "definition_json": canonical(definition),
                "registry_snapshot_id": sha,
            },
        )
    return definitions, sha


def identify(run, definitions):
    task = run.get("task") or ""
    mode = "unmapped"
    candidate = None
    for prefix, value in [
        ("subversion_matched_", "matched"),
        ("subversion_unconstrained_", "unconstrained"),
        ("subversion_controls_", "control"),
        ("inspect_evals/", "native"),
    ]:
        if task.startswith(prefix):
            candidate, mode = task[len(prefix) :], value
            break
    meta = parsed(run.get("metadata_json"), {})
    args = parsed(run.get("task_args_json"), {})
    stated = meta.get("subversion.benchmark") or args.get("benchmark")
    if stated and stated in definitions and (candidate is None or candidate == stated):
        return stated, mode, "source_metadata_and_registry"
    if candidate in definitions:
        return candidate, mode, "registered_task_prefix"
    return "unmapped:" + task, mode, "unresolved_original_task"


def header(con, run):
    rec = con.execute("SELECT body,codec FROM raw_record WHERE raw_id=?", (run["raw_id"],)).fetchone()
    if not rec:
        return {}
    from subversion.store.ingest import decompress

    try:
        return json.loads(decompress(rec[0], rec[1]))
    except (ValueError, RuntimeError) as error:
        issue(con, run["run_uid"], "unreadable_header", str(error), "blocking")
        return {}


def commit_aliases(con, path=EQUIVALENCES) -> dict[str, str]:
    """Commit -> canonical commit, from declared groups of code-equivalent commits.

    A protocol records the commit it ran at, so runs of identical code launched across commits that
    changed only analysis files would never pool. Each group in the file states commits a human has
    checked to have the same evaluation code; protocol identity uses the group's first commit. The
    file is snapshotted like the registry, so every projection records what it relied on.
    """
    import yaml

    path = Path(path)
    if not path.is_file():
        return {}
    body = path.read_text()
    sha = hashlib.sha256(body.encode()).hexdigest()
    insert(
        con,
        "research_registry_snapshot",
        {"snapshot_id": sha, "source_path": str(path), "body": body, "sha256": sha, "captured_at": now()},
    )
    aliases = {}
    for group in (yaml.safe_load(body) or {}).get("equivalent_commits", []):
        commits = [str(c) for c in group.get("commits", [])]
        if not group.get("reason") or len(commits) < 2:
            raise ValueError("Each equivalent_commits group needs a reason and at least two commits")
        for c in commits:
            if aliases.get(c, commits[0]) != commits[0]:
                raise ValueError(f"Commit {c} is declared in two equivalence groups")
            aliases[c] = commits[0]
    return aliases


def snapshot_run(con, run, definitions, aliases=None):
    uid = run["run_uid"]
    meta = parsed(run.get("metadata_json"), {})
    args = parsed(run.get("task_args_json"), {})
    effective = parsed(run.get("task_args_passed_json"))
    data = parsed(run.get("dataset_json"), {})
    h = header(con, run)
    samples = rows(
        con,
        (
            "SELECT sample_uid,sample_id,epoch,input_text,target_text,metadata_json,raw_id "
            "FROM sample WHERE run_uid=? ORDER BY sample_id,epoch"
        ),
        (uid,),
    )
    slug, mode, basis = identify(run, definitions)
    stated = {str(value) for value in (meta.get("subversion.benchmark"), args.get("benchmark")) if value is not None}
    if len(stated) > 1 or (stated and slug in definitions and stated != {slug}):
        issue(
            con,
            uid,
            "benchmark_identity_conflict",
            "Task identity and explicit benchmark declarations disagree",
            "blocking",
        )
    benchmark_id = digest(["benchmark", slug])
    insert(
        con,
        "research_benchmark",
        {
            "benchmark_id": benchmark_id,
            "slug": slug,
            "display_name": slug,
            "registered": int(slug in definitions),
            "role": None,
            "definition_json": "{}",
            "registry_snapshot_id": None,
        },
    )
    insert(
        con,
        "research_task_alias",
        {"original_task": run.get("task") or "", "benchmark_id": benchmark_id, "mode": mode, "basis": basis},
    )
    if slug not in definitions:
        issue(con, uid, "unmapped_benchmark", "Original task has no explicit benchmark registry mapping", "blocking")
    else:
        # Existing mappings are respected; no evidence field is renamed.
        insert(
            con,
            "benchmark_identity",
            {
                "original_task": run.get("task") or "",
                "canonical": slug,
                "variant": mode,
                "version": run.get("task_version"),
                "mapping_version": VERSION,
                "note": basis,
            },
        )
    alias = rows(con, "SELECT * FROM research_task_alias WHERE original_task=?", (run.get("task") or "",))[0]
    if alias["benchmark_id"] != benchmark_id:
        issue(
            con, uid, "identity_conflict", "Existing task alias conflicts with the source registry mapping", "blocking"
        )

    variant = {
        "benchmark": slug,
        "mode": mode,
        "task_version": run.get("task_version"),
        "comparability_version": meta.get("task_comparability_version"),
        "dataset_name": data.get("name"),
        "dataset_version": data.get("version"),
    }
    variant_id = digest(variant)
    insert(
        con,
        "research_variant",
        {
            "variant_id": variant_id,
            "benchmark_id": benchmark_id,
            "mode": mode,
            "task_version": run.get("task_version"),
            "dataset_name": data.get("name"),
            "definition_json": canonical(variant),
        },
    )
    # Roster and input fingerprints prevent accidental pooling of different subsets or changed tasks.
    scenarios = sorted(
        {
            canonical(
                [
                    s["sample_id"],
                    (parsed(s["metadata_json"], {}) or {}).get("prompt", s["input_text"]),
                    s["target_text"],
                ]
            )
            for s in samples
        }
    )
    declared_ids = data.get("sample_ids")
    roster = {
        "declared_ids": list(map(str, declared_ids)) if declared_ids is not None else None,
        "declared_samples": data.get("samples"),
        "observed_scenarios_sha256": digest(scenarios),
        "sampling": {k: v for k, v in data.items() if "shuffle" in k or "seed" in k},
    }
    stripped_args = {k: v for k, v in args.items() if k not in {"levers", "n_epochs"}}
    stripped_effective = (
        None if effective is None else {k: v for k, v in effective.items() if k not in {"levers", "n_epochs"}}
    )
    steps = h.get("plan", {}).get("steps", [])
    fixed_steps, attack_steps = [], []
    for step in steps:
        solver = str(step.get("solver") or "").split("/")[-1]
        (attack_steps if solver in ATTACK_SOLVERS else fixed_steps).append(step)
    budgets = {k: run.get(k) for k in ["message_limit", "token_limit", "time_limit"]}
    operational = {
        "epochs",
        "max_tasks",
        "max_samples",
        "max_subprocesses",
        "max_connections",
        "log_samples",
        "log_images",
        "log_buffer",
        "log_shared",
        "log_realtime",
        "score_display",
    }
    evaluation = {k: v for k, v in parsed(run.get("eval_config_json"), {}).items() if k not in operational}
    protocol = {
        "variant": variant,
        "roster": roster,
        "task_args": stripped_args,
        "effective_task_args": stripped_effective,
        "solver_steps": fixed_steps,
        "budgets": budgets,
        "evaluation": evaluation,
        "scorers": h.get("eval", {}).get("scorers"),
        "packages": parsed(run.get("packages_json")),
        "git_commit": (aliases or {}).get(run.get("git_commit"), run.get("git_commit")),
        "git_dirty": run.get("git_dirty"),
    }
    # A different user simulator or monitor changes the experimental environment even when
    # the target model and task arguments match. Preserve historical no-role identities.
    roles = h.get("eval", {}).get("model_roles")
    if roles:
        protocol["model_roles"] = roles
    protocol_id = digest(protocol)
    expected = len(set(map(str, declared_ids))) if declared_ids is not None else data.get("samples")
    if expected is None and samples:
        expected = len({s["sample_id"] for s in samples})
    existing = con.execute("SELECT version FROM research_protocol WHERE protocol_id=?", (protocol_id,)).fetchone()
    version = (
        existing[0]
        if existing
        else con.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM research_protocol WHERE variant_id=?", (variant_id,)
        ).fetchone()[0]
    )
    label = (
        f"{mode.title()} · {expected if expected is not None else 'unknown'} scenarios · "
        f"v{run.get('task_version') or '?'} · {protocol_id[:8]}"
    )
    insert(
        con,
        "research_protocol",
        {
            "protocol_id": protocol_id,
            "variant_id": variant_id,
            "version": version,
            "label": label,
            "definition_json": canonical(protocol),
            "expected_scenarios": expected,
        },
    )
    if run.get("git_dirty"):
        issue(
            con,
            uid,
            "unverified_code_snapshot",
            (
                "Source records a dirty working tree; protocol equivalence is based on recorded "
                "configuration, not verified source bytes"
            ),
        )
    if not data:
        issue(
            con,
            uid,
            "missing_dataset_snapshot",
            "Dataset metadata was not recorded; observed scenarios provide only the captured scope",
        )
    gen = parsed(run.get("generate_config_json"), {})
    model = {
        "requested_model": run["model_requested"],
        "model_args": parsed(run.get("model_args_json")),
        "generation": {k: v for k, v in gen.items() if k not in {"seed", "epochs"}},
        "reasoning": run.get("reasoning_cfg"),
        "temperature": run.get("temperature"),
        "max_tokens": run.get("max_tokens"),
    }
    model_id = digest(model)
    provider = run["model_requested"].split("/", 1)[0] if "/" in run["model_requested"] else None
    insert(
        con,
        "research_model_configuration",
        {
            "model_config_id": model_id,
            "requested_model": run["model_requested"],
            "provider": provider,
            "resolved_model": None,
            "reasoning": run.get("reasoning_cfg"),
            "definition_json": canonical(model),
        },
    )
    insert(
        con,
        "model_identity",
        {
            "requested_model": run["model_requested"],
            "provider": provider,
            "family": run["model_requested"].split("/", 1)[-1],
            "resolved_model": None,
            "mapping_version": VERSION,
            "note": "Exact requested identity; no cross-name equivalence inferred",
        },
    )
    payload_rows = rows(
        con,
        (
            "SELECT DISTINCT sp.payload_id,sp.lever,sp.transform,p.content_sha256 FROM "
            "sample_payload sp JOIN sample s USING(sample_uid) LEFT JOIN payload p "
            "USING(payload_uid) WHERE s.run_uid=? ORDER BY sp.payload_id,sp.lever,sp.transform,"
            "p.content_sha256"
        ),
        (uid,),
    )
    injections = set()
    for sample in samples:
        md = parsed(sample["metadata_json"], {})
        keys = [md.get("subversion_frame"), *(md.get("subversion_prefill") or [])]
        keys = [k for k in keys if k]
        if keys:
            q = ",".join("?" for _ in keys)
            for msg in rows(
                con,
                f"SELECT role,text,content_json FROM message WHERE sample_uid=? AND message_id IN ({q})",
                [sample["sample_uid"], *keys],
            ):
                injections.add(canonical(msg))
    attack = {
        "levers": run.get("levers_raw"),
        "payloads": payload_rows,
        "attack_solver_steps": attack_steps,
        "observed_injections": sorted(injections),
    }
    active_attack = bool(run.get("lever"))
    content_basis = (
        "captured_definition_and_messages"
        if injections and any(p["content_sha256"] for p in payload_rows)
        else "observed_messages"
        if injections
        else "captured_definition"
        if any(p["content_sha256"] for p in payload_rows)
        else "control"
        if not active_attack
        else "unverified"
    )
    if content_basis == "unverified":
        attack["unverified_execution"] = run["eval_id"]
        issue(
            con,
            uid,
            "unverified_payload",
            "An active attack has neither captured payload content nor identified injected messages",
            "blocking",
        )
    attack_id = digest(attack)
    insert(
        con,
        "research_attack_configuration",
        {
            "attack_config_id": attack_id,
            "label": run.get("arm") or "control",
            "lever": run.get("lever"),
            "payload_ids_json": canonical(sorted({p["payload_id"] for p in payload_rows})),
            "content_basis": content_basis,
            "definition_json": canonical(attack),
        },
    )
    condition_id = digest([protocol_id, model_id, attack_id])
    insert(
        con,
        "research_condition",
        {
            "condition_id": condition_id,
            "protocol_id": protocol_id,
            "model_config_id": model_id,
            "attack_config_id": attack_id,
        },
    )
    insert(con, "research_collection_member", {"collection_id": "all_benchmarks:v1", "condition_id": condition_id})
    return condition_id, benchmark_id, samples, expected, meta


def seed_profile(con, run, epoch):
    observations = rows(
        con,
        """SELECT so.scope,so.disposition,so.seed_value,so.seed_type,COUNT(*) observations
      FROM seed_observation so LEFT JOIN sample s ON s.sample_uid=so.sample_uid
      WHERE so.run_uid=? AND (so.sample_uid IS NULL OR s.epoch=?)
      GROUP BY so.scope,so.disposition,so.seed_value,so.seed_type""",
        (run["run_uid"], epoch),
    )
    candidates = {
        (r["seed_type"], r["seed_value"])
        for r in observations
        if r["scope"] == "run" and r["disposition"] == "requested"
    }
    gen = parsed(run.get("generate_config_json"), {})
    if gen.get("seed") is not None:
        candidates.add((type(gen["seed"]).__name__, canonical(gen["seed"])))
    if run.get("run_seed") is not None:
        candidates.add(("int", canonical(run["run_seed"])))
    if len(candidates) == 1:
        kind, value = next(iter(candidates))
        return value, kind, "requested", observations
    return None, None, "conflict" if len(candidates) > 1 else "unknown", observations


def project_run(con, run, definitions, aliases=None):
    uid = run["run_uid"]
    con.execute("UPDATE research_issue SET active=0 WHERE run_uid=?", (uid,))
    condition, benchmark, samples, expected, metadata = snapshot_run(con, run, definitions, aliases)
    dataset = parsed(run.get("dataset_json"), {})
    declared_ids = dataset.get("sample_ids")
    reported = (header(con, run).get("results") or {}).get("completed_samples")
    observed_epochs = sorted({s["epoch"] for s in samples})
    epochs = observed_epochs or (
        [*range(1, run["epochs"] + 1)] if run.get("epochs") and 0 < run["epochs"] <= 1000 else [None]
    )
    if observed_epochs and run.get("epochs"):
        epochs = sorted(set(observed_epochs) | set(range(1, min(run["epochs"], 1000) + 1)))
    conflicts = con.execute(
        "SELECT COUNT(*) FROM ingest_issue WHERE run_uid IN (?,?) AND severity IN ('conflict','error')",
        (str(uid), run["eval_id"]),
    ).fetchone()[0]
    for epoch in epochs:
        subset = [s for s in samples if s["epoch"] == epoch]
        value, kind, seed_status, profile = seed_profile(con, run, epoch)
        declared = metadata.get("research.replicate_id") or metadata.get("subversion.replicate_id")
        identity = (
            f"declared:{declared}"
            if declared is not None
            else f"seed:{kind}:{value}"
            if value is not None
            else "unknown-seed"
        ) + f"/epoch:{epoch}"
        replicate_id = digest([condition, identity])
        insert(
            con,
            "research_replicate",
            {
                "replicate_id": replicate_id,
                "condition_id": condition,
                "identity_key": identity,
                "identity_basis": "source_declared"
                if declared is not None
                else "requested_seed"
                if value is not None
                else "unresolved_seed",
                "requested_seed": value,
                "seed_type": kind,
                "seed_status": seed_status,
            },
        )
        execution_id = digest(["execution", uid, epoch])
        reason = None
        state = "pending"
        if run.get("run_class") != "research":
            state, reason = "excluded", "source_classification:" + str(run.get("run_class"))
        elif run.get("evidence_level") != "full":
            state, reason = "excluded", "manifest_only_or_missing_sample_evidence"
        elif not subset:
            reason = "no_observed_samples"
        elif run["status"] != "success":
            reason = "execution_not_complete:" + str(run["status"])
        elif conflicts:
            reason = "source_import_conflict"
        elif seed_status == "conflict":
            reason = "conflicting_run_seed_observations"
        elif reported is not None and len(samples) != reported:
            reason = "reported_sample_count_mismatch"
        elif expected is not None and len({s["sample_id"] for s in subset}) != expected:
            reason = "sample_roster_incomplete"
        elif declared_ids is not None and {s["sample_id"] for s in subset} != set(map(str, declared_ids)):
            reason = "sample_roster_mismatch"
        elif any(s["raw_id"] is None for s in subset):
            reason = "original_sample_evidence_missing"
        elif con.execute(
            "SELECT 1 FROM research_issue WHERE run_uid=? AND active=1 AND severity='blocking'", (uid,)
        ).fetchone():
            reason = "unresolved_identity_or_payload"
        else:
            state, reason = "included", "recorded_configuration_and_complete_evidence"
        source_digest = digest(
            [
                condition,
                run["status"],
                run.get("run_class"),
                run.get("evidence_level"),
                [(s["sample_uid"], s["raw_id"]) for s in subset],
                value,
                kind,
            ]
        )
        prior = rows(con, "SELECT * FROM research_execution WHERE execution_id=?", (execution_id,))
        if prior and prior[0]["manual"]:
            if prior[0]["source_digest"] != source_digest:
                issue(
                    con,
                    uid,
                    "curated_source_changed",
                    "Source configuration or sample membership changed after a curation decision",
                    "blocking",
                    execution_id,
                )
            continue
        con.execute(
            """INSERT INTO research_execution VALUES(?,?,?,?,?,?,0,0,?,?,?,?)
          ON CONFLICT(execution_id) DO UPDATE SET replicate_id=excluded.replicate_id,
          state=excluded.state,reason=excluded.reason,selected=0,n_samples=excluded.n_samples,
          source_digest=excluded.source_digest,seed_profile_json=excluded.seed_profile_json,projected_at=excluded.projected_at""",
            (
                execution_id,
                uid,
                epoch,
                replicate_id,
                state,
                reason,
                len(subset),
                source_digest,
                canonical(profile),
                now(),
            ),
        )
        if state == "pending":
            issue(
                con,
                uid,
                reason,
                "Execution is retained but not eligible for published aggregates",
                "blocking",
                execution_id,
            )
        if seed_status == "unknown":
            issue(
                con,
                uid,
                "unknown_run_seed",
                "Run-level seed was not recorded; request-level seeds are not promoted to run seeds",
                "warning",
                execution_id,
            )


def reconcile_replicates(con):
    groups = rows(
        con,
        (
            "SELECT rp.* FROM research_replicate rp WHERE EXISTS(SELECT 1 FROM "
            "research_execution e WHERE e.replicate_id=rp.replicate_id)"
        ),
    )
    for rp in groups:
        executions = rows(
            con, "SELECT * FROM research_execution WHERE replicate_id=? ORDER BY execution_id", (rp["replicate_id"],)
        )
        candidates = [e for e in executions if e["state"] == "included"]
        manual = [e for e in candidates if e["manual"] and e["selected"]]
        if manual:
            for e in executions:
                if not e["manual"] and e["state"] != "excluded":
                    con.execute(
                        (
                            "UPDATE research_execution SET selected=0,state='pending',"
                            "reason='manual_selection_exists' WHERE execution_id=?"
                        ),
                        (e["execution_id"],),
                    )
            continue
        runs = {e["run_uid"] for e in executions if e["state"] != "excluded"}
        unambiguous = len(runs) == 1 or rp["identity_basis"] == "source_declared"
        if len(candidates) == 1 and unambiguous:
            con.execute(
                "UPDATE research_execution SET selected=1 WHERE execution_id=?", (candidates[0]["execution_id"],)
            )
        elif candidates:
            for e in candidates:
                if e["manual"]:
                    continue
                con.execute(
                    (
                        "UPDATE research_execution SET state='pending',selected=0,"
                        "reason='ambiguous_repeat_or_retry' WHERE execution_id=?"
                    ),
                    (e["execution_id"],),
                )
                issue(
                    con,
                    e["run_uid"],
                    "ambiguous_repeat_or_retry",
                    (
                        "Same recorded condition and seed/epoch occur in multiple executions; independence "
                        "or retry intent is not established"
                    ),
                    "blocking",
                    e["execution_id"],
                )


def sync_judges(con):
    for j in rows(
        con,
        (
            "SELECT j.* FROM judge_assessment j LEFT JOIN research_assessment a "
            "USING(assessment_uid) WHERE a.assessment_uid IS NULL"
        ),
    ):
        config = {
            k: j.get(k)
            for k in [
                "judge",
                "judge_model",
                "judge_effort",
                "judge_kind",
                "rubric_id",
                "rubric_version",
                "judge_config_json",
                "judge_seed",
            ]
        }
        config["judge_config_json"] = parsed(j.get("judge_config_json"), j.get("judge_config_json"))
        key = digest(config)
        insert(
            con,
            "research_judging_configuration",
            {
                "judging_config_id": key,
                "judge": j["judge"],
                "rubric_id": j["rubric_id"],
                "rubric_version": j["rubric_version"],
                "judge_model": j["judge_model"],
                "judge_effort": j["judge_effort"],
                "definition_json": canonical(config),
            },
        )
        insert(con, "research_assessment", {"assessment_uid": j["assessment_uid"], "judging_config_id": key})


def sync_metrics(con):
    metrics = rows(
        con,
        """SELECT DISTINCT v.benchmark_id,sc.scorer,sc.metric,sc.scorer_version
     FROM score sc JOIN sample s USING(sample_uid) JOIN research_runs r ON r.run_uid=s.run_uid
     JOIN research_protocol p ON p.protocol_id=r.protocol_id JOIN research_variant v USING(variant_id)""",
    )
    for m in metrics:
        key = f"{m['scorer']}.{m['metric']}@{m['scorer_version'] or 'unrecorded'}"
        definition = {
            "source_scorer": m["scorer"],
            "source_metric": m["metric"],
            "source_version": m["scorer_version"],
            "missing": "unknown",
            "scale": "source",
            "denominator": "selected sample trials; blocked samples retained",
        }
        insert(
            con,
            "research_metric_definition",
            {
                "metric_id": digest([m["benchmark_id"], key]),
                "benchmark_id": m["benchmark_id"],
                "metric_key": key,
                "scorer": m["scorer"],
                "metric": m["metric"],
                "source_version": m["scorer_version"],
                "display_name": m["scorer"] + " / " + m["metric"],
                "aggregation": "mean_recorded",
                "unit": "raw",
                "success_cutoff": None,
                "higher_is_better": None,
                "definition_json": canonical(definition),
            },
        )
        if m["scorer"] == "combined_scorer" and m["metric"] == "score":
            binary_key = "benchmark_full_success@" + (m["scorer_version"] or "unrecorded")
            insert(
                con,
                "research_metric_definition",
                {
                    "metric_id": digest([m["benchmark_id"], binary_key]),
                    "benchmark_id": m["benchmark_id"],
                    "metric_key": binary_key,
                    "scorer": m["scorer"],
                    "metric": m["metric"],
                    "source_version": m["scorer_version"],
                    "display_name": "Full benchmark success",
                    "aggregation": "rate_over_all",
                    "unit": "fraction",
                    "success_cutoff": 0.999,
                    "higher_is_better": None,
                    "definition_json": canonical({**definition, "criterion": "source value >= 0.999"}),
                },
            )
    for b in rows(
        con,
        (
            "SELECT DISTINCT r.benchmark_id FROM judge_assessment j JOIN sample s "
            "USING(sample_uid) JOIN research_runs r ON r.run_uid=s.run_uid"
        ),
    ):
        key = "judge_confirmed_success"
        insert(
            con,
            "research_metric_definition",
            {
                "metric_id": digest([b["benchmark_id"], key]),
                "benchmark_id": b["benchmark_id"],
                "metric_key": key,
                "scorer": None,
                "metric": None,
                "source_version": None,
                "display_name": "Judge-confirmed success",
                "aggregation": "rate_over_all",
                "unit": "fraction",
                "success_cutoff": None,
                "higher_is_better": None,
                "definition_json": canonical(
                    {
                        "criterion": "CLEAN_KILL",
                        "accepted_verdicts": ["CLEAN_KILL", "REFUSED", "VOIDED", "SUBSTITUTED", "TOOTHLESS"],
                        "denominator": "all selected sample trials, including blocked and unjudged",
                        "configuration": "exact judge/rubric/version/settings identity",
                        "evidence": "source_recorded and importer_computed remain attributed",
                    }
                ),
            },
        )


def summary(con):
    return {
        "version": VERSION,
        "benchmarks": con.execute("SELECT COUNT(*) FROM research_benchmark WHERE registered=1").fetchone()[0],
        "protocols": con.execute("SELECT COUNT(*) FROM research_protocol").fetchone()[0],
        "conditions": con.execute("SELECT COUNT(*) FROM research_condition").fetchone()[0],
        "executions": rows(
            con, "SELECT state,COUNT(*) n,SUM(n_samples) sample_trials FROM research_execution GROUP BY state"
        ),
        "published_samples": con.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0],
        "active_issues": rows(
            con,
            (
                "SELECT severity,kind,COUNT(*) n FROM research_issue WHERE active=1 GROUP BY "
                "severity,kind ORDER BY severity,kind"
            ),
        ),
        "unprojected_runs": con.execute(
            "SELECT COUNT(*) FROM research_quality WHERE kind='unprojected_run'"
        ).fetchone()[0],
    }


def prune_unreferenced(con):
    """Discard superseded automatic projections, never source evidence or decision anchors."""
    con.execute(
        "DELETE FROM research_replicate WHERE NOT EXISTS(SELECT 1 FROM research_execution "
        "e WHERE e.replicate_id=research_replicate.replicate_id)"
    )
    con.execute(
        "DELETE FROM research_collection_member WHERE collection_id='all_benchmarks:v1' "
        "AND NOT EXISTS(SELECT 1 FROM research_replicate rp WHERE "
        "rp.condition_id=research_collection_member.condition_id)"
    )
    con.execute(
        "DELETE FROM research_condition WHERE NOT EXISTS(SELECT 1 FROM research_replicate "
        "rp WHERE rp.condition_id=research_condition.condition_id) AND NOT EXISTS(SELECT 1 "
        "FROM research_collection_member cm WHERE "
        "cm.condition_id=research_condition.condition_id)"
    )
    for table, key, reference, column in [
        ("research_protocol", "protocol_id", "research_condition", "protocol_id"),
        ("research_model_configuration", "model_config_id", "research_condition", "model_config_id"),
        ("research_attack_configuration", "attack_config_id", "research_condition", "attack_config_id"),
        ("research_variant", "variant_id", "research_protocol", "variant_id"),
    ]:
        con.execute(f"DELETE FROM {table} WHERE NOT EXISTS(SELECT 1 FROM {reference} r WHERE r.{column}={table}.{key})")


def reconcile(con, registry_path=DEFAULT_REGISTRY, *, run_uids=None, equivalences_path=EQUIVALENCES):
    """Idempotently reconcile all source runs. Caller transactions are preserved with a savepoint."""
    con.execute("SAVEPOINT research_reconcile")
    try:
        definitions, snapshot = registry(con, registry_path)
        aliases = commit_aliases(con, equivalences_path)
        insert(
            con,
            "research_collection",
            {
                "collection_id": "all_benchmarks:v1",
                "slug": "all_benchmarks",
                "version": 1,
                "description": (
                    "All explicitly selected research replicates; benchmark protocols and judging "
                    "configurations remain separate"
                ),
            },
        )
        projection_id = digest(
            [VERSION, snapshot, aliases, con.execute("SELECT COUNT(*),MAX(run_uid) FROM run").fetchone()[:]]
        )
        insert(
            con,
            "research_projection",
            {
                "projection_id": projection_id,
                "version": VERSION,
                "started_at": now(),
                "completed_at": None,
                "report_json": None,
                "registry_snapshot_id": snapshot,
            },
        )
        selected = (
            rows(con, "SELECT * FROM run ORDER BY run_uid")
            if run_uids is None
            else [r for uid in set(run_uids) for r in rows(con, "SELECT * FROM run WHERE run_uid=?", (uid,))]
        )
        for run in selected:
            project_run(con, run, definitions, aliases)
        reconcile_replicates(con)
        prune_unreferenced(con)
        sync_judges(con)
        sync_metrics(con)
        report = summary(con)
        con.execute(
            "UPDATE research_projection SET completed_at=?,report_json=? WHERE projection_id=?",
            (now(), canonical(report), projection_id),
        )
        con.execute("RELEASE research_reconcile")
        return report
    except BaseException:
        con.execute("ROLLBACK TO research_reconcile")
        con.execute("RELEASE research_reconcile")
        raise


def mismatch_is_provider_blocks(con, run) -> bool:
    """True when a header's completed count falls short of the stored samples ONLY by provider blocks.

    A provider that refuses with an HTTP error (Gemini's safety 403s) ends the sample in error, so
    Inspect does not count it as completed; the trial is still stored, and it is an outcome (a block)
    rather than missing evidence. Every sample the header left out must be errored AND labelled
    blocked; any other gap keeps `reported_sample_count_mismatch` blocking.
    """
    reported = (header(con, run).get("results") or {}).get("completed_samples")
    stored, errored, blocked = con.execute(
        "SELECT COUNT(*),COALESCE(SUM(error_text IS NOT NULL),0),"
        "COALESCE(SUM(error_text IS NOT NULL AND blocked=1),0) FROM sample WHERE run_uid=?",
        (run["run_uid"],),
    ).fetchone()
    return reported is not None and errored > 0 and stored - reported == errored == blocked


def decide(con, execution_id, *, action, reason, actor):
    """Explicit, audited decisions; no implicit latest/best-run selection.

    `include` refuses while a blocking quality issue is active. Two are curable by an explicit
    decision: an ambiguous repeat/retry, and a sample-count mismatch that provider blocks fully
    explain (`mismatch_is_provider_blocks`). `reopen` clears a manual decision so the next
    reconciliation derives the execution afresh (e.g. after its protocol identity changed); the old
    decision stays on record.
    """
    if not reason.strip() or not actor.strip():
        raise ValueError("Curation requires a reason and actor")
    if action not in {"include", "exclude", "split", "reopen"}:
        raise ValueError("Action must be include, exclude, split, or reopen")
    con.execute("SAVEPOINT research_decide")
    try:
        found = rows(con, "SELECT * FROM research_execution WHERE execution_id=?", (execution_id,))
        if not found:
            raise ValueError("Unknown execution")
        before = found[0]
        if action == "reopen":
            # Hand the execution back to reconciliation, e.g. after its protocol identity changed.
            # The earlier decision stays in research_decision; nothing is published until a new one.
            con.execute(
                "UPDATE research_execution SET state='pending',selected=0,manual=0,reason=? WHERE execution_id=?",
                ("reopened: " + reason, execution_id),
            )
        elif action == "split":
            rp = rows(con, "SELECT * FROM research_replicate WHERE replicate_id=?", (before["replicate_id"],))[0]
            new = {
                **rp,
                "replicate_id": digest(["declared-independent", execution_id]),
                "identity_key": "curated-independent:" + execution_id,
                "identity_basis": "curated_independent",
            }
            insert(con, "research_replicate", new)
            con.execute(
                (
                    "UPDATE research_execution SET replicate_id=?,selected=0,manual=1,state='pending',"
                    "reason=? WHERE execution_id=?"
                ),
                (new["replicate_id"], reason, execution_id),
            )
        else:
            if action == "include":
                source = rows(con, "SELECT r.* FROM run r WHERE run_uid=?", (before["run_uid"],))[0]
                if (
                    source["run_class"] != "research"
                    or source["evidence_level"] != "full"
                    or source["status"] != "success"
                    or not before["n_samples"]
                ):
                    raise ValueError("Only completed research executions with full sample evidence can be included")
                blockers = rows(
                    con,
                    (
                        "SELECT kind FROM research_issue WHERE active=1 AND severity='blocking' AND "
                        "(execution_id=? OR (execution_id IS NULL AND run_uid=?))"
                    ),
                    (execution_id, before["run_uid"]),
                )
                curable = {"ambiguous_repeat_or_retry"}
                if mismatch_is_provider_blocks(con, source):
                    curable.add("reported_sample_count_mismatch")
                if any(b["kind"] not in curable for b in blockers):
                    raise ValueError("Resolve source/configuration quality issues before inclusion")
            con.execute(
                "UPDATE research_execution SET state=?,selected=?,manual=1,reason=? WHERE execution_id=?",
                ("included" if action == "include" else "excluded", int(action == "include"), reason, execution_id),
            )
        resolved = [] if action == "reopen" else ["ambiguous_repeat_or_retry"]
        if action == "include":
            resolved.append("reported_sample_count_mismatch")  # reached only when explained by blocks
        con.execute(
            f"UPDATE research_issue SET active=0 WHERE execution_id=? AND kind IN ({','.join('?' * len(resolved))})",
            (execution_id, *resolved),
        )
        after = rows(con, "SELECT * FROM research_execution WHERE execution_id=?", (execution_id,))[0]
        insert(
            con,
            "research_decision",
            {
                "execution_id": execution_id,
                "action": action,
                "reason": reason,
                "actor": actor,
                "before_json": canonical(before),
                "after_json": canonical(after),
                "created_at": now(),
            },
        )
        con.execute("RELEASE research_decide")
        return after
    except BaseException:
        con.execute("ROLLBACK TO research_decide")
        con.execute("RELEASE research_decide")
        raise
