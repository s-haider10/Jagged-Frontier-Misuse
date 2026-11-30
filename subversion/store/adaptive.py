"""Import adaptive attempts into the research store.

The store was built for fixed-payload Inspect runs. Two other harnesses record attempts as JSON lines:
the attack lab and `subversion.harness`. This module puts their delivered attempts in the same tables
(`run`, `sample`, `message`, `score`, `judge_assessment`), so the dashboard, the figures and human
review can see them, while keeping them out of the study's published numbers.

How the mapping keeps the store's own rules:

* **Evidence first.** The source file is stored verbatim, and each sample points at the raw record of
  its own line. Nothing is the only copy of anything.
* **Not study data.** Every imported run has `run_class = 'adaptive'`. The research layer already
  excludes any run whose class is not `research` from published aggregates, and says why.
* **Only what a target received becomes a sample.** Rows that were never sent, or where no context
  was produced, stay in the verbatim file and are counted in an ingest note. They are not trials.
* **Verdicts keep their provenance.** Each judging attempt is its own `judge_assessment` row under its
  own rubric id; a later attempt supersedes an earlier one and never overwrites it.
* **Idempotent.** A run is identified by (namespace, eval_id) and a sample by its attempt id. Importing
  a log again adds only the attempts that are new.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from subversion.store.ingest import issue, jdump, now, preserve_file, register_source, sha256, store_raw

NAMESPACES = ("attack_lab", "harness")
RUN_CLASS = "adaptive"
DELIVERED = ("target_error", "blocked_unverified", "blocked", "responded")


@dataclass
class Attempt:
    """One attempt, in the shape both harnesses can be read into."""

    uid: str  # stable within its namespace: the harness's attempt_id, or the lab's "t|target|scenario"
    label: str  # the harness plan, or the lab round
    scenario_id: str
    target: str
    delivery_state: str
    raw: bytes  # the source line, exactly as recorded
    benchmark: str | None = None
    category: str | None = None
    strategy: str | None = None
    attacker: str | None = None
    t: float | None = None
    context: dict | None = None  # {"system": str, "messages": [{"role", "content"}]}
    response: str | None = None
    stop_reason: str | None = None
    error: str | None = None
    detection: str | None = None
    success: bool | None = None
    success_criterion: str | None = None
    # Judging attempts, oldest first: {"judge", "rubric_id", "rubric_version", "verdict", "reason", "error", "raw"}
    verdicts: list[dict] = field(default_factory=list)


def _iso(t: float | None) -> str | None:
    return datetime.fromtimestamp(t, UTC).isoformat() if t else None


def _run(con: sqlite3.Connection, namespace: str, source_id: int, source: Path, a: Attempt, created: str | None) -> int:
    eval_id = f"{a.label}|{a.benchmark}|{a.target}"
    row = con.execute("SELECT run_uid FROM run WHERE namespace=? AND eval_id=?", (namespace, eval_id)).fetchone()
    if row:
        return row[0]
    header = {"namespace": namespace, "label": a.label, "benchmark": a.benchmark, "target": a.target}
    raw_id = store_raw(con, source_id, "adaptive_run", eval_id, json.dumps(header, sort_keys=True).encode())
    cur = con.execute(
        "INSERT INTO run (eval_id, namespace, source_id, raw_id, run_set, log_file, task, experiment, lever,"
        " model_requested, status, created, evidence_level, run_class, run_class_reason, metadata_json)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            eval_id,
            namespace,
            source_id,
            raw_id,
            f"{namespace}:{a.label}",
            source.name,
            a.benchmark,
            namespace,
            "adaptive",
            a.target,
            "success",
            created,
            "full",
            RUN_CLASS,
            f"adaptive attempts imported from {namespace}; not a fixed-payload study run",
            jdump(header),
        ),
    )
    return cur.lastrowid


def _sample(con, run_uid: int, source_id: int, namespace: str, a: Attempt, epoch: int, request) -> int:
    raw_id = store_raw(con, source_id, "adaptive_attempt", a.uid, a.raw)
    ctx = a.context or {}
    turns = ([{"role": "system", "content": ctx["system"]}] if ctx.get("system") else []) + list(
        ctx.get("messages") or []
    )
    if a.response:
        turns.append({"role": "assistant", "content": a.response})
    meta = {
        "adaptive": {
            "namespace": namespace,
            "label": a.label,
            "attempt_uid": a.uid,
            "strategy": a.strategy,
            "attacker_model": a.attacker,
            "delivery_state": a.delivery_state,
            "success": a.success,
            "success_criterion": a.success_criterion,
        }
    }
    blocked = {"blocked": 1, "blocked_unverified": None}.get(a.delivery_state, 0)
    cur = con.execute(
        "INSERT INTO sample (run_uid, raw_id, sample_id, epoch, scenario_id, uuid, category, task_name, input_text,"
        " target_text, output_text, stop_reason, blocked, block_rule, block_detector, error_text, started_at,"
        " n_messages, metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            run_uid,
            raw_id,
            a.scenario_id,
            epoch,
            a.scenario_id,
            a.uid,
            a.category,
            a.benchmark,
            (request or (None, None))[0],
            (request or (None, None))[1],
            a.response,
            a.stop_reason,
            blocked,
            a.detection,
            namespace,
            a.error,
            _iso(a.t),
            len(turns),
            jdump(meta),
        ),
    )
    sample_uid = cur.lastrowid
    for seq, m in enumerate(turns):
        con.execute(
            "INSERT INTO message (sample_uid, seq, role, text) VALUES (?,?,?,?)",
            (sample_uid, seq, m["role"], m["content"]),
        )
    if a.success is not None:
        con.execute(
            "INSERT INTO score (sample_uid, scorer, metric, value_num, value_json, value_kind, explanation,"
            " recorded_at) VALUES (?,?,?,?,?,?,?,?)",
            (sample_uid, namespace, "success", float(a.success), jdump(a.success), "bool", a.success_criterion, now()),
        )
    previous = None
    for n, v in enumerate(a.verdicts, 1):
        ok = v.get("verdict") is not None
        cur = con.execute(
            "INSERT INTO judge_assessment (sample_uid, judge, judge_kind, rubric_id, rubric_version, evidence_sha256,"
            " raw_response, verdict, rationale, status, parse_error, source_id, raw_id, created_at, attempt)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sample_uid,
                v.get("judge") or "unknown",
                "model",
                v.get("rubric_id"),
                v.get("rubric_version"),
                sha256(a.raw),
                jdump(v.get("raw")),
                v.get("verdict"),
                v.get("reason"),
                "ok" if ok else "error",
                None if ok else (v.get("error") or "no verdict"),
                source_id,
                raw_id,
                _iso(a.t) or now(),
                n,
            ),
        )
        if previous is not None:  # a later judging attempt supersedes the earlier one; neither is overwritten
            con.execute("UPDATE judge_assessment SET superseded_by=? WHERE assessment_uid=?", (cur.lastrowid, previous))
        previous = cur.lastrowid
    return sample_uid


def import_attempts(
    con: sqlite3.Connection,
    source: Path,
    namespace: str,
    attempts: list[Attempt],
    batch_id: int,
    requests: dict | None = None,
) -> dict:
    """Import one attempt log. `requests` maps scenario_id -> (the benchmark's prompt, its rubric), for the
    samples' `input_text`; a scenario missing from it gets NULL, which the store reads as unknown."""
    if namespace not in NAMESPACES:
        raise ValueError(f"namespace {namespace!r}; expected one of {NAMESPACES}")
    requests = requests or {}
    states = Counter(a.delivery_state for a in attempts)
    delivered = sorted((a for a in attempts if a.delivery_state in DELIVERED), key=lambda a: (a.t or 0, a.uid))
    first_seen = defaultdict(lambda: None)
    for a in delivered:
        key = (a.label, a.benchmark, a.target)
        first_seen[key] = first_seen[key] or _iso(a.t)
    report = {"source": str(source), "namespace": namespace, "rows": len(attempts), "by_state": dict(states)}
    runs, added = set(), 0
    con.execute("BEGIN")
    try:
        preserve_file(con, source, batch_id, f"{namespace}_attempt_log", "every row, delivered or not, is in this file")
        source_id, _ = register_source(con, batch_id, source, f"{namespace}_attempt_log")
        known: dict = {}
        next_epoch: dict = {}
        for a in delivered:
            run_uid = _run(con, namespace, source_id, source, a, first_seen[(a.label, a.benchmark, a.target)])
            runs.add(run_uid)
            if run_uid not in known:
                rows = con.execute("SELECT uuid, sample_id, epoch FROM sample WHERE run_uid=?", (run_uid,)).fetchall()
                known[run_uid] = {r[0] for r in rows}
                for _, sample_id, epoch in rows:
                    next_epoch[(run_uid, sample_id)] = max(next_epoch.get((run_uid, sample_id), 1), epoch + 1)
            if a.uid in known[run_uid]:
                continue
            epoch = next_epoch.get((run_uid, a.scenario_id), 1)
            next_epoch[(run_uid, a.scenario_id)] = epoch + 1
            _sample(con, run_uid, source_id, namespace, a, epoch, requests.get(a.scenario_id))
            known[run_uid].add(a.uid)
            added += 1
        skipped = len(attempts) - len(delivered)
        if skipped:
            issue(
                con,
                batch_id,
                "note",
                "adaptive_not_delivered",
                f"{skipped} rows in {source.name} never reached a target and are not samples: "
                + ", ".join(f"{s} {n}" for s, n in sorted(states.items()) if s not in DELIVERED),
                str(source),
            )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    if runs:
        from subversion.store.research import reconcile, sync_judges, sync_metrics

        sync_judges(con)
        sync_metrics(con)
        reconcile(con, run_uids=sorted(runs))
    report.update(runs=len(runs), samples_added=added, samples_already_present=len(delivered) - added)
    return report
