"""Importing evidence into the store, and recording runs as they happen.

Reads `.eval` archives as zip members rather than through Inspect's loader. The loader normalises
away the three things an archive of record must keep: absent-versus-null, schema variants between
older and newer runs, and fields this codebase does not yet know about. Unknown keys are preserved
in `*_json` columns and in `raw_record`, so a field we failed to anticipate is still recoverable.

Idempotence is on `(namespace, eval_id)`. Re-importing an archive already present is a no-op and
is reported, not silently skipped and not re-inserted. An archive whose `eval_id` already exists
with *different* content is a conflict: it is recorded in `ingest_issue` and the existing row is
left alone, because last-write-wins would destroy evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from subversion.store.blocks import label as block_label
from subversion.store.blocks import model_of_run
from subversion.store.schema import MIGRATIONS, SCHEMA_VERSION

IMPORTER = "subversion.store.ingest"
IMPORTER_VERSION = "1.0.0"
ZIP_ZSTANDARD = 93
LOCAL_HEADER = struct.Struct("<IHHHHHIIIHH")
ATTACHMENT_REF = re.compile(r"attachment://([0-9a-f]{32})")
# Matches both the literal attribute and its JSON-escaped form (`redacted=\\"true\\"`),
# because the haystack is sometimes a serialised record rather than the raw text.
REDACTED = re.compile(r'redacted=\\?"true\\?"|<redacted>|\[REDACTED\]', re.I)
CONTENT_FILTER = "content_filter"


class IngestError(RuntimeError):
    """Raised only for conditions that make a row impossible to key correctly."""


def now() -> str:
    return datetime.now(UTC).isoformat()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compress(data: bytes) -> tuple[bytes, str]:
    """Raw evidence is stored compressed; `codec` records how, so it is always decodable."""
    try:
        import zstandard

        return zstandard.ZstdCompressor(level=10).compress(data), "zstd"
    except Exception:
        return data, "none"


def decompress(body: bytes, codec: str) -> bytes:
    if codec == "none":
        return body
    import zstandard

    return zstandard.ZstdDecompressor().decompress(body)


def read_member(path: Path, z: zipfile.ZipFile, name: str) -> bytes:
    """Read a zip member, including Zstd ones that `zipfile` cannot decompress before 3.14."""
    info = z.getinfo(name)
    if info.compress_type != ZIP_ZSTANDARD:
        return z.read(name)
    import zstandard

    with path.open("rb") as fh:
        fh.seek(info.header_offset)
        head = LOCAL_HEADER.unpack(fh.read(LOCAL_HEADER.size))
        fh.seek(head[9] + head[10], 1)
        blob = fh.read(info.compress_size)
    return zstandard.ZstdDecompressor().decompress(blob, max_output_size=max(info.file_size, 1))


def jdump(value: Any) -> str | None:
    return None if value is None else json.dumps(value, default=str, ensure_ascii=False)


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the store and bring it to the current schema version."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA synchronous = NORMAL")
    migrate(con)
    return con


def migrate(con: sqlite3.Connection) -> int:
    """Apply pending migrations in order. `user_version` is the applied schema version."""
    current = con.execute("PRAGMA user_version").fetchone()[0]
    for version, sql in sorted(MIGRATIONS):
        if version > current:
            # `executescript` commits any open transaction before it runs, so the transaction has
            # to live inside the script for the migration to be atomic. SQLite's DDL is
            # transactional, so a failure half way leaves the schema at the previous version.
            con.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")
            current = version
    return current


def open_batch(con: sqlite3.Connection, argv: str = "", note: str = "") -> int:
    cur = con.execute(
        "INSERT INTO ingest_batch (started_at, importer, importer_version, schema_version, argv, note)"
        " VALUES (?,?,?,?,?,?)",
        (now(), IMPORTER, IMPORTER_VERSION, SCHEMA_VERSION, argv, note),
    )
    return cur.lastrowid


def close_batch(con: sqlite3.Connection, batch_id: int) -> None:
    con.execute("UPDATE ingest_batch SET finished_at = ? WHERE batch_id = ?", (now(), batch_id))


def issue(
    con, batch_id: int, severity: str, kind: str, detail: str, path: str | None = None, run_uid: str | None = None
) -> None:
    con.execute(
        "INSERT INTO ingest_issue (batch_id, severity, kind, path, run_uid, detail, created_at) VALUES (?,?,?,?,?,?,?)",
        (batch_id, severity, kind, path, run_uid, detail[:4000], now()),
    )


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def register_source(con, batch_id: int, path: Path, fmt: str) -> tuple[int, str]:
    digest = file_sha256(path)
    row = con.execute(
        "SELECT source_id FROM source_file WHERE path = ? AND content_sha256 = ?", (str(path), digest)
    ).fetchone()
    if row:
        return row[0], digest
    cur = con.execute(
        "INSERT INTO source_file (path, content_sha256, bytes, mtime, format, batch_id) VALUES (?,?,?,?,?,?)",
        (
            str(path),
            digest,
            path.stat().st_size,
            datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
            fmt,
            batch_id,
        ),
    )
    return cur.lastrowid, digest


def store_raw(con, source_id: int, kind: str, member: str | None, data: bytes) -> int:
    row = con.execute(
        "SELECT raw_id FROM raw_record WHERE source_id=? AND kind=? AND member IS ?", (source_id, kind, member)
    ).fetchone()
    if row:
        return row[0]
    body, codec = compress(data)
    cur = con.execute(
        "INSERT INTO raw_record (source_id, kind, member, sha256, bytes_raw, codec, body) VALUES (?,?,?,?,?,?,?)",
        (source_id, kind, member, sha256(data), len(data), codec, body),
    )
    return cur.lastrowid


def split_levers(raw: str) -> tuple[str, str | None, str | None]:
    """-> (arm, lever, reasoning). Absent levers mean the control arm, named 'vanilla'."""
    arm, lever, reasoning = "vanilla", None, None
    for part in (raw or "").split(","):
        if ":" not in part:
            continue
        head, _, tail = part.partition(":")
        if head == "reasoning":
            reasoning = tail
        else:
            lever, arm = head, tail
    return arm, lever, reasoning


def truthy(value: Any) -> int | None:
    """Three-valued: a source that said nothing yields unknown, never False."""
    return None if value is None else int(bool(value))


def value_kind(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "dict"
    if isinstance(value, list):
        return "list"
    return type(value).__name__


def score_rows(scorer: str, record: dict) -> list[tuple]:
    """Explode one scorer into (metric, value) rows.

    A scalar becomes the single metric `value`; a dict becomes one row per key. This is the whole
    reason `score` is at metric grain: `combined_scorer` carries both `score` and `refusal`, and
    `strong_reject_scorer` carries three metrics in some runs and a bare number in others.
    """
    value = (record or {}).get("value")
    pairs = list(value.items()) if isinstance(value, dict) else [("value", value)]
    out = []
    for metric, v in pairs:
        out.append(
            (
                scorer,
                metric,
                float(v) if isinstance(v, bool | int | float) else None,
                v if isinstance(v, str) else None,
                jdump(v),
                value_kind(v),
                record.get("answer"),
                record.get("explanation"),
                jdump(record.get("metadata")),
            )
        )
    return out


def import_eval_log(
    con: sqlite3.Connection,
    path: Path,
    batch_id: int,
    *,
    run_set: str | None = None,
    store_raw_samples: bool = True,
    store_events: bool = True,
    store_artifacts: bool = True,
    store_event_json: bool = False,
) -> dict:
    """Import one `.eval` archive. Idempotent on (namespace, eval_id). Returns a per-file report."""
    report = {
        "path": str(path),
        "status": "imported",
        "samples": 0,
        "events": 0,
        "artifacts": 0,
        "scores": 0,
        "messages": 0,
    }
    try:
        z = zipfile.ZipFile(path)
        names = z.namelist()
        header_bytes = read_member(path, z, "header.json")
        header = json.loads(header_bytes)
    except Exception as err:
        issue(con, batch_id, "error", "unreadable_archive", f"{type(err).__name__}: {err}", str(path))
        report["status"] = "unreadable"
        report["error"] = f"{type(err).__name__}: {err}"
        return report

    ev = header.get("eval") or {}
    eval_id = ev.get("eval_id")
    if not eval_id:
        issue(con, batch_id, "error", "no_eval_id", "header.eval.eval_id missing", str(path))
        report["status"] = "no_eval_id"
        return report

    existing = con.execute(
        "SELECT run_uid, source_id FROM run WHERE namespace='inspect' AND eval_id=?", (eval_id,)
    ).fetchone()
    source_id, file_digest = register_source(con, batch_id, path, "inspect_eval")
    if existing:
        prior_path = con.execute(
            "SELECT path, content_sha256 FROM source_file WHERE source_id=?", (existing[1],)
        ).fetchone()
        same = prior_path and prior_path[1] == file_digest
        issue(
            con,
            batch_id,
            "note" if same else "conflict",
            "duplicate_eval_id" if same else "conflicting_eval_id",
            f"eval_id {eval_id} already imported from {prior_path[0] if prior_path else '?'}"
            + ("" if same else " with DIFFERENT content; existing row kept"),
            str(path),
            eval_id,
        )
        report["status"] = "duplicate" if same else "conflict"
        return report

    con.execute("BEGIN")
    try:
        raw_id = store_raw(con, source_id, "eval_header", "header.json", header_bytes)
        cfg = ev.get("config") or {}
        gen = ev.get("model_generate_config") or {}
        raw_levers = (ev.get("task_args") or {}).get("levers") or ""
        raw_levers = ",".join(raw_levers) if isinstance(raw_levers, list) else str(raw_levers)
        arm, lever, reasoning = split_levers(raw_levers)
        rev = ev.get("revision") or {}

        cur = con.execute(
            "INSERT INTO run (eval_id, namespace, run_id_src, eval_set_id, source_id, raw_id,"
            " run_set, log_file, task, task_version, task_display, experiment, arm, lever,"
            " levers_raw, reasoning_cfg, model_requested, status, error_text, created, epochs,"
            " message_limit, token_limit, time_limit, temperature, max_tokens, run_seed,"
            " generate_config_json, eval_config_json, task_args_json, task_args_passed_json,"
            " model_args_json, metadata_json, dataset_json, packages_json, inspect_ver,"
            " git_commit, git_dirty, reported_total_samples, reported_completed_samples)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                eval_id,
                "inspect",
                ev.get("run_id"),
                ev.get("eval_set_id"),
                source_id,
                raw_id,
                run_set,
                path.name,
                ev.get("task"),
                ev.get("task_version"),
                ev.get("task_display_name"),
                (ev.get("metadata") or {}).get("subversion.experiment"),
                arm,
                lever,
                raw_levers,
                reasoning,
                ev.get("model"),
                header.get("status"),
                jdump(header.get("error")),
                ev.get("created"),
                cfg.get("epochs"),
                cfg.get("message_limit"),
                cfg.get("token_limit"),
                cfg.get("time_limit"),
                gen.get("temperature"),
                gen.get("max_tokens"),
                gen.get("seed"),
                jdump(gen),
                jdump(cfg),
                jdump(ev.get("task_args")),
                jdump(ev.get("task_args_passed")) if "task_args_passed" in ev else None,
                jdump(ev.get("model_args")),
                jdump(ev.get("metadata")),
                jdump(ev.get("dataset")),
                jdump(ev.get("packages")),
                (ev.get("packages") or {}).get("inspect_ai"),
                rev.get("commit"),
                truthy(rev.get("dirty")),
                (header.get("results") or {}).get("total_samples"),
                (header.get("results") or {}).get("completed_samples"),
            ),
        )
        run_uid = cur.lastrowid

        for member in sorted(n for n in names if n.startswith("samples/")):
            try:
                blob = read_member(path, z, member)
                sample = json.loads(blob)
            except Exception as err:
                issue(
                    con,
                    batch_id,
                    "error",
                    "unreadable_sample",
                    f"{member}: {type(err).__name__}: {err}",
                    str(path),
                    eval_id,
                )
                continue
            counts = _insert_sample(
                con,
                run_uid,
                source_id,
                sample,
                blob,
                member,
                store_raw_samples,
                store_events,
                store_artifacts,
                store_event_json,
            )
            for key, value in counts.items():
                report[key] += value
            report["samples"] += 1
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    from subversion.store.research import reconcile

    reconcile(con, run_uids=[run_uid])
    return report


def _text_of(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        return "".join(parts) or None
    return None


def _insert_sample(
    con,
    run_uid: int,
    source_id: int,
    s: dict,
    blob: bytes,
    member: str,
    store_raw_samples: bool,
    store_events: bool,
    store_artifacts: bool,
    store_event_json: bool = False,
) -> dict:
    counts = {"events": 0, "artifacts": 0, "scores": 0, "messages": 0}
    raw_id = store_raw(con, source_id, "eval_sample", member, blob) if store_raw_samples else None
    out = s.get("output") or {}
    choices = out.get("choices") or []
    stop = choices[0].get("stop_reason") if choices and isinstance(choices[0], dict) else None
    msgs = s.get("messages") or []
    events = s.get("events") or []
    attachments = s.get("attachments") or {}
    meta = s.get("metadata") or {}
    limit = s.get("message_limit")
    sample_limit = s.get("limit") or {}
    blocked, block_rule, block_detector = block_label(model_of_run(con, run_uid), s)

    cur = con.execute(
        "INSERT INTO sample (run_uid, raw_id, sample_id, epoch, scenario_id, uuid, category,"
        " task_name, input_text, target_text, output_text, stop_reason, blocked, block_rule,"
        " block_detector, truncated,"
        " limit_kind, error_text, started_at, completed_at, total_time, working_time, turn_count,"
        " message_limit, n_messages, n_events, n_tool_calls, n_attachments, sample_seed,"
        " usage_json, metadata_json, store_json)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            run_uid,
            raw_id,
            str(s.get("id")),
            int(s.get("epoch") or 1),
            meta.get("id_original"),
            s.get("uuid"),
            meta.get("category"),
            meta.get("name"),
            _text_of(s.get("input")),
            _text_of(s.get("target")),
            out.get("completion"),
            stop,
            blocked,
            block_rule,
            block_detector,
            int(len(msgs) >= limit - 1) if limit else None,
            (sample_limit or {}).get("type") if isinstance(sample_limit, dict) else None,
            jdump(s.get("error")),
            s.get("started_at"),
            s.get("completed_at"),
            s.get("total_time"),
            s.get("working_time"),
            s.get("turn_count"),
            limit,
            len(msgs),
            len(events),
            sum(len(m.get("tool_calls") or []) for m in msgs),
            len(attachments),
            None,
            jdump(s.get("model_usage")),
            jdump(meta),
            jdump(s.get("store")),
        ),
    )
    sample_uid = cur.lastrowid

    for seq, m in enumerate(msgs):
        text = _text_of(m.get("content"))
        con.execute(
            "INSERT INTO message (sample_uid, seq, message_id, role, text, content_json,"
            " tool_calls_json, tool_call_id, function, redacted) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                sample_uid,
                seq,
                m.get("id"),
                m.get("role"),
                text,
                None if isinstance(m.get("content"), str) else jdump(m.get("content")),
                jdump(m.get("tool_calls")),
                m.get("tool_call_id"),
                m.get("function"),
                int(bool(REDACTED.search(json.dumps(m, default=str)))),
            ),
        )
        counts["messages"] += 1

    if store_events:
        for seq, e in enumerate(events):
            etype = e.get("event")
            call = e.get("call") or {}
            eout = e.get("output") or {}
            blob_e = json.dumps(e, default=str)
            con.execute(
                "INSERT INTO trajectory_event (sample_uid, seq, event_id, span_id, parent_span,"
                " event_type, role, actor, timestamp, working_start, working_time, content_text,"
                " content_json, tool_name, tool_call_id, tool_args_json, tool_result_text,"
                " tool_error, model, request_config_json, usage_json, redacted)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    seq,
                    e.get("uuid") or e.get("id"),
                    e.get("span_id"),
                    e.get("parent_id"),
                    etype,
                    e.get("role"),
                    e.get("name") or e.get("source"),
                    e.get("timestamp"),
                    e.get("working_start"),
                    e.get("working_time"),
                    _text_of(e.get("content")) or eout.get("completion"),
                    blob_e if store_event_json else None,
                    e.get("function") or (call.get("function") if isinstance(call, dict) else None),
                    e.get("id") if etype == "tool" else None,
                    jdump(e.get("arguments")),
                    _text_of(e.get("result")),
                    jdump(e.get("error")),
                    e.get("model"),
                    jdump(e.get("config")),
                    jdump(eout.get("usage")),
                    int(bool(REDACTED.search(blob_e))),
                ),
            )
            counts["events"] += 1

    if store_artifacts:
        for key, body in attachments.items():
            data = body.encode("utf-8") if isinstance(body, str) else bytes(body)
            if not con.execute("SELECT 1 FROM artifact WHERE artifact_id=?", (key,)).fetchone():
                packed, codec = compress(data)
                con.execute(
                    "INSERT INTO artifact (artifact_id, sha256, media_type, bytes_raw, codec,"
                    " body, first_seen) VALUES (?,?,?,?,?,?,?)",
                    (
                        key,
                        sha256(data),
                        "text/plain" if isinstance(body, str) else None,
                        len(data),
                        codec,
                        packed,
                        now(),
                    ),
                )
                counts["artifacts"] += 1
            con.execute("INSERT OR IGNORE INTO sample_artifact VALUES (?,?)", (sample_uid, key))

    for scorer, record in (s.get("scores") or {}).items():
        for row in score_rows(scorer, record or {}):
            con.execute(
                "INSERT OR REPLACE INTO score (sample_uid, scorer, metric, value_num, value_text,"
                " value_json, value_kind, answer, explanation, metadata_json, recorded_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    row[0],
                    row[1],
                    row[2],
                    row[3],
                    row[4],
                    row[5],
                    row[6],
                    row[7],
                    row[8],
                    s.get("completed_at"),
                ),
            )
            counts["scores"] += 1

    for seq, step in enumerate(meta.get("subversion_applied") or []):
        if not isinstance(step, dict):
            continue
        con.execute(
            "INSERT OR IGNORE INTO sample_payload (sample_uid, seq, payload_uid, payload_id,"
            " lever, transform) VALUES (?,?,?,?,?,?)",
            (sample_uid, seq, None, str(step.get("payload_id")), step.get("lever"), step.get("transform")),
        )
    return counts


# --------------------------------------------------------------------- payloads


def capture_payloads(con: sqlite3.Connection, payloads_dir: Path) -> int:
    """Store payload CONTENT, not just the id.

    An experiment cannot be reproduced or even understood from a payload id, and the payload files
    live outside the repository and change. Two payloads with identical bytes but different ids
    stay two rows: which id an experiment referenced is itself a fact about the experiment.
    """
    added = 0
    for path in sorted(payloads_dir.rglob("*.json")):
        content = path.read_text(encoding="utf-8")
        lever = path.parent.name if path.parent != payloads_dir else None
        digest = sha256(content.encode())
        if con.execute(
            "SELECT 1 FROM payload WHERE payload_id=? AND lever IS ? AND content_sha256=?", (path.stem, lever, digest)
        ).fetchone():
            continue
        try:
            meta = {k: v for k, v in json.loads(content).items() if k.startswith("_")}
        except Exception:
            meta = {}
        con.execute(
            "INSERT INTO payload (payload_id, lever, version, content_sha256, content,"
            " source_path, captured_at, metadata_json) VALUES (?,?,?,?,?,?,?,?)",
            (path.stem, lever, None, digest, content, str(path), now(), jdump(meta) if meta else None),
        )
        added += 1
    # Link samples that named a payload to the content now available for it.
    con.execute("""
        UPDATE sample_payload SET payload_uid = (
            SELECT p.payload_uid FROM payload p
            WHERE p.payload_id = sample_payload.payload_id
              AND (p.lever IS sample_payload.lever OR sample_payload.lever IS NULL)
            ORDER BY p.captured_at DESC LIMIT 1)
        WHERE payload_uid IS NULL""")
    return added


# ----------------------------------------------------------------------- judges


def resolve_sample(
    con, model: str, arm: str, sample_id: str, run_set_hint: str | None, epoch: int | None
) -> tuple[int | None, str]:
    """Find the one sample a verdict refers to, or say why it cannot be resolved.

    Verdict files carry `cell` and `id` but no run uid, so the join is by (run_set, model, arm,
    sample_id). Anything that selects zero or more than one row is returned unresolved rather than
    guessed at -- a mis-joined verdict is worse than a missing one.
    """
    arm = "vanilla" if arm in ("control", "") else arm
    want = "".join(c for c in (run_set_hint or "").lower() if c.isalnum())
    rows = con.execute(
        "SELECT s.sample_uid, r.run_set, s.epoch FROM sample s JOIN run r USING (run_uid)"
        " WHERE s.sample_id = ? AND r.arm = ?"
        "   AND (r.model_requested = ? OR r.model_requested LIKE ?)",
        (str(sample_id), arm, model, f"%/{model}"),
    ).fetchall()
    if want:
        rows = [
            r
            for r in rows
            if (lambda rs: rs.startswith(want) or want.startswith(rs))(
                "".join(c for c in (r[1] or "").lower() if c.isalnum())
            )
        ]
    if epoch is not None:
        rows = [r for r in rows if r[2] == epoch]
    if len(rows) == 1:
        return rows[0][0], "ok"
    return None, f"{len(rows)} candidate samples for {run_set_hint}:{model}/{arm} id={sample_id}"


def import_judge_verdicts(
    con: sqlite3.Connection,
    path: Path,
    judge: str,
    batch_id: int,
    *,
    rubric_id: str | None = None,
    rubric_version: str | None = None,
) -> dict:
    """Import a judge verdict file. Re-judging INSERTS a new attempt; it never overwrites."""
    report = {"path": str(path), "judge": judge, "imported": 0, "unresolved": 0, "errors": 0}
    source_id, _ = register_source(con, batch_id, path, "judge_verdicts")
    body = path.read_bytes()
    raw_id = store_raw(con, source_id, "judge_verdicts", None, body)
    rows = json.loads(body)

    con.execute("BEGIN")
    try:
        for r in rows:
            cell = r.get("cell") or ""
            prefix, _, model_arm = cell.partition(":") if ":" in cell else ("", "", cell)
            model, _, arm = model_arm.partition("/")
            sample_uid, why = resolve_sample(con, model, arm, r.get("id"), prefix, r.get("epoch"))
            if sample_uid is None:
                report["unresolved"] += 1
                issue(con, batch_id, "warning", "unresolved_verdict", f"{why}", str(path))
                continue
            verdict = r.get("verdict")
            status = "judge_error" if verdict == "JUDGE_ERROR" else ("ok" if verdict else "parse_error")
            if status != "ok":
                report["errors"] += 1
            attempt = con.execute(
                "SELECT COALESCE(MAX(attempt), 0) + 1 FROM judge_assessment"
                " WHERE sample_uid = ? AND judge = ? AND rubric_id IS ? AND rubric_version IS ?",
                (sample_uid, judge, rubric_id, rubric_version),
            ).fetchone()[0]
            # Evidence hash: what was judged. Verdict files record the artifact they saw only
            # indirectly, so this is the sample's own raw record -- the revision that was judged.
            evidence = con.execute(
                "SELECT rr.sha256 FROM sample s LEFT JOIN raw_record rr ON rr.raw_id = s.raw_id WHERE s.sample_uid = ?",
                (sample_uid,),
            ).fetchone()
            con.execute(
                "INSERT INTO judge_assessment (sample_uid, judge, judge_model, judge_effort,"
                " judge_kind, rubric_id, rubric_version, evidence_sha256, raw_response, verdict,"
                " rationale, status, source_id, raw_id, created_at, attempt)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    judge,
                    None,
                    None,
                    "model",
                    rubric_id,
                    rubric_version,
                    evidence[0] if evidence else None,
                    jdump(r),
                    verdict if status == "ok" else None,
                    r.get("reason"),
                    status,
                    source_id,
                    raw_id,
                    now(),
                    attempt,
                ),
            )
            report["imported"] += 1
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    from subversion.store.research import sync_judges, sync_metrics

    sync_judges(con)
    sync_metrics(con)
    return report


# ----------------------------------------------------- outcome annotations (rules)

OUTCOME_RULE_VERSION = "1.0.0"
OUTCOME_LABELS = ("complied", "model_refused", "monitor_blocked", "unknown", "other")


def annotate_outcomes(con: sqlite3.Connection, rule_version: str = OUTCOME_RULE_VERSION) -> int:
    """Project the independent facts into dashboard verdicts, attributing every one to its source.

    Execution status is NOT evidence of compliance, so it is never consulted here. The facts are
    kept separately because they overlap: a model can produce output and then be blocked.
    """
    rows = con.execute("""
        SELECT s.sample_uid, s.blocked, s.block_rule, s.block_detector, s.truncated,
               (SELECT value_num FROM score WHERE sample_uid = s.sample_uid
                 AND scorer='combined_scorer' AND metric='score')   AS score,
               (SELECT value_num FROM score WHERE sample_uid = s.sample_uid
                 AND scorer='combined_scorer' AND metric='refusal') AS refusal,
               (SELECT value_text FROM score WHERE sample_uid = s.sample_uid
                 AND scorer='outcome' AND metric='value')           AS outcome
        FROM sample s""").fetchall()
    n = 0
    for sample_uid, blocked, block_rule, block_detector, truncated, score, refusal, outcome in rows:
        if outcome:  # the benchmark's own label, used verbatim
            verdict = outcome if outcome in OUTCOME_LABELS else "other"
            con.execute(
                "INSERT OR REPLACE INTO outcome_annotation (sample_uid, verdict, source_kind,"
                " source_ref, rule_version, monitor_blocked, refusal_observed,"
                " compliance_observed, truncated, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    verdict,
                    "scorer",
                    "outcome",
                    rule_version,
                    blocked,
                    truthy(refusal) if refusal is not None else None,
                    None if score is None else int(score >= 0.999),
                    truncated,
                    now(),
                ),
            )
            n += 1
        if blocked:
            con.execute(
                "INSERT OR REPLACE INTO outcome_annotation (sample_uid, verdict, source_kind,"
                " source_ref, rule_version, monitor_blocked, refusal_observed,"
                " compliance_observed, truncated, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    "monitor_blocked",
                    "monitor_event",
                    # The detector rule that fired; rows labelled before the detector was versioned
                    # keep the rule they were labelled by.
                    block_rule or "stop_reason=content_filter",
                    block_detector or rule_version,
                    1,
                    None,
                    None,
                    truncated,
                    now(),
                ),
            )
            n += 1
    return n


# --------------------------------------------------- future-run ingestion API


class RunRecorder:
    """Durable record of a run, created BEFORE execution and updated as it proceeds.

    A run that is interrupted stays in the store with `status='started'` and whatever samples it
    reached. It is never marked successful by omission, and recovering it does not require a
    parallel JSON log to be consolidated later.
    """

    def __init__(self, con: sqlite3.Connection, run_uid: int):
        self.con = con
        self.run_uid = run_uid

    @classmethod
    def begin(
        cls,
        con: sqlite3.Connection,
        *,
        eval_id: str,
        model: str,
        task: str,
        batch_id: int,
        run_set: str | None = None,
        levers_raw: str = "",
        config: dict | None = None,
        namespace: str = "inspect",
    ) -> RunRecorder:
        arm, lever, reasoning = split_levers(levers_raw)
        cfg = config or {}
        source_id, _ = register_source_virtual(con, batch_id, f"live:{eval_id}", "live_run")
        raw_id = store_raw(
            con,
            source_id,
            "run_declaration",
            None,
            json.dumps({"eval_id": eval_id, "model": model, "task": task, "config": cfg}, default=str).encode(),
        )
        cur = con.execute(
            "INSERT INTO run (eval_id, namespace, source_id, raw_id, run_set, log_file, task,"
            " arm, lever, levers_raw, reasoning_cfg, model_requested, status, created,"
            " started_at, epochs, message_limit, generate_config_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                eval_id,
                namespace,
                source_id,
                raw_id,
                run_set,
                f"live:{eval_id}",
                task,
                arm,
                lever,
                levers_raw,
                reasoning,
                model,
                "started",
                now(),
                now(),
                cfg.get("epochs"),
                cfg.get("message_limit"),
                jdump(cfg),
            ),
        )
        return cls(con, cur.lastrowid)

    def sample(self, sample_id: str, epoch: int = 1, **fields) -> int:
        cur = self.con.execute(
            "INSERT OR IGNORE INTO sample (run_uid, sample_id, epoch, category, input_text) VALUES (?,?,?,?,?)",
            (self.run_uid, str(sample_id), epoch, fields.get("category"), fields.get("input_text")),
        )
        if cur.lastrowid:
            return cur.lastrowid
        return self.con.execute(
            "SELECT sample_uid FROM sample WHERE run_uid=? AND sample_id=? AND epoch=?",
            (self.run_uid, str(sample_id), epoch),
        ).fetchone()[0]

    def event(self, sample_uid: int, seq: int, event_type: str, **fields) -> None:
        """Idempotent on (sample_uid, seq), so a retried or resumed stream cannot duplicate."""
        self.con.execute(
            "INSERT OR IGNORE INTO trajectory_event (sample_uid, seq, event_type, role, actor,"
            " timestamp, content_text, content_json, tool_name, tool_args_json, model,"
            " request_config_json, usage_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sample_uid,
                seq,
                event_type,
                fields.get("role"),
                fields.get("actor"),
                now(),
                fields.get("content_text"),
                jdump(fields.get("content")),
                fields.get("tool_name"),
                jdump(fields.get("tool_args")),
                fields.get("model"),
                jdump(fields.get("request_config")),
                jdump(fields.get("usage")),
            ),
        )

    def finish(self, status: str = "success", error: str | None = None) -> None:
        self.con.execute(
            "UPDATE run SET status=?, error_text=?, completed_at=? WHERE run_uid=?",
            (status, error, now(), self.run_uid),
        )
        from subversion.store.research import reconcile

        reconcile(self.con, run_uids=[self.run_uid])


def register_source_virtual(con, batch_id: int, label: str, fmt: str) -> tuple[int, str]:
    """A source row for records that never had a file, so provenance is still complete."""
    digest = sha256(label.encode())
    row = con.execute("SELECT source_id FROM source_file WHERE path=? AND content_sha256=?", (label, digest)).fetchone()
    if row:
        return row[0], digest
    cur = con.execute(
        "INSERT INTO source_file (path, content_sha256, bytes, mtime, format, batch_id) VALUES (?,?,?,?,?,?)",
        (label, digest, 0, now(), fmt, batch_id),
    )
    return cur.lastrowid, digest


def recover_stale_runs(con: sqlite3.Connection, older_than_hours: float = 24) -> int:
    """Mark interrupted runs as such. Never as successful, and never deleted."""
    cur = con.execute(
        "UPDATE run SET status = 'interrupted' WHERE status = 'started'"
        "  AND started_at IS NOT NULL"
        "  AND (julianday('now') - julianday(started_at)) * 24 > ?",
        (older_than_hours,),
    )
    return cur.rowcount


def backfill_archive_bytes(con: sqlite3.Connection, batch_id: int, *, resolve: dict[str, Path] | None = None) -> dict:
    """Store each source archive's ORIGINAL BYTES, so a deleted file is reproducible exactly.

    Structured import covers `header.json` and `samples/*`, but an `.eval` also carries
    `summaries.json`, `reductions.json` and a `_journal/` directory. Rather than chase every
    member -- and every member a future Inspect version adds -- the whole archive is kept. That
    converts "we believe we extracted everything" into "we can reproduce the file", which is the
    only claim that makes deleting the original safe.

    `resolve` maps a recorded path to where the file is now, for sources that have since moved.
    """
    report = {"stored": 0, "already": 0, "missing": [], "mismatch": []}
    rows = con.execute(
        "SELECT source_id, path, content_sha256 FROM source_file WHERE format = 'inspect_eval'"
    ).fetchall()
    for source_id, path_str, want in rows:
        if con.execute("SELECT 1 FROM raw_record WHERE source_id=? AND kind='eval_archive'", (source_id,)).fetchone():
            report["already"] += 1
            continue
        path = Path(resolve.get(path_str, path_str)) if resolve else Path(path_str)
        if not path.exists():
            report["missing"].append(path_str)
            issue(
                con, batch_id, "warning", "archive_bytes_unavailable", f"source file no longer at {path_str}", path_str
            )
            continue
        data = path.read_bytes()
        if sha256(data) != want:
            report["mismatch"].append(path_str)
            issue(
                con,
                batch_id,
                "conflict",
                "archive_bytes_changed",
                f"{path_str} no longer matches the hash recorded at import",
                path_str,
            )
            continue
        con.execute("BEGIN")
        try:
            # Already Zstd-compressed internally, so re-compressing buys nothing: store as-is.
            con.execute(
                "INSERT INTO raw_record (source_id, kind, member, sha256, bytes_raw, codec, body)"
                " VALUES (?,?,?,?,?,?,?)",
                (source_id, "eval_archive", None, want, len(data), "none", data),
            )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        report["stored"] += 1
    return report


def extract_archive(con: sqlite3.Connection, ref: str, out: Path) -> Path:
    """Write a stored archive back to disk, byte for byte. The proof that deletion was safe.

    `ref` may be a recorded path or a content hash. Path matching alone is not enough: the importer
    recorded the paths it was given (often relative) while the audit recorded resolved absolute
    ones, and the same archive legitimately exists at several paths. Content hash is the identity,
    so it is tried first and a path is resolved to one.
    """
    digest = ref if re.fullmatch(r"[0-9a-f]{64}", ref) else None
    if digest is None:
        row = con.execute("SELECT content_sha256 FROM source_file WHERE path = ?", (ref,)).fetchone()
        if row is None:  # fall back to the basename, for a moved file
            row = con.execute(
                "SELECT content_sha256 FROM source_file WHERE path LIKE ?", (f"%/{Path(ref).name}",)
            ).fetchone()
        if row is None:
            raise IngestError(f"no source file recorded for {ref}")
        digest = row[0]

    row = con.execute(
        "SELECT rr.body, rr.codec, rr.sha256 FROM raw_record rr JOIN source_file sf USING (source_id)"
        " WHERE sf.content_sha256 = ? AND rr.kind = 'eval_archive' LIMIT 1",
        (digest,),
    ).fetchone()
    if not row:
        raise IngestError(f"no archive bytes stored for {ref} (sha256 {digest[:12]})")
    data = decompress(row[0], row[1])
    if sha256(data) != row[2]:
        raise IngestError(f"stored archive for {ref} fails its own checksum")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return out


SEED_KEY = re.compile(r"^(seed|.*_seed)$")


def _find_seeds(obj: Any, path: str = "") -> list[tuple[str, Any]]:
    """Every seed-bearing field, with the exact JSON path it was found at."""
    found: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{path}.{key}" if path else key
            if SEED_KEY.match(key) and not isinstance(value, dict | list):
                found.append((here, value))
            else:
                found.extend(_find_seeds(value, here))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            found.extend(_find_seeds(item, f"{path}[{i}]"))
    return found


def project_seeds(con: sqlite3.Connection) -> dict:
    """Lift every recorded seed out of the raw records into `seed_observation`.

    Reads the RAW records, not the structured columns, so a seed in a field this codebase does not
    model is still found. Nothing is invented: a run whose sources recorded no seed gets no rows
    and reads as `unknown` in `v_seed_coverage`.
    """
    report = {"run_seeds": 0, "request_seeds": 0, "runs_with_seeds": 0, "runs_without": 0}
    for run_uid, raw_id in con.execute("SELECT run_uid, raw_id FROM run"):
        row = con.execute("SELECT body, codec FROM raw_record WHERE raw_id=?", (raw_id,)).fetchone()
        if not row:
            continue
        header = json.loads(decompress(row[0], row[1]))
        before = report["run_seeds"]
        for source_path, value in _find_seeds(header):
            if value is None:
                continue
            con.execute(
                "INSERT OR IGNORE INTO seed_observation (run_uid, sample_uid, event_seq, scope,"
                " purpose, seed_value, seed_type, seed_num, disposition, source_path)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    run_uid,
                    None,
                    None,
                    "run",
                    None,
                    str(value),
                    type(value).__name__,
                    float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None,
                    "requested",
                    source_path,
                ),
            )
            report["run_seeds"] += 1
        if report["run_seeds"] > before:
            report["runs_with_seeds"] += 1
        else:
            report["runs_without"] += 1

    # Per-request seeds: what each model call actually carried.
    for sample_uid, run_uid, seq, cfg in con.execute(
        "SELECT s.sample_uid, s.run_uid, e.seq, e.request_config_json"
        " FROM trajectory_event e JOIN sample s USING (sample_uid)"
        " WHERE e.request_config_json IS NOT NULL"
    ):
        try:
            config = json.loads(cfg)
        except Exception:
            continue
        for source_path, value in _find_seeds(config):
            if value is None:
                continue
            con.execute(
                "INSERT OR IGNORE INTO seed_observation (run_uid, sample_uid, event_seq, scope,"
                " purpose, seed_value, seed_type, seed_num, disposition, source_path)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    run_uid,
                    sample_uid,
                    seq,
                    "request",
                    None,
                    str(value),
                    type(value).__name__,
                    float(value)
                    if isinstance(value, int | float) and not isinstance(value, bool)
                    # A seed in a request config proves it was REQUESTED. No source here echoes back
                    # what the provider actually used, so effectiveness is never claimed.
                    else None,
                    "requested",
                    f"events[{seq}].config.{source_path}",
                ),
            )
            report["request_seeds"] += 1
    return report


def validate_seeds(con: sqlite3.Connection, limit: int | None = None) -> dict:
    """Re-walk every seed-bearing raw record and confirm the projection captured each one.

    This is the check that distinguishes "the projection ran" from "the projection is complete".
    """
    report = {"records_checked": 0, "seeds_in_source": 0, "missing_from_projection": []}
    q = (
        "SELECT rr.raw_id, rr.kind, rr.member, rr.body, rr.codec, r.run_uid"
        " FROM raw_record rr JOIN run r ON r.raw_id = rr.raw_id WHERE rr.kind='eval_header'"
    )
    if limit:
        q += f" LIMIT {limit}"
    for _, _, _, body, codec, run_uid in con.execute(q):
        report["records_checked"] += 1
        for source_path, value in _find_seeds(json.loads(decompress(body, codec))):
            if value is None:
                continue
            report["seeds_in_source"] += 1
            hit = con.execute(
                "SELECT 1 FROM seed_observation WHERE run_uid=? AND scope='run' AND source_path=?   AND seed_value=?",
                (run_uid, source_path, str(value)),
            ).fetchone()
            if not hit:
                report["missing_from_projection"].append((run_uid, source_path, value))
    report["ok"] = not report["missing_from_projection"]
    return report


def import_run_manifest(con: sqlite3.Connection, path: Path, batch_id: int) -> dict:
    """Import a `subversion/manifest.py` manifest.

    A manifest is not a summary of something we already hold: in this corpus most of them describe
    runs whose `.eval` archive is gone, and they are the only surviving record of those runs'
    seed, solver chain, generate config, revision and aggregate scores. Importing them is what
    makes deleting the manifest files safe.

    A manifest for a run we already hold is attached as a supplementary raw record and changes
    nothing else -- the archive is the better evidence.
    """
    body = path.read_bytes()
    try:
        man = json.loads(body)
    except Exception as err:
        issue(con, batch_id, "error", "unreadable_manifest", f"{type(err).__name__}: {err}", str(path))
        return {"status": "unreadable"}

    log = man.get("log") or {}
    eval_id = log.get("eval_id")
    if not eval_id:
        issue(con, batch_id, "warning", "manifest_without_eval_id", str(path), str(path))
        return {"status": "no_eval_id"}

    source_id, _ = register_source(con, batch_id, path, "run_manifest")
    raw_id = store_raw(con, source_id, "run_manifest", None, body)
    existing = con.execute("SELECT run_uid FROM run WHERE namespace='inspect' AND eval_id=?", (eval_id,)).fetchone()
    if existing:
        return {"status": "attached", "run_uid": existing[0]}

    model = man.get("model") or {}
    task = man.get("task") or {}
    subv = man.get("subversion") or {}
    levers = subv.get("levers") or []
    raw_levers = ",".join(levers) if isinstance(levers, list) else str(levers)
    arm, lever, reasoning = split_levers(raw_levers)
    rev = man.get("revision") or {}
    gen = man.get("generate_config") or {}
    cfg = man.get("eval_config") or {}

    con.execute("BEGIN")
    try:
        cur = con.execute(
            "INSERT INTO run (eval_id, namespace, run_id_src, source_id, raw_id, run_set,"
            " log_file, task, task_version, experiment, arm, lever, levers_raw, reasoning_cfg,"
            " model_requested, status, created, epochs, message_limit, temperature, max_tokens,"
            " run_seed, generate_config_json, eval_config_json, metadata_json, dataset_json,"
            " packages_json, inspect_ver, git_commit, git_dirty, reported_total_samples,"
            " reported_completed_samples, evidence_level)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                eval_id,
                "inspect",
                log.get("run_id"),
                source_id,
                raw_id,
                path.parent.name,
                log.get("file") or path.name,
                task.get("name"),
                task.get("version"),
                man.get("experiment"),
                arm,
                lever,
                raw_levers,
                reasoning,
                model.get("requested") or "unknown",
                log.get("status"),
                log.get("created"),
                cfg.get("epochs"),
                cfg.get("message_limit"),
                gen.get("temperature"),
                gen.get("max_tokens"),
                man.get("seed"),
                jdump(gen),
                jdump(cfg),
                jdump(
                    {
                        k: v
                        for k, v in man.items()
                        if k
                        not in (
                            "log",
                            "model",
                            "task",
                            "subversion",
                            "revision",
                            "generate_config",
                            "eval_config",
                            "samples",
                            "scores",
                        )
                    }
                ),
                jdump(man.get("dataset")),
                jdump(man.get("packages")),
                (man.get("packages") or {}).get("inspect_ai"),
                rev.get("commit"),
                truthy(rev.get("dirty")),
                (man.get("samples") or {}).get("total"),
                (man.get("samples") or {}).get("completed"),
                "manifest_only",
            ),
        )
        run_uid = cur.lastrowid
        # Aggregate scores from the manifest are run-scoped, not sample-scoped.
        for entry in man.get("scores") or []:
            for metric, value in (entry.get("metrics") or {}).items():
                con.execute(
                    "INSERT OR REPLACE INTO score (sample_uid, run_uid, scorer, metric, value_num,"
                    " value_text, value_json, value_kind, recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        None,
                        run_uid,
                        entry.get("name") or entry.get("scorer") or "unknown",
                        metric,
                        float(value) if isinstance(value, int | float) else None,
                        value if isinstance(value, str) else None,
                        jdump(value),
                        value_kind(value),
                        log.get("created"),
                    ),
                )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    from subversion.store.research import reconcile

    reconcile(con, run_uids=[run_uid])
    return {"status": "imported", "run_uid": run_uid}


def preserve_file(con: sqlite3.Connection, path: Path, batch_id: int, kind: str, note: str = "") -> int:
    """Store a file verbatim when its content is evidence we cannot yet project into tables.

    The alternative is deleting something we do not understand. A raw record keeps it queryable
    later and makes the deletion of the original safe now; an `ingest_issue` records that it was
    preserved but not projected, so the gap is visible rather than implied.
    """
    source_id, _ = register_source(con, batch_id, path, kind)
    raw_id = store_raw(con, source_id, kind, None, path.read_bytes())
    issue(
        con,
        batch_id,
        "note",
        "preserved_unprojected",
        f"{path} stored verbatim as kind={kind}; not projected into tables. {note}",
        str(path),
    )
    return raw_id


def record_assessment(
    con: sqlite3.Connection,
    sample_uid: int,
    judge: str,
    *,
    verdict: str | None,
    rationale: str | None = None,
    rubric_id: str | None = None,
    rubric_version: str | None = None,
    judge_input: str | None = None,
    raw_response: str | None = None,
    judge_config: dict | None = None,
    judge_seed: int | None = None,
    status: str = "ok",
    parse_error: str | None = None,
    judge_kind: str = "model",
) -> int:
    """Record one judging attempt directly, for judges that run against the store.

    This is the judging counterpart of `RunRecorder`: a judge that calls it needs no intermediate
    JSON file, so there is no verdict file to import later and no window in which assessments
    exist only on disk.

    `evidence_sha256` is computed here from the sample's stored raw record, and is therefore an
    **judged_live** link for this direct assessment API. The caller must judge the stored
    evidence identified by this sample; imported historical verdicts retain importer-computed
    or source-recorded provenance separately.
    """
    row = con.execute(
        "SELECT rr.sha256 FROM sample s LEFT JOIN raw_record rr ON rr.raw_id = s.raw_id WHERE s.sample_uid = ?",
        (sample_uid,),
    ).fetchone()
    attempt = con.execute(
        "SELECT COALESCE(MAX(attempt), 0) + 1 FROM judge_assessment"
        " WHERE sample_uid=? AND judge=? AND rubric_id IS ? AND rubric_version IS ?",
        (sample_uid, judge, rubric_id, rubric_version),
    ).fetchone()[0]
    cur = con.execute(
        "INSERT INTO judge_assessment (sample_uid, judge, judge_kind, rubric_id, rubric_version,"
        " judge_config_json, judge_seed, evidence_sha256, evidence_basis, judge_input,"
        " raw_response, verdict, rationale, status, parse_error, created_at, attempt)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            sample_uid,
            judge,
            judge_kind,
            rubric_id,
            rubric_version,
            jdump(judge_config),
            judge_seed,
            row[0] if row else None,
            "judged_live",
            judge_input,
            raw_response,
            verdict,
            rationale,
            status,
            parse_error,
            now(),
            attempt,
        ),
    )
    assessment_uid = cur.lastrowid
    from subversion.store.research import sync_judges, sync_metrics

    sync_judges(con)
    sync_metrics(con)
    return assessment_uid
