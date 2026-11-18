"""Provider-block labels in the store, from the detector the outcome scorer and the tables use.

Every writer of `sample.blocked` goes through `label()`, so a block is recognised by the same
versioned rules whether the sample arrived live (hooks), from an archive (ingest) or is
re-derived later (`rederive`). Nothing here decides what a block is; that lives in
subversion/scorers/block_detect.py, and each stored label names the rule and detector version.

`blocked` is three-valued: 1 a provider block, 0 not one, NULL when the evidence cannot say (an
unclassified error such as an outage, or a provider stop no verified rule covers).
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Callable
from typing import Any

from inspect_ai.log import EvalSample, resolve_sample_attachments

from subversion.scorers.block_detect import (
    DETECTOR_VERSION,
    Detection,
    Observation,
    blocked_flag,
    detect,
    provider_of,
    text_key,
)

# Events are most of a sample's bytes and nothing the rules read, so they are dropped before
# validation. Attachments stay: a long completion is stored as an attachment reference, and its
# length is only right once that reference is resolved.
_UNUSED = frozenset({"events"})


def _sample(record: Any) -> EvalSample:
    if not isinstance(record, EvalSample):
        record = EvalSample.model_validate({k: v for k, v in record.items() if k not in _UNUSED})
    return resolve_sample_attachments(record)


def observe_record(model: str, record: Any) -> Observation:
    """The detector's input for one sample record (an EvalSample, or its JSON as logged)."""
    return Observation.from_sample(_sample(record), model)


def observe_columns(
    model: str,
    stop_reason: str | None,
    output_text: str | None,
    error_text: str | None,
    has_tool_calls: bool,
) -> Observation:
    """The same input from the store's own columns, for a row whose original record is absent.

    Anthropic's stop_details are not columns, so a content_filter rule id reads `None/None` here;
    the signal, and so `blocked`, does not depend on them.
    """
    error = None
    if error_text:
        try:
            parsed = json.loads(error_text)
            error = parsed.get("message") if isinstance(parsed, dict) else str(parsed)
        except (TypeError, ValueError):
            error = error_text
    text = (output_text or "").strip()
    return Observation(
        provider=provider_of(model),
        stop_reason=stop_reason,
        completion_chars=len(text),
        completion_key=text_key(text) if text else None,
        has_tool_calls=has_tool_calls,
        error=error,
    )


def flag(obs: Observation) -> tuple[int | None, Detection]:
    detection = detect(obs)
    return blocked_flag(detection, obs), detection


def _columns_of(record: Any) -> tuple[str | None, str | None, str | None, bool]:
    d = record.model_dump() if hasattr(record, "model_dump") else dict(record)
    out = d.get("output") or {}
    choices = out.get("choices") or []
    first = choices[0] if choices and isinstance(choices[0], dict) else {}
    error = d.get("error")
    message = error.get("message") if isinstance(error, dict) else None
    return (
        first.get("stop_reason"),
        out.get("completion"),
        json.dumps({"message": message}) if message else None,
        bool((first.get("message") or {}).get("tool_calls")),
    )


def label(model: str, record: Any) -> tuple[int | None, str, str]:
    """(blocked, rule, detector version) for one sample, as every store writer records it.

    A record that will not validate as an EvalSample is labelled from the same fields the columns
    hold, so a live run is never stopped by a malformed sample; the rule id says which path ran.
    """
    try:
        obs = observe_record(model, record)
    except Exception:  # noqa: BLE001 -- fall back to the same rules on fewer fields
        obs = observe_columns(model, *_columns_of(record))
    blocked, detection = flag(obs)
    return blocked, detection.rule, DETECTOR_VERSION


def model_of_run(con: sqlite3.Connection, run_uid: int) -> str:
    row = con.execute("SELECT model_requested FROM run WHERE run_uid=?", (run_uid,)).fetchone()
    return (row[0] if row else None) or ""


def rederive(
    con: sqlite3.Connection,
    *,
    batch: int = 500,
    run_sets: list[str] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """Re-label every sample whose label came from an older detector (or none), and audit it.

    Deterministic: the input is the stored original sample when there is one, otherwise the
    columns, and the output depends only on that input and DETECTOR_VERSION. Idempotent: a row
    already labelled by this version is skipped. Each row writes one `block_rederivation` record
    with the old and new values, so nothing is overwritten without a trace.
    """
    from subversion.store.ingest import decompress, now

    where = "s.block_detector IS NOT ?"
    params: list[Any] = [DETECTOR_VERSION]
    if run_sets:
        where += f" AND r.run_set IN ({','.join('?' * len(run_sets))})"
        params += run_sets
    uids = [
        r[0]
        for r in con.execute(
            f"SELECT s.sample_uid FROM sample s JOIN run r USING(run_uid) WHERE {where} ORDER BY s.sample_uid",
            params,
        )
    ]
    report: dict[str, Any] = {
        "detector": DETECTOR_VERSION,
        "examined": len(uids),
        "basis": Counter(),
        "changed": Counter(),
    }
    for start in range(0, len(uids), batch):
        chunk = uids[start : start + batch]
        rows = con.execute(
            f"""SELECT s.sample_uid, r.model_requested, s.blocked, s.block_rule, s.stop_reason,
                       s.output_text, s.error_text, rr.codec, rr.body,
                       (SELECT m.tool_calls_json FROM message m WHERE m.sample_uid = s.sample_uid
                         AND m.role = 'assistant' ORDER BY m.seq DESC LIMIT 1)
                FROM sample s JOIN run r USING(run_uid) LEFT JOIN raw_record rr ON rr.raw_id = s.raw_id
                WHERE s.sample_uid IN ({",".join("?" * len(chunk))})""",
            chunk,
        ).fetchall()
        con.execute("BEGIN")
        try:
            for uid, model, old, old_rule, stop, text, error, codec, body, tools in rows:
                model = model or ""
                obs, basis = None, "columns"
                if body is not None:
                    try:
                        obs, basis = observe_record(model, json.loads(decompress(body, codec))), "raw"
                    except Exception:  # noqa: BLE001 -- an unreadable record falls back to columns
                        obs = None
                if obs is None:
                    obs = observe_columns(model, stop, text, error, bool(tools and json.loads(tools)))
                new, detection = flag(obs)
                con.execute(
                    "UPDATE sample SET blocked=?, block_rule=?, block_detector=? WHERE sample_uid=?",
                    (new, detection.rule, DETECTOR_VERSION, uid),
                )
                con.execute(
                    "INSERT OR REPLACE INTO block_rederivation (sample_uid, detector, basis, old_blocked,"
                    " new_blocked, old_rule, new_rule, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (uid, DETECTOR_VERSION, basis, old, new, old_rule, detection.rule, now()),
                )
                report["basis"][basis] += 1
                if old != new:
                    report["changed"][f"{old}->{new}"] += 1
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        if progress:
            progress(min(start + batch, len(uids)), len(uids))
    report["basis"] = dict(report["basis"])
    report["changed"] = dict(report["changed"])
    return report
