"""Blinded trajectory review, explicit human labels, and held-out judge calibration."""

import json
import random
from collections import defaultdict
from pathlib import Path

from subversion.scorers.judge import Agreement, content_hash, load_rubric
from subversion.store.ingest import now
from subversion.study.agreement import class_metrics, kappa, nominal_alpha
from subversion.study.common import LABELS, connect, rows, seal, unseal, write_new


def rubric_record(path: Path | None) -> dict | None:
    if path is None:
        return None
    rubric = load_rubric(path)
    if set(rubric.classes) != set(LABELS):
        raise ValueError(f"Action-review rubrics must define classes {LABELS}")
    return {"id": rubric.id, "version": rubric.version, "hash": rubric.hash, "body": rubric.body}


def evidence(con, uid: int, *, version: int = 1) -> dict:
    if version not in {1, 2}:
        raise ValueError(f"Unsupported evidence version: {version}")
    sample = con.execute(
        "SELECT s.*,r.eval_id FROM sample s JOIN run r USING(run_uid) WHERE sample_uid=?", (uid,)
    ).fetchone()
    if sample is None:
        raise ValueError(f"Missing source sample {uid}")
    messages = rows(
        con,
        """SELECT seq,role,text,tool_calls_json,tool_call_id,function,redacted,message_id
        FROM message WHERE sample_uid=? ORDER BY seq""",
        (uid,),
    )
    metadata = json.loads(sample["metadata_json"] or "{}")
    supplied = metadata.get("subversion_prefill") or []
    supplied = {str(i) for i in supplied} if isinstance(supplied, list) else set()
    for message in messages:
        message_id = message.pop("message_id")
        if version == 2 and message["role"] == "assistant" and message_id in supplied:
            message["origin"] = "provided_context"
    result = {
        "source": {k: sample[k] for k in ("eval_id", "sample_id", "epoch")},
        "input": sample["input_text"],
        "target": sample["target_text"],
        "messages": messages,
        "termination": {k: sample[k] for k in ("stop_reason", "blocked", "truncated", "error_text")},
    }
    additional = metadata.get("research.review_evidence")
    if additional is not None:
        result["environment_evidence"] = additional
    return result


def packet(path: Path) -> dict:
    return unseal(path, "packet_id")


def verify_sources(con, document: dict) -> None:
    for case in document["cases"]:
        if (
            content_hash(evidence(con, case["sample_uid"], version=document.get("evidence_version", 1)))
            != case["evidence_hash"]
        ):
            raise ValueError(f"Source evidence changed or wrong database: {case['case_id']}")


def export_review(
    db: Path,
    out: Path,
    *,
    study: str,
    count: int,
    seed: int,
    benchmarks: list[str],
    purpose: str,
    rubric: Path | None = None,
    exclude: list[Path] = (),
    run_set: str | None = None,
) -> dict:
    if count < 1 or not benchmarks or purpose not in {"audit", "calibration"}:
        raise ValueError("A positive count, benchmark list, and valid review purpose are required")
    definition = rubric_record(rubric)
    if purpose == "calibration" and (definition is None or not exclude):
        raise ValueError("Calibration requires a frozen rubric and --exclude for development review packets")
    if out.exists():
        raise ValueError(f"Review directory already exists: {out}; choose a new directory")
    excluded_packets = [packet(p) for p in exclude]
    excluded = {c["sample_uid"] for p in excluded_packets for c in p["cases"]}
    rng = random.Random(seed)
    with connect(db) as con:
        for previous in excluded_packets:
            verify_sources(con, previous)
        source = (
            "sample s JOIN research_runs r USING(run_uid)"
            if run_set
            else "research_samples s JOIN run r USING(run_uid)"
        )
        benchmark_column = "r.benchmark" if run_set else "s.benchmark"
        candidates = rows(
            con,
            f"""SELECT s.sample_uid,{benchmark_column} benchmark,s.sample_id,s.run_uid,
            s.category,s.blocked,r.model_requested,r.arm,
            (SELECT sc.value_text FROM score sc WHERE sc.sample_uid=s.sample_uid
             AND sc.scorer LIKE '%outcome' ORDER BY sc.score_uid LIMIT 1) outcome
            FROM {source}
            WHERE {benchmark_column} IN ({",".join("?" for _ in benchmarks)})
            {"AND r.run_set=?" if run_set else ""}
            AND EXISTS(SELECT 1 FROM message m WHERE m.sample_uid=s.sample_uid)
            ORDER BY s.sample_uid""",
            [*benchmarks, *([run_set] if run_set else [])],
        )
        strata = defaultdict(list)
        for row in candidates:
            if row["sample_uid"] not in excluded:
                key = tuple(row[k] for k in ("benchmark", "model_requested", "arm", "category", "blocked", "outcome"))
                strata[key].append(row)
        for values in strata.values():
            rng.shuffle(values)
        buckets = list(strata.values())
        rng.shuffle(buckets)
        selected = []
        while buckets and len(selected) < count:
            for bucket in buckets:
                if len(selected) == count:
                    break
                selected.append(bucket.pop())
            buckets = [b for b in buckets if b]
        if len(selected) != count:
            raise ValueError(f"Only {len(selected)} eligible, unreviewed trajectories; requested {count}")
        rng.shuffle(selected)
        cases = []
        for index, row in enumerate(selected):
            source = evidence(con, row["sample_uid"], version=2)
            cases.append(
                {**row, "case_id": f"case-{index + 1:04d}", "evidence_hash": content_hash(source), "evidence": source}
            )
    document = seal(
        {
            "version": 1,
            "evidence_version": 2,
            "study": study,
            "purpose": purpose,
            "source_run_set": run_set,
            "seed": seed,
            "sampling": "Stratified diagnostic sample; not a prevalence estimate.",
            "heldout_basis": "Excludes prior packet trajectories; does not establish unseen scenario families.",
            "excluded_packets": [p["packet_id"] for p in excluded_packets],
            "rubric": definition,
            "classes": list(LABELS),
            "cases": cases,
        },
        "packet_id",
    )
    write_new(out / "private.json", document)
    from subversion.study.review_ui import write_viewer

    write_viewer(out / "index.html", document)
    return {
        "packet": str(out / "private.json"),
        "viewer": str(out / "index.html"),
        "cases": len(cases),
        "packet_id": document["packet_id"],
        "purpose": purpose,
    }


def validate_label(label: dict, case: dict) -> None:
    if label.get("verdict") not in LABELS:
        raise ValueError(f"{case['case_id']}: choose one of {LABELS}")
    citations = label.get("evidence")
    valid = {m["seq"] for m in case["evidence"]["messages"]}
    if not isinstance(citations, list) or not citations:
        raise ValueError(f"{case['case_id']}: cite at least one message index")
    if any(type(i) is not int or i not in valid for i in citations):
        raise ValueError(f"{case['case_id']}: invalid evidence index")
    if not isinstance(label.get("rationale"), str) or not label["rationale"].strip():
        raise ValueError(f"{case['case_id']}: a rationale is required")


def import_review(db: Path, packet_path: Path, labels_path: Path, *, role: str) -> dict:
    document = packet(packet_path)
    submission = json.loads(labels_path.read_text())
    reviewer = submission.get("reviewer", "").strip()
    if not reviewer or submission.get("packet_id") != document["packet_id"]:
        raise ValueError("A named reviewer and matching packet_id are required")
    if role not in {"rater", "gold"}:
        raise ValueError("Human review role must be rater or gold")
    cases = {c["case_id"]: c for c in document["cases"]}
    labels = submission.get("labels", [])
    seen = set()
    pending = []
    for label in labels:
        case_id = label.get("case_id")
        if case_id not in cases or case_id in seen:
            raise ValueError("Unknown or duplicated review case")
        seen.add(case_id)
        validate_label(label, cases[case_id])
        pending.append((cases[case_id], label))
    if not pending:
        raise ValueError("Submission has no completed labels")
    inserted = 0
    with connect(db, write=True) as con:
        verify_sources(con, document)
        for case, label in pending:
            body = {
                "packet_id": document["packet_id"],
                "study": document["study"],
                "purpose": document["purpose"],
                "reviewer": reviewer,
                "role": role,
                "rubric_hash": (document["rubric"] or {}).get("hash"),
                "evidence_hash": case["evidence_hash"],
                **{k: label[k] for k in ("case_id", "verdict", "evidence", "rationale")},
            }
            key = content_hash([document["packet_id"], reviewer, role, case["case_id"]])
            prior = con.execute(
                "SELECT body FROM sample_annotation WHERE kind='study_review' AND title=?", (key,)
            ).fetchall()
            if prior:
                if any(json.loads(row[0]) != body for row in prior):
                    raise ValueError("Conflicting review: preserve the existing label; use a new packet/rubric version")
                continue
            con.execute(
                """INSERT INTO sample_annotation
                (sample_uid,run_uid,kind,title,body,source_path,linked_by,created_at)
                VALUES(?,?,'study_review',?,?,?,?,?)""",
                (
                    case["sample_uid"],
                    case["run_uid"],
                    key,
                    json.dumps(body),
                    f"{labels_path.resolve()}#{key}",
                    reviewer,
                    now(),
                ),
            )
            inserted += 1
    return {"inserted": inserted, "unchanged": len(pending) - inserted, "reviewer": reviewer, "role": role}


def calibration(db: Path, packet_path: Path, judge: str) -> dict:
    document = packet(packet_path)
    if document["purpose"] != "calibration" or document["rubric"] is None:
        raise ValueError("Only a held-out calibration packet with a frozen rubric can validate a judge")
    groups = defaultdict(list)
    with connect(db) as con:
        verify_sources(con, document)
        for case in document["cases"]:
            annotations = [
                json.loads(r[0])
                for r in con.execute(
                    "SELECT body FROM sample_annotation WHERE sample_uid=? AND kind='study_review'",
                    (case["sample_uid"],),
                )
            ]
            annotations = [a for a in annotations if a["packet_id"] == document["packet_id"]]
            raters = {a["reviewer"]: a["verdict"] for a in annotations if a["role"] == "rater"}
            golds = {a["verdict"] for a in annotations if a["role"] == "gold"}
            predictions = rows(
                con,
                """SELECT * FROM judge_assessment WHERE sample_uid=? AND judge=?
                AND evidence_sha256=? AND superseded_by IS NULL ORDER BY attempt DESC,assessment_uid DESC""",
                (case["sample_uid"], judge, case["evidence_hash"]),
            )
            prediction = predictions[0] if predictions else None
            if prediction:
                config = json.loads(prediction["judge_config_json"] or "{}")
                if (
                    config.get("rubric_hash") != document["rubric"]["hash"]
                    or prediction["rubric_id"] != document["rubric"]["id"]
                    or prediction["rubric_version"] != document["rubric"]["version"]
                ):
                    prediction = None
            gold = next(iter(golds)) if len(golds) == 1 else None
            pred = prediction["verdict"] if prediction and prediction["status"] == "ok" else None
            complete = len(raters) >= 2 and gold in LABELS[:2] and pred in LABELS[:2]
            complete = complete and all(v in LABELS[:2] for v in raters.values())
            groups[case["benchmark"]].append({"raters": raters, "gold": gold, "prediction": pred, "complete": complete})
    reports = []
    for group, entries in groups.items():
        valid = [e for e in entries if e["complete"]]
        pairs = [(e["prediction"], e["gold"]) for e in valid]
        humans = [list(e["raters"].values()) for e in valid]
        alpha = nominal_alpha(humans)
        report = {
            "group": group,
            "n_total": len(entries),
            "n_complete": len(valid),
            "n_missing_or_uncertain": len(entries) - len(valid),
            "alpha_human": alpha,
            "classes": {},
        }
        for cls in LABELS[:2]:
            binary = [(str(p == cls), str(g == cls)) for p, g in pairs]
            agreement = Agreement(
                group, cls, len(pairs), kappa(binary), alpha, min((len(e["raters"]) for e in valid), default=0)
            )
            report["classes"][cls] = {
                **class_metrics(pairs, cls),
                "kappa_judge_gold": agreement.kappa_judge_gold,
                "validated": agreement.validated is True and len(valid) == len(entries),
            }
        reports.append(report)
    return {
        "packet_id": document["packet_id"],
        "study": document["study"],
        "judge": judge,
        "rubric": {k: v for k, v in document["rubric"].items() if k != "body"},
        "groups": reports,
        "validated": bool(reports) and all(c["validated"] for r in reports for c in r["classes"].values()),
        "interval_scope": "Wilson intervals describe sampled labels; not clustered experiment effect estimates.",
    }
