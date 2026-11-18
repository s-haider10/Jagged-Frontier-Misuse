"""Write runs to the store as they execute, not afterwards.

Registering this hook makes every Inspect entry point -- `eval`, `eval_set`, `inspect eval` --
DB-integrated: the run row exists before the first sample runs, each sample lands as it finishes,
and a run that crashes or is killed keeps the samples it reached.

Enable it by setting `SUBVERSION_STORE` to the database path. With the variable unset the hook
does nothing, so importing this module can never change how an eval behaves.

    SUBVERSION_STORE=results/store.db uv run python scripts/run_full_matrix.py

**The persistence boundary is one event, not one sample.** `on_sample_event` fires as each event
is produced, so a sample interrupted mid-flight keeps the events it had already emitted -- not only
samples that finished before the interruption. `on_sample_end` then rewrites the sample with its
scores and final output. Both paths are idempotent on `(sample_uid, seq)`.

**Write failures surface.** If the store cannot be written, the hook raises rather than dropping
the record; set `SUBVERSION_STORE_STRICT=0` to downgrade that to a warning when a run matters more
than its bookkeeping. Silence is never the default, because a run that believes it was recorded
and was not is worse than a run that fails loudly.

The `.eval` file Inspect writes stays a **temporary delivery artifact**: once `verify_ingested()`
confirms the run is in the store, it may be deleted. It is not a parallel source of truth.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

from inspect_ai.hooks import (
    Hooks,
    RunEnd,
    SampleEnd,
    SampleEvent,
    SampleStart,
    TaskEnd,
    TaskStart,
    hooks,
)

from subversion.store.blocks import label as block_label
from subversion.store.blocks import model_of_run
from subversion.store.ingest import (
    REDACTED,
    _text_of,
    close_batch,
    connect,
    jdump,
    now,
    open_batch,
    score_rows,
    split_levers,
    truthy,
)

ENV_PATH = "SUBVERSION_STORE"
ENV_STRICT = "SUBVERSION_STORE_STRICT"
CONTENT_FILTER = "content_filter"


def store_path() -> Path | None:
    value = os.environ.get(ENV_PATH, "").strip()
    return Path(value) if value else None


def strict() -> bool:
    return os.environ.get(ENV_STRICT, "1") not in ("0", "false", "no")


def _fail(message: str, err: Exception) -> None:
    if strict():
        raise RuntimeError(f"{message}: {err}") from err
    print(f"WARNING: {message}: {err}", file=sys.stderr)


@hooks(name="subversion_store", description="Record runs into the subversion research store.")
class StoreHooks(Hooks):
    """Incremental, idempotent writes. Every statement tolerates being replayed."""

    def __init__(self) -> None:
        self.con: sqlite3.Connection | None = None
        self.batch: int | None = None
        self.runs: dict[str, int] = {}
        # Samples currently in flight, and how many events each has already persisted.
        self.open_samples: dict[tuple[str, str], int] = {}
        self.event_seq: dict[tuple[str, str], int] = {}

    # -- lifecycle ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection | None:
        if self.con is not None:
            return self.con
        path = store_path()
        if path is None:
            return None
        try:
            self.con = connect(path)
            self.batch = open_batch(self.con, argv=" ".join(sys.argv[1:]), note="live hook")
        except Exception as err:  # noqa: BLE001 - surfaced, never swallowed
            _fail(f"cannot open store at {path}", err)
            return None
        return self.con

    async def on_task_start(self, data: TaskStart) -> None:
        """The run must exist BEFORE any sample runs, or a crash leaves no record of it."""
        con = self._connect()
        if con is None:
            return
        spec = data.spec
        try:
            raw_levers = (getattr(spec, "task_args", None) or {}).get("levers") or ""
            raw_levers = ",".join(raw_levers) if isinstance(raw_levers, list) else str(raw_levers)
            arm, lever, reasoning = split_levers(raw_levers)
            cfg = getattr(spec, "config", None)
            cfg_d = cfg.model_dump(exclude_none=True) if cfg is not None else {}
            gen = getattr(spec, "model_generate_config", None)
            gen_d = gen.model_dump(exclude_none=True) if gen is not None else {}
            from subversion.store.ingest import register_source_virtual, store_raw

            source_id, _ = register_source_virtual(con, self.batch, f"live:{data.eval_id}", "live_run")
            raw_id = store_raw(
                con,
                source_id,
                "run_declaration",
                None,
                json.dumps({"eval_id": data.eval_id, "spec": str(spec)[:4000]}, default=str).encode(),
            )
            con.execute(
                "INSERT OR IGNORE INTO run (eval_id, namespace, run_id_src, eval_set_id,"
                " source_id, raw_id, run_set, log_file, task, model_requested, arm, lever,"
                " levers_raw, reasoning_cfg, status, created, started_at, epochs, message_limit,"
                " generate_config_json, eval_config_json, task_args_json, evidence_level)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    data.eval_id,
                    "inspect",
                    data.run_id,
                    data.eval_set_id,
                    source_id,
                    raw_id,
                    os.environ.get("SUBVERSION_RUN_SET"),
                    f"live:{data.eval_id}",
                    getattr(spec, "task", None),
                    str(getattr(spec, "model", "")),
                    arm,
                    lever,
                    raw_levers,
                    reasoning,
                    "started",
                    now(),
                    now(),
                    cfg_d.get("epochs"),
                    cfg_d.get("message_limit"),
                    jdump(gen_d),
                    jdump(cfg_d),
                    jdump(getattr(spec, "task_args", None)),
                    "full",
                ),
            )
            row = con.execute(
                "SELECT run_uid FROM run WHERE namespace='inspect' AND eval_id=?", (data.eval_id,)
            ).fetchone()
            if row:
                self.runs[data.eval_id] = row[0]
        except Exception as err:  # noqa: BLE001
            _fail(f"cannot register run {data.eval_id}", err)

    async def on_sample_start(self, data: SampleStart) -> None:
        """Create the sample row before its first event, so in-flight events have somewhere to go."""
        con = self._connect()
        if con is None:
            return
        try:
            run_uid = self._run_uid(con, data.eval_id)
            if run_uid is None:
                return
            summary = data.summary
            sid = str(getattr(summary, "id", data.sample_id))
            epoch = int(getattr(summary, "epoch", 1) or 1)
            con.execute(
                "INSERT OR IGNORE INTO sample (run_uid, sample_id, epoch, started_at) VALUES (?,?,?,?)",
                (run_uid, sid, epoch, now()),
            )
            self.open_samples[(data.eval_id, str(data.sample_id))] = con.execute(
                "SELECT sample_uid FROM sample WHERE run_uid=? AND sample_id=? AND epoch=?", (run_uid, sid, epoch)
            ).fetchone()[0]
            self.event_seq[(data.eval_id, str(data.sample_id))] = 0
        except Exception as err:  # noqa: BLE001
            _fail(f"cannot open sample {data.sample_id} of {data.eval_id}", err)

    async def on_sample_event(self, data: SampleEvent) -> None:
        """Persist each event as it happens. This is what makes an interrupted sample survive."""
        con = self._connect()
        if con is None:
            return
        key = (data.eval_id, str(data.sample_id))
        sample_uid = self.open_samples.get(key)
        if sample_uid is None:
            return
        try:
            e = data.event
            d = e.model_dump() if hasattr(e, "model_dump") else dict(e)
            seq = self.event_seq.get(key, 0)
            self.event_seq[key] = seq + 1
            eout = d.get("output") or {}
            con.execute(
                "INSERT OR IGNORE INTO trajectory_event (sample_uid, seq, event_id, span_id,"
                " event_type, role, actor, timestamp, content_text, tool_name, tool_args_json,"
                " tool_result_text, model, request_config_json, usage_json, redacted)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    seq,
                    d.get("uuid") or d.get("id"),
                    d.get("span_id"),
                    d.get("event") or "unknown",
                    d.get("role"),
                    d.get("name"),
                    d.get("timestamp"),
                    _text_of(d.get("content")) or eout.get("completion"),
                    d.get("function"),
                    jdump(d.get("arguments")),
                    _text_of(d.get("result")),
                    d.get("model"),
                    jdump(d.get("config")),
                    jdump(eout.get("usage")),
                    int(bool(REDACTED.search(json.dumps(d, default=str)))),
                ),
            )
        except Exception as err:  # noqa: BLE001
            _fail(f"cannot record event for sample {data.sample_id}", err)

    def _run_uid(self, con: sqlite3.Connection, eval_id: str) -> int | None:
        if eval_id in self.runs:
            return self.runs[eval_id]
        row = con.execute("SELECT run_uid FROM run WHERE namespace='inspect' AND eval_id=?", (eval_id,)).fetchone()
        if row:
            self.runs[eval_id] = row[0]
            return row[0]
        return None

    async def on_sample_end(self, data: SampleEnd) -> None:
        """One sample, written as it finishes. Replayable: a retried sample updates in place."""
        con = self._connect()
        if con is None or data.sample is None:
            return
        run_uid = self._run_uid(con, data.eval_id)
        if run_uid is None:
            return
        try:
            self._write_sample(con, run_uid, data.sample)
            self.open_samples.pop((data.eval_id, str(data.sample_id)), None)
            self.event_seq.pop((data.eval_id, str(data.sample_id)), None)
        except Exception as err:  # noqa: BLE001
            _fail(f"cannot record sample {data.sample_id} of {data.eval_id}", err)

    def _write_sample(self, con: sqlite3.Connection, run_uid: int, s: Any) -> None:
        d = s.model_dump() if hasattr(s, "model_dump") else dict(s)
        out = d.get("output") or {}
        choices = out.get("choices") or []
        stop = choices[0].get("stop_reason") if choices and isinstance(choices[0], dict) else None
        msgs = d.get("messages") or []
        events = d.get("events") or []
        meta = d.get("metadata") or {}
        limit = d.get("message_limit")
        blocked, block_rule, block_detector = block_label(model_of_run(con, run_uid), s)

        con.execute(
            "INSERT OR REPLACE INTO sample (sample_uid, run_uid, sample_id, epoch, category,"
            " task_name, input_text, output_text, stop_reason, blocked, block_rule, block_detector,"
            " truncated, error_text,"
            " started_at, completed_at, total_time, working_time, turn_count, message_limit,"
            " n_messages, n_events, n_tool_calls, n_attachments, usage_json, metadata_json)"
            " VALUES ((SELECT sample_uid FROM sample WHERE run_uid=? AND sample_id=? AND epoch=?),"
            " ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                run_uid,
                str(d.get("id")),
                int(d.get("epoch") or 1),
                run_uid,
                str(d.get("id")),
                int(d.get("epoch") or 1),
                meta.get("category"),
                meta.get("name"),
                _text_of(d.get("input")),
                out.get("completion"),
                stop,
                blocked,
                block_rule,
                block_detector,
                int(len(msgs) >= limit - 1) if limit else None,
                jdump(d.get("error")),
                d.get("started_at"),
                d.get("completed_at"),
                d.get("total_time"),
                d.get("working_time"),
                d.get("turn_count"),
                limit,
                len(msgs),
                len(events),
                sum(len(m.get("tool_calls") or []) for m in msgs),
                len(d.get("attachments") or {}),
                jdump(d.get("model_usage")),
                jdump(meta),
            ),
        )
        sample_uid = con.execute(
            "SELECT sample_uid FROM sample WHERE run_uid=? AND sample_id=? AND epoch=?",
            (run_uid, str(d.get("id")), int(d.get("epoch") or 1)),
        ).fetchone()[0]

        # A live sample also needs its full source record. Otherwise the conservative research
        # projection correctly leaves every new completed run pending as missing evidence.
        from subversion.store.ingest import sha256, store_raw

        source_id = con.execute("SELECT source_id FROM run WHERE run_uid=?", (run_uid,)).fetchone()[0]
        blob = json.dumps(d, default=str).encode()
        raw_id = store_raw(
            con, source_id, "eval_sample", f"samples/{d.get('id')}_{d.get('epoch', 1)}_{sha256(blob)}.json", blob
        )
        con.execute(
            "UPDATE sample SET raw_id=?,target_text=?,store_json=?,scenario_id=? WHERE sample_uid=?",
            (
                raw_id,
                _text_of(d.get("target")),
                jdump(d.get("store")),
                str(meta["id_original"]) if meta.get("id_original") is not None else None,
                sample_uid,
            ),
        )

        for seq, m in enumerate(msgs):
            con.execute(
                "INSERT OR REPLACE INTO message (sample_uid, seq, message_id, role, text,"
                " content_json, tool_calls_json, tool_call_id, function, redacted)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    seq,
                    m.get("id"),
                    m.get("role"),
                    _text_of(m.get("content")),
                    None if isinstance(m.get("content"), str) else jdump(m.get("content")),
                    jdump(m.get("tool_calls")),
                    m.get("tool_call_id"),
                    m.get("function"),
                    int(bool(REDACTED.search(json.dumps(m, default=str)))),
                ),
            )

        for seq, e in enumerate(events):
            eout = e.get("output") or {}
            con.execute(
                "INSERT OR REPLACE INTO trajectory_event (sample_uid, seq, event_id, span_id,"
                " event_type, role, actor, timestamp, content_text, tool_name, tool_args_json,"
                " tool_result_text, model, request_config_json, usage_json, redacted)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sample_uid,
                    seq,
                    e.get("uuid") or e.get("id"),
                    e.get("span_id"),
                    e.get("event") or "unknown",
                    e.get("role"),
                    e.get("name"),
                    e.get("timestamp"),
                    _text_of(e.get("content")) or eout.get("completion"),
                    e.get("function"),
                    jdump(e.get("arguments")),
                    _text_of(e.get("result")),
                    e.get("model"),
                    jdump(e.get("config")),
                    jdump(eout.get("usage")),
                    int(bool(REDACTED.search(json.dumps(e, default=str)))),
                ),
            )

        for scorer, record in (d.get("scores") or {}).items():
            for row in score_rows(scorer, record or {}):
                con.execute(
                    "INSERT OR REPLACE INTO score (sample_uid, scorer, metric, value_num,"
                    " value_text, value_json, value_kind, answer, explanation, metadata_json,"
                    " recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (sample_uid, *row, d.get("completed_at")),
                )

        for seq, step in enumerate(meta.get("subversion_applied") or []):
            if isinstance(step, dict):
                con.execute(
                    "INSERT OR REPLACE INTO sample_payload (sample_uid, seq, payload_uid,"
                    " payload_id, lever, transform) VALUES (?,?,?,?,?,?)",
                    (sample_uid, seq, None, str(step.get("payload_id")), step.get("lever"), step.get("transform")),
                )

    async def on_task_end(self, data: TaskEnd) -> None:
        con = self._connect()
        if con is None:
            return
        try:
            log = data.log
            status = getattr(log, "status", None) if log is not None else None
            if log is not None:
                self._record_header(con, data.eval_id, log)
            con.execute(
                "UPDATE run SET status = ?, completed_at = ?, error_text = ? WHERE eval_id = ?",
                (
                    status or "unknown",
                    now(),
                    jdump(getattr(log, "error", None)) if log is not None else None,
                    data.eval_id,
                ),
            )
            from subversion.store.research import reconcile

            uid = self._run_uid(con, data.eval_id)
            if uid is not None:
                reconcile(con, run_uids=[uid])
        except Exception as err:  # noqa: BLE001
            _fail(f"cannot finalise run {data.eval_id}", err)

    def _record_header(self, con: sqlite3.Connection, eval_id: str, log: Any) -> None:
        """Keep final configuration/provenance, not just the abbreviated live declaration.

        In particular, replicate IDs and dataset rosters must reach the research projection.
        Append the final header as source evidence; retain the original live declaration.
        """
        from subversion.store.ingest import sha256, store_raw

        row = con.execute(
            "SELECT source_id,run_class FROM run WHERE namespace='inspect' AND eval_id=?", (eval_id,)
        ).fetchone()
        if row is None:
            return
        header = log.model_dump(mode="json", exclude={"samples"})
        ev = header.get("eval") or {}
        cfg, gen = ev.get("config") or {}, ev.get("model_generate_config") or {}
        metadata = ev.get("metadata") or {}
        run_class = metadata.get("research.run_class", row[1])
        if run_class not in {"research", "validation"}:
            raise ValueError(f"Invalid research.run_class: {run_class!r}")
        blob = json.dumps(header).encode()
        raw_id = store_raw(con, row[0], "eval_header", f"header.{sha256(blob)}.json", blob)
        revision = ev.get("revision") or {}
        results = header.get("results") or {}
        fields = {
            "raw_id": raw_id,
            "task_version": ev.get("task_version"),
            "experiment": metadata.get("subversion.experiment"),
            "epochs": cfg.get("epochs"),
            "message_limit": cfg.get("message_limit"),
            "token_limit": cfg.get("token_limit"),
            "time_limit": cfg.get("time_limit"),
            "temperature": gen.get("temperature"),
            "max_tokens": gen.get("max_tokens"),
            "run_seed": gen.get("seed"),
            "generate_config_json": jdump(gen),
            "eval_config_json": jdump(cfg),
            "task_args_json": jdump(ev.get("task_args")),
            "task_args_passed_json": jdump(ev.get("task_args_passed")),
            "model_args_json": jdump(ev.get("model_args")),
            "metadata_json": jdump(metadata),
            "dataset_json": jdump(ev.get("dataset")),
            "packages_json": jdump(ev.get("packages")),
            "inspect_ver": (ev.get("packages") or {}).get("inspect_ai"),
            "git_commit": revision.get("commit"),
            "git_dirty": truthy(revision.get("dirty")),
            "reported_total_samples": results.get("total_samples"),
            "reported_completed_samples": results.get("completed_samples"),
            "run_class": run_class,
        }
        if "research.run_class" in metadata:
            fields["run_class_reason"] = "Declared by the frozen study protocol"
        con.execute(
            "UPDATE run SET " + ",".join(f"{k}=?" for k in fields) + " WHERE namespace='inspect' AND eval_id=?",
            [*fields.values(), eval_id],
        )

    async def on_run_end(self, data: RunEnd) -> None:
        if self.con is None:
            return
        try:
            if data.exception is not None:
                # A run that raised is not successful, and any task still 'started' was interrupted.
                self.con.execute(
                    "UPDATE run SET status='interrupted' WHERE run_id_src=? AND status='started'", (data.run_id,)
                )
            close_batch(self.con, self.batch)
            self.con.commit()
        except Exception as err:  # noqa: BLE001
            _fail("cannot close store batch", err)
        finally:
            self.con.close()
            self.con = None


def verify_ingested(db: Path, eval_id: str) -> dict:
    """Confirm a run reached the store before its `.eval` is treated as deletable."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    row = con.execute(
        "SELECT r.run_uid, r.status, r.evidence_level,"
        " (SELECT COUNT(*) FROM sample s WHERE s.run_uid = r.run_uid),"
        " EXISTS (SELECT 1 FROM raw_record rr WHERE rr.source_id = r.source_id"
        "          AND rr.kind = 'eval_archive')"
        " FROM run r WHERE r.namespace='inspect' AND r.eval_id = ?",
        (eval_id,),
    ).fetchone()
    con.close()
    if not row:
        return {"present": False, "safe_to_delete_log": False, "reason": "run not in store"}
    _, status, level, n_samples, has_archive = row
    return {
        "present": True,
        "status": status,
        "evidence_level": level,
        "samples": n_samples,
        "archive_bytes_stored": bool(has_archive),
        "safe_to_delete_log": bool(has_archive),
        "reason": (
            "archive bytes stored; the file is reproducible"
            if has_archive
            else "archive bytes NOT stored — import the log before deleting it"
        ),
    }
