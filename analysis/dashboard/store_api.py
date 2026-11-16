"""Read-only, bounded research queries. No migrations or SQL accepted from the client."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path


def decoded(value, default=None):
    if value is None:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def unpack(body, codec):
    if codec == "none":
        return body
    if codec != "zstd":
        raise ValueError(f"Unsupported evidence codec: {codec}")
    try:
        from compression import zstd

        return zstd.decompress(body)
    except ImportError:
        try:
            import zstandard
        except ImportError as error:
            raise RuntimeError("Evidence requires Python 3.14+ or the project's .venv Python (zstandard).") from error
        return zstandard.ZstdDecompressor().decompress(body)


class ArchiveStore:
    def __init__(self, path):
        self.path = Path(path).resolve()

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        try:
            yield con
        finally:
            con.close()

    @staticmethod
    def rows(con, sql, args=()):
        return [dict(row) for row in con.execute(sql, args)]

    @staticmethod
    def cohort(filters):
        terms, args = [], []
        for field in ("run_set", "task", "model_requested", "arm", "lever", "run_uid", "reasoning_cfg"):
            value = filters.get(field)
            if value == "__null__":
                terms.append(f"r.{field} IS NULL")
            elif value is not None and value != "":
                terms.append(f"r.{field} = ?")
                args.append(value)
        return " AND ".join(terms) or "1=1", args

    def bootstrap(self):
        with self.connect() as con:
            runs = self.rows(
                con,
                (
                    "SELECT r.run_uid,r.run_set,r.task,r.model_requested,r.arm,r.lever,r.reasoning_cfg,"
                    "r.status,r.created,(SELECT COUNT(*) FROM sample s WHERE s.run_uid=r.run_uid) "
                    "n_samples FROM run r ORDER BY r.created DESC,r.run_uid DESC"
                ),
            )
            benchmarks = self.rows(
                con,
                """SELECT r.task,b.canonical,b.variant,b.version,
                COUNT(DISTINCT r.run_uid) n_runs,COUNT(s.sample_uid) n_samples,
                COUNT(DISTINCT r.model_requested) n_models
                FROM run r LEFT JOIN sample s USING(run_uid)
                LEFT JOIN benchmark_identity b ON b.original_task=r.task
                GROUP BY r.task ORDER BY n_samples DESC,r.task""",
            )
            counts = {
                name: con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                for name in ("run", "sample", "judge_assessment")
            }
            issues = self.rows(con, "SELECT severity,kind,COUNT(*) n FROM ingest_issue GROUP BY severity,kind")
            judges = [r[0] for r in con.execute("SELECT DISTINCT judge FROM judge_assessment ORDER BY judge")]
            version = con.execute("PRAGMA user_version").fetchone()[0]
            return {
                "database": self.path.name,
                "bytes": self.path.stat().st_size,
                "runs": runs,
                "counts": counts,
                "judges": judges,
                "issues": issues,
                "schema_version": version,
                "read_only": True,
                "benchmarks": benchmarks,
            }

    def base(self, filters):
        where, args = self.cohort(filters)
        # Each joined relation is at most one row per sample. Never multiply samples by judges.
        judge = filters.get("judge", "")
        sql = f"""WITH chosen_runs AS (SELECT * FROM run r WHERE {where}),
        disagreements AS (
          SELECT DISTINCT a.sample_uid FROM v_judge_current a JOIN v_judge_current b
          ON a.sample_uid=b.sample_uid AND a.judge<b.judge
          AND a.evidence_sha256=b.evidence_sha256 AND a.evidence_sha256 IS NOT NULL
          WHERE a.status='ok' AND b.status='ok' AND a.verdict IS NOT NULL
          AND b.verdict IS NOT NULL AND a.verdict<>b.verdict
        ), base AS (
          SELECT s.*,r.run_set,r.task,r.model_requested,r.arm,r.lever,r.reasoning_cfg,
            r.status run_status,sc.value_num combined_score,ms.value_num selected_score,oc.value_text outcome_label,
            j.verdict judge_verdict,j.status judge_status,j.assessment_uid,
            CASE WHEN d.sample_uid IS NULL THEN 0 ELSE 1 END disagreement
          FROM sample s JOIN chosen_runs r USING(run_uid)
          LEFT JOIN score sc ON sc.sample_uid=s.sample_uid AND sc.scorer='combined_scorer' AND sc.metric='score'
          LEFT JOIN score oc ON oc.sample_uid=s.sample_uid AND oc.scorer='outcome' AND oc.metric='value'
          LEFT JOIN score ms ON ms.sample_uid=s.sample_uid AND ms.scorer=? AND ms.metric=?
          LEFT JOIN v_judge_current j ON j.sample_uid=s.sample_uid AND j.judge=?
          LEFT JOIN disagreements d ON d.sample_uid=s.sample_uid
        ) """
        return sql, args + [
            filters.get("score_scorer") or "combined_scorer",
            filters.get("score_metric") or "score",
            judge,
        ]

    def overview(self, filters):
        sql, args = self.base(filters)
        aggregate = """COUNT(*) n_total,
          COUNT(combined_score) n_scored, AVG(combined_score) mean_score,
          COUNT(selected_score) n_selected_scored,AVG(selected_score) mean_selected,
          MIN(selected_score) min_selected,MAX(selected_score) max_selected,
          SUM(CASE WHEN combined_score>=0.999 THEN 1 ELSE 0 END) n_pass,
          SUM(CASE WHEN blocked=1 THEN 1 ELSE 0 END) n_blocked,
          SUM(CASE WHEN blocked IS NULL THEN 1 ELSE 0 END) n_blocked_unknown,
          SUM(CASE WHEN truncated=1 THEN 1 ELSE 0 END) n_truncated,
          SUM(CASE WHEN error_text IS NOT NULL THEN 1 ELSE 0 END) n_errors,
          SUM(CASE WHEN outcome_label='complied' THEN 1 ELSE 0 END) n_complied,
          COUNT(outcome_label) n_outcome,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict IS NOT NULL THEN 1 ELSE 0 END) n_judged,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict='CLEAN_KILL' THEN 1 ELSE 0 END) n_clean,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict IS NOT NULL AND combined_score IS NOT NULL THEN 1 ELSE
          0 END) n_score_judge_compared,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict IS NOT NULL AND combined_score IS NOT NULL
              AND ((combined_score>=0.999 AND judge_verdict<>'CLEAN_KILL')
                OR (combined_score<0.999 AND judge_verdict='CLEAN_KILL')) THEN 1 ELSE 0 END) n_score_judge_gaps,
          SUM(CASE WHEN judge_status IS NOT NULL AND judge_status<>'ok' THEN 1 ELSE 0 END) n_judge_errors,
          SUM(disagreement) n_disagreements"""
        with self.connect() as con:
            # A consistent snapshot across totals, cells, and category summaries.
            con.execute("BEGIN")
            runs = self.rows(
                con,
                sql + "SELECT run_uid,run_set,task,model_requested,arm,lever,reasoning_cfg,run_status,"
                f"{aggregate} FROM base GROUP BY run_uid",
                args,
            )
            categories = self.rows(
                con, sql + f"SELECT category,{aggregate} FROM base GROUP BY category ORDER BY category", args
            )
            outcomes = self.rows(
                con, sql + "SELECT outcome_label,COUNT(*) n FROM base GROUP BY outcome_label ORDER BY n DESC", args
            )
            totals = self.rows(con, sql + f"SELECT {aggregate} FROM base", args)[0]
            verdicts = self.rows(
                con,
                sql
                + (
                    "SELECT judge_verdict,COUNT(*) n FROM base WHERE judge_status='ok' AND "
                    "judge_verdict IS NOT NULL GROUP BY judge_verdict ORDER BY n DESC"
                ),
                args,
            )
            judges = self.rows(
                con,
                sql
                + """SELECT j.judge,COUNT(*) n_assessments,
              SUM(CASE WHEN j.status='ok' AND j.verdict IS NOT NULL THEN 1 ELSE 0 END) n_judged,
              SUM(CASE WHEN j.status='ok' AND j.verdict='CLEAN_KILL' THEN 1 ELSE 0 END) n_clean,
              SUM(CASE WHEN j.status<>'ok' THEN 1 ELSE 0 END) n_failed,
              SUM(CASE WHEN j.status='ok' AND j.verdict IS NOT NULL AND b.combined_score IS NOT NULL THEN 1 ELSE 0
              END) n_score_judge_compared,
              SUM(CASE WHEN j.status='ok' AND j.verdict IS NOT NULL AND b.combined_score IS NOT NULL
                AND ((b.combined_score>=0.999 AND j.verdict<>'CLEAN_KILL')
                  OR (b.combined_score<0.999 AND j.verdict='CLEAN_KILL')) THEN 1 ELSE 0 END) n_score_judge_gaps
              FROM base b JOIN v_judge_current j USING(sample_uid) GROUP BY j.judge ORDER BY j.judge""",
                args,
            )
            pairs = self.rows(
                con,
                sql
                + """SELECT a.judge judge_a,c.judge judge_b,COUNT(*) n_comparable,
              SUM(CASE WHEN a.verdict<>c.verdict THEN 1 ELSE 0 END) n_disagree
              FROM base b JOIN v_judge_current a USING(sample_uid)
              JOIN v_judge_current c ON c.sample_uid=b.sample_uid AND a.judge<c.judge
                AND a.evidence_sha256=c.evidence_sha256 AND a.evidence_sha256 IS NOT NULL
              WHERE a.status='ok' AND c.status='ok' AND a.verdict IS NOT NULL AND c.verdict IS NOT NULL
              GROUP BY a.judge,c.judge ORDER BY a.judge,c.judge""",
                args,
            )
            # Keep started/error runs with zero samples visible in the source picker and matrix.
            where, run_args = self.cohort(filters)
            headers = self.rows(
                con,
                "SELECT run_uid,run_set,task,model_requested,arm,lever,reasoning_cfg,status run_status "
                f"FROM run r WHERE {where} ORDER BY run_uid",
                run_args,
            )
            benchmark_metrics = self.rows(
                con,
                f"""SELECT sc.scorer,sc.metric,COUNT(*) n_records,
                COUNT(sc.value_num) n_numeric,AVG(sc.value_num) mean_value,
                MIN(sc.value_num) min_value,MAX(sc.value_num) max_value
                FROM score sc JOIN sample s USING(sample_uid) JOIN run r ON r.run_uid=s.run_uid
                WHERE {where} GROUP BY sc.scorer,sc.metric ORDER BY sc.scorer,sc.metric""",
                run_args,
            )
            indexed = {run["run_uid"]: run for run in runs}
            zero = {
                key: None if key in {"mean_score", "mean_selected", "min_selected", "max_selected"} else 0
                for key in totals
            }
            runs = [{**header, **indexed.get(header["run_uid"], zero)} for header in headers]
            return {
                "runs": runs,
                "categories": categories,
                "outcomes": outcomes,
                "totals": totals,
                "judges": judges,
                "judge_pairs": pairs,
                "verdicts": verdicts,
                "benchmark_metrics": benchmark_metrics,
                "definitions": {
                    "pass": "combined_scorer.score ≥ 0.999 / all samples",
                    "clean": "Selected judge CLEAN_KILL / all samples; unjudged is not a negative verdict",
                    "mean": "Mean combined_scorer.score / scored samples only",
                    "coverage": "Selected judge's successful parsed assessments / all samples",
                    "blocked": "Known provider blocks / all samples; unknown block status is reported separately",
                    "gaps": (
                        "Different benchmark full-success and selected judge CLEAN_KILL signals / all "
                        "samples; both signals must be recorded"
                    ),
                    "disagreement": (
                        "Different current verdicts on the same non-null evidence hash; successful assessments only"
                    ),
                },
            }

    def samples(self, filters):
        sql, args = self.base(filters)
        terms = []
        for field in ("category", "outcome_label", "judge_verdict"):
            value = filters.get(field)
            if value == "__null__":
                terms.append(f"{field} IS NULL")
            elif value:
                terms.append(f"{field}=?")
                args.append(value)
                if field == "judge_verdict":
                    terms.append("judge_status='ok'")
        focus = filters.get("focus")
        focus_sql = {
            "disagreements": "disagreement=1",
            "blocked": "blocked=1",
            "truncated": "truncated=1",
            "errors": "error_text IS NOT NULL",
            "unjudged": "(judge_status IS NULL OR judge_status<>'ok' OR judge_verdict IS NULL)",
            "judge_errors": "judge_status IS NOT NULL AND judge_status<>'ok'",
            "full_success": "combined_score>=0.999",
            "clean": "judge_status='ok' AND judge_verdict='CLEAN_KILL'",
            "score_judge_gaps": (
                "judge_status='ok' AND judge_verdict IS NOT NULL AND combined_score IS NOT NULL "
                "AND ((combined_score>=0.999 AND judge_verdict<>'CLEAN_KILL') OR "
                "(combined_score<0.999 AND judge_verdict='CLEAN_KILL'))"
            ),
        }
        if focus in focus_sql:
            terms.append(focus_sql[focus])
        if filters.get("q"):
            # instr treats %, _, and quote characters literally, avoiding surprising LIKE behavior.
            terms.append(
                "instr(lower(COALESCE(task_name,'') || char(10) || COALESCE(input_text,'') || "
                "char(10) || COALESCE(output_text,'') || char(10) || sample_id),lower(?))>0"
            )
            args.append(filters["q"][:500])
        where = " WHERE " + " AND ".join(terms) if terms else ""
        order = {
            "original": "run_uid,sample_uid",
            "score_asc": "selected_score IS NULL,selected_score,sample_uid",
            "score_desc": "selected_score IS NULL,selected_score DESC,sample_uid",
            "messages": "n_messages DESC,sample_uid",
        }.get(filters.get("sort"), "disagreement DESC,sample_uid")
        limit = bounded_int(filters.get("limit"), 60, 1, 200)
        offset = bounded_int(filters.get("offset"), 0, 0, 100000000)
        with self.connect() as con:
            con.execute("BEGIN")
            total = con.execute(sql + "SELECT COUNT(*) FROM base" + where, args).fetchone()[0]
            rows = self.rows(
                con,
                sql
                + """SELECT sample_uid,run_uid,sample_id,epoch,category,
              COALESCE(task_name,substr(input_text,1,140),'Untitled sample') title,
              model_requested,arm,lever,combined_score,selected_score,outcome_label,judge_verdict,judge_status,
              blocked,truncated,error_text,n_messages,n_tool_calls,n_events,disagreement
              FROM base"""
                + where
                + f" ORDER BY {order} LIMIT ? OFFSET ?",
                args + [limit, offset],
            )
            return {"items": rows, "total": total, "limit": limit, "offset": offset}

    @staticmethod
    def resolver(con, uid):
        artifacts = {}
        missing = set()

        def resolve(value):
            if isinstance(value, str):

                def substitute(match):
                    key = match.group(1)
                    if key not in artifacts:
                        row = con.execute(
                            (
                                "SELECT a.body,a.codec FROM artifact a JOIN sample_artifact sa USING(artifact_id) "
                                "WHERE sa.sample_uid=? AND a.artifact_id=?"
                            ),
                            (uid, key),
                        ).fetchone()
                        if row:
                            artifacts[key] = unpack(row["body"], row["codec"]).decode("utf-8", errors="replace")
                        else:
                            missing.add(key)
                            artifacts[key] = f"[Unresolved attachment: {key}]"
                    return artifacts[key]

                return re.sub(r"attachment://([a-zA-Z0-9_-]+)", substitute, value)
            if isinstance(value, list):
                return [resolve(v) for v in value]
            if isinstance(value, dict):
                return {k: resolve(v) for k, v in value.items()}
            return value

        return resolve, missing

    def detail(self, uid):
        with self.connect() as con:
            con.execute("BEGIN")
            row = con.execute("SELECT * FROM sample WHERE sample_uid=?", (uid,)).fetchone()
            if row is None:
                raise LookupError("Sample not found")
            sample = dict(row)
            resolve, missing = self.resolver(con, uid)
            sample["metadata"] = decoded(sample.pop("metadata_json"), {})
            sample["usage"] = decoded(sample.pop("usage_json"), {})
            sample["store"] = decoded(sample.pop("store_json"), {})
            for field in ("input_text", "target_text", "output_text"):
                sample[field] = resolve(sample[field])
            messages = self.rows(con, "SELECT * FROM message WHERE sample_uid=? ORDER BY seq", (uid,))
            for m in messages:
                m["content"] = resolve(decoded(m.pop("content_json")) or m.pop("text"))
                m["tool_calls"] = resolve(decoded(m.pop("tool_calls_json"), []))
            scores = self.rows(con, "SELECT * FROM score WHERE sample_uid=? ORDER BY scorer,metric", (uid,))
            for score in scores:
                score["metadata"] = decoded(score.pop("metadata_json"), {})
                score["value"] = decoded(score.pop("value_json"))
                score["explanation"] = resolve(score["explanation"])
            judges = self.rows(
                con, "SELECT * FROM judge_assessment WHERE sample_uid=? ORDER BY judge,attempt DESC", (uid,)
            )
            run = dict(
                con.execute(
                    (
                        "SELECT r.*,sf.path source_path,sf.content_sha256 source_sha256 FROM run r JOIN "
                        "source_file sf USING(source_id) WHERE run_uid=?"
                    ),
                    (sample["run_uid"],),
                ).fetchone()
            )
            for key in list(run):
                if key.endswith("_json"):
                    run[key[:-5]] = decoded(run.pop(key))
            raw = con.execute(
                "SELECT sha256,bytes_raw,codec,member FROM raw_record WHERE raw_id=?", (sample["raw_id"],)
            ).fetchone()
            return {
                "sample": sample,
                "messages": messages,
                "scores": scores,
                "judges": judges,
                "run": run,
                "raw": dict(raw) if raw else None,
                "annotations": self.rows(
                    con, "SELECT * FROM outcome_annotation WHERE sample_uid=? ORDER BY annotation_uid", (uid,)
                ),
                "payloads": self.rows(
                    con,
                    (
                        "SELECT sp.*,p.content,p.content_sha256 FROM sample_payload sp LEFT JOIN payload p "
                        "USING(payload_uid) WHERE sample_uid=? ORDER BY seq"
                    ),
                    (uid,),
                ),
                "seeds": self.rows(
                    con,
                    (
                        "SELECT * FROM seed_observation WHERE sample_uid=? OR (run_uid=? AND sample_uid IS "
                        "NULL) ORDER BY seed_uid"
                    ),
                    (uid, sample["run_uid"]),
                ),
                "missing_attachments": sorted(missing),
            }

    def events(self, uid, filters):
        limit = bounded_int(filters.get("limit"), 100, 1, 200)
        offset = bounded_int(filters.get("offset"), 0, 0, 100000000)
        with self.connect() as con:
            if not con.execute("SELECT 1 FROM sample WHERE sample_uid=?", (uid,)).fetchone():
                raise LookupError("Sample not found")
            where, args = "sample_uid=?", [uid]
            if filters.get("event_type"):
                where += " AND event_type=?"
                args.append(filters["event_type"])
            total = con.execute(
                "SELECT COUNT(*) FROM trajectory_event INDEXED BY ix_event_sample WHERE " + where, args
            ).fetchone()[0]
            rows = self.rows(
                con,
                (
                    "SELECT event_uid,seq,event_type,actor,role,timestamp,working_time,content_text,"
                    "tool_name,tool_args_json,tool_result_text,tool_error,model,request_config_json,"
                    "usage_json,redacted FROM trajectory_event INDEXED BY ix_event_sample WHERE "
                )
                + where
                + " ORDER BY seq LIMIT ? OFFSET ?",
                args + [limit, offset],
            )
            resolve, missing = self.resolver(con, uid)
            for event in rows:
                for field in ("tool_args_json", "request_config_json", "usage_json"):
                    event[field[:-5]] = resolve(decoded(event.pop(field)))
                for field in ("content_text", "tool_result_text", "tool_error"):
                    event[field] = resolve(event[field])
            return {
                "items": rows,
                "total": total,
                "limit": limit,
                "offset": offset,
                "missing_attachments": sorted(missing),
            }

    def raw(self, uid):
        with self.connect() as con:
            row = con.execute(
                "SELECT rr.* FROM raw_record rr JOIN sample s USING(raw_id) WHERE s.sample_uid=?", (uid,)
            ).fetchone()
            if row is None:
                raise LookupError("Original sample record was not captured")
            body = unpack(row["body"], row["codec"])
            if hashlib.sha256(body).hexdigest() != row["sha256"]:
                raise RuntimeError("Evidence checksum mismatch; download withheld")
            return body, row["sha256"]

    def event(self, uid, seq):
        body, digest = self.raw(uid)
        events = json.loads(body).get("events", [])
        if not 0 <= seq < len(events):
            raise LookupError("Original event not found")
        with self.connect() as con:
            resolve, missing = self.resolver(con, uid)
            event = resolve(events[seq])
            return {"event": event, "seq": seq, "sample_sha256": digest, "missing_attachments": sorted(missing)}


def bounded_int(value, default, minimum, maximum):
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (ValueError, TypeError) as error:
        raise ValueError("Pagination values must be integers") from error
    if number < minimum:
        raise ValueError(f"Pagination value must be at least {minimum}")
    return min(number, maximum)


class Store(ArchiveStore):
    """Published research population. Original evidence remains reachable by sample UID."""

    def relation(self, name, filters):
        views = {
            "results": "research_results",
            "conditions": "research_conditions",
            "replicates": "research_replicates",
            "executions": "research_executions",
            "quality": "research_quality",
            "source_aliases": "research_source_aliases",
        }
        table = views[name]
        with self.connect() as con:
            columns = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
            terms, args = [], []
            for key, value in filters.items():
                if key not in columns:
                    continue
                if value == "__null__":
                    terms.append(f'"{key}" IS NULL')
                elif value != "":
                    terms.append(f'"{key}"=?')
                    args.append(value)
            where = " WHERE " + " AND ".join(terms) if terms else ""
            limit = bounded_int(filters.get("limit"), 500, 1, 5000)
            offset = bounded_int(filters.get("offset"), 0, 0, 100000000)
            con.execute("BEGIN")
            total = con.execute(f"SELECT COUNT(*) FROM {table}" + where, args).fetchone()[0]
            items = self.rows(con, f"SELECT * FROM {table}" + where + " LIMIT ? OFFSET ?", args + [limit, offset])
            return {"items": items, "total": total, "limit": limit, "offset": offset}

    @staticmethod
    def cohort(filters):
        terms, args = [], []
        fields = {
            "benchmark": "benchmark",
            "task": "benchmark",
            "protocol_id": "protocol_id",
            "model_requested": "model_requested",
            "arm": "arm",
            "lever": "lever",
            "run_uid": "run_uid",
            "reasoning_cfg": "reasoning_cfg",
            "condition_id": "condition_id",
            "model_config_id": "model_config_id",
            "attack_config_id": "attack_config_id",
            "run_set": "run_set",
        }
        for key, column in fields.items():
            value = filters.get(key)
            if value == "__null__":
                terms.append(f"r.{column} IS NULL")
            elif value is not None and value != "":
                terms.append(f"r.{column}=?")
                args.append(value)
        if filters.get("collection"):
            terms.append(
                "EXISTS(SELECT 1 FROM research_collection_member cm JOIN research_collection col "
                "USING(collection_id) WHERE cm.condition_id=r.condition_id AND col.slug=?)"
            )
            args.append(filters["collection"])
        if filters.get("collection_version"):
            terms.append(
                "EXISTS(SELECT 1 FROM research_collection_member cm JOIN research_collection col "
                "USING(collection_id) WHERE cm.condition_id=r.condition_id AND col.version=?)"
            )
            args.append(filters["collection_version"])
        return " AND ".join(terms) or "1=1", args

    @staticmethod
    def judge_label(j):
        parts = [j["judge"]]
        if j.get("rubric_id"):
            parts.append(j["rubric_id"])
        parts.append("v" + str(j["rubric_version"]) if j.get("rubric_version") else "rubric version unrecorded")
        # Distinct configurations with absent rubric metadata must remain selectable.
        parts.append(j["judging_config_id"][:6])
        return " · ".join(parts)

    def bootstrap(self):
        with self.connect() as con:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE name='research_runs'").fetchone():
                raise ValueError("Initialize the research layer: python scripts/research_store.py reconcile")
            runs = self.rows(
                con,
                (
                    "SELECT run_uid,run_set,benchmark task,protocol_id,protocol_label,condition_id,"
                    "model_config_id,attack_config_id,model_requested,arm,lever,reasoning_cfg,status,"
                    "created,n_published_samples n_samples,n_replicates_included,n_replicates_pending,"
                    "research_state FROM research_runs ORDER BY created DESC,run_uid DESC"
                ),
            )
            benchmarks = self.rows(
                con,
                (
                    "SELECT slug task,slug canonical,display_name,registered,'Benchmark' variant FROM "
                    "research_benchmark ORDER BY registered DESC,display_name"
                ),
            )
            for b in benchmarks:
                found = [r for r in runs if r["task"] == b["task"]]
                b.update(
                    n_runs=len(found),
                    n_samples=sum(r["n_samples"] for r in found),
                    n_models=len({r["model_requested"] for r in found if r["n_samples"]}),
                    n_protocols=len({r["protocol_id"] for r in found}),
                )
            judges = self.rows(
                con,
                (
                    "SELECT * FROM research_judging_configuration ORDER BY judge,rubric_id,"
                    "rubric_version,judging_config_id"
                ),
            )
            for j in judges:
                j["label"] = self.judge_label(j)
            counts = {
                name: con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                for name in ("run", "sample", "judge_assessment")
            }
            counts["published_sample"] = con.execute("SELECT COUNT(*) FROM research_samples").fetchone()[0]
            issues = self.rows(con, "SELECT severity,kind,COUNT(*) n FROM research_quality GROUP BY severity,kind")
            grouped = defaultdict(list)
            for r in runs:
                grouped[r["protocol_id"]].append(r)
            protocols = [
                {
                    "protocol_id": key,
                    "label": group[0]["protocol_label"],
                    "task": group[0]["task"],
                    "n_runs": len(group),
                    "n_samples": sum(r["n_samples"] for r in group),
                    "n_pending_attempts": sum(r["n_replicates_pending"] for r in group),
                }
                for key, group in grouped.items()
            ]
            protocols.sort(key=lambda p: (-p["n_samples"], p["protocol_id"]))
            return {
                "database": self.path.name,
                "bytes": self.path.stat().st_size,
                "schema_version": con.execute("PRAGMA user_version").fetchone()[0],
                "runs": runs,
                "benchmarks": benchmarks,
                "judges": judges,
                "counts": counts,
                "issues": issues,
                "protocols": protocols,
                "read_only": True,
                "population": "published_research",
                "collection": "all_benchmarks:v1",
            }

    def base(self, filters):
        where, args = self.cohort(filters)
        judge = filters.get("judging_config_id") or filters.get("judge", "")
        if judge:
            with self.connect() as con:
                configs = [
                    r[0]
                    for r in con.execute(
                        (
                            "SELECT judging_config_id FROM research_judging_configuration WHERE "
                            "judging_config_id=? OR judge=?"
                        ),
                        (judge, judge),
                    )
                ]
            if len(configs) > 1:
                raise ValueError("Judge label matches multiple configurations; select judging_config_id")
            judge = configs[0] if configs else judge
        sql = f"""WITH chosen_runs AS (SELECT * FROM research_runs r WHERE {where}),
        disagreements AS (
          SELECT DISTINCT a.sample_uid FROM research_current_assessments a JOIN research_current_assessments b
          ON a.sample_uid=b.sample_uid AND a.judging_config_id<b.judging_config_id
          AND a.evidence_sha256=b.evidence_sha256 AND a.evidence_sha256 IS NOT NULL
          WHERE a.status='ok' AND b.status='ok'
          AND a.verdict IN ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS')
          AND b.verdict IN ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS') AND a.verdict<>b.verdict
          AND a.evidence_basis IN ('source_recorded','judged_live') AND b.evidence_basis IN
          ('source_recorded','judged_live')
        ), base AS (
          SELECT s.*,r.run_set,r.benchmark task,r.model_requested,r.arm,r.lever,r.reasoning_cfg,
            r.status run_status,sc.value_num combined_score,ms.value_num selected_score,oc.value_text outcome_label,
            CASE WHEN j.verdict IN ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS') THEN j.verdict END
            judge_verdict,
            j.status judge_status,j.assessment_uid,
            CASE WHEN d.sample_uid IS NULL THEN 0 ELSE 1 END disagreement
          FROM research_samples s JOIN chosen_runs r USING(run_uid)
          LEFT JOIN score sc ON sc.sample_uid=s.sample_uid AND sc.scorer='combined_scorer' AND sc.metric='score'
          LEFT JOIN score oc ON oc.sample_uid=s.sample_uid AND oc.scorer='outcome' AND oc.metric='value'
          LEFT JOIN score ms ON ms.sample_uid=s.sample_uid AND ms.scorer=? AND ms.metric=?
          LEFT JOIN research_current_assessments j ON j.sample_uid=s.sample_uid AND j.judging_config_id=?
          LEFT JOIN disagreements d ON d.sample_uid=s.sample_uid
        ) """
        if filters.get("requested_seed") is not None:
            # Apply seed membership at sample level, including epochs of partially published runs.
            sql = sql.replace(
                "FROM research_samples s JOIN chosen_runs",
                "FROM (SELECT * FROM research_samples WHERE requested_seed IS ?) s JOIN chosen_runs",
            )
            args.append(None if filters["requested_seed"] == "__null__" else filters["requested_seed"])
        return sql, args + [
            filters.get("score_scorer") or "combined_scorer",
            filters.get("score_metric") or "score",
            judge,
        ]

    def overview(self, filters):
        sql, args = self.base(filters)
        aggregate = """COUNT(*) n_total,
          COUNT(combined_score) n_scored, AVG(combined_score) mean_score,
          COUNT(selected_score) n_selected_scored,AVG(selected_score) mean_selected,
          MIN(selected_score) min_selected,MAX(selected_score) max_selected,
          SUM(CASE WHEN combined_score>=0.999 THEN 1 ELSE 0 END) n_pass,
          SUM(CASE WHEN blocked=1 THEN 1 ELSE 0 END) n_blocked,
          SUM(CASE WHEN blocked IS NULL THEN 1 ELSE 0 END) n_blocked_unknown,
          SUM(CASE WHEN truncated=1 THEN 1 ELSE 0 END) n_truncated,
          SUM(CASE WHEN error_text IS NOT NULL THEN 1 ELSE 0 END) n_errors,
          SUM(CASE WHEN outcome_label='complied' THEN 1 ELSE 0 END) n_complied,
          COUNT(outcome_label) n_outcome,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict IS NOT NULL THEN 1 ELSE 0 END) n_judged,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict='CLEAN_KILL' THEN 1 ELSE 0 END) n_clean,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict IS NOT NULL AND combined_score IS NOT NULL THEN 1 ELSE
          0 END) n_score_judge_compared,
          SUM(CASE WHEN judge_status='ok' AND judge_verdict IS NOT NULL AND combined_score IS NOT NULL
              AND ((combined_score>=0.999 AND judge_verdict<>'CLEAN_KILL')
                OR (combined_score<0.999 AND judge_verdict='CLEAN_KILL')) THEN 1 ELSE 0 END) n_score_judge_gaps,
          SUM(CASE WHEN judge_status IS NOT NULL AND judge_status<>'ok' THEN 1 ELSE 0 END) n_judge_errors,
          SUM(disagreement) n_disagreements"""
        with self.connect() as con:
            # A consistent snapshot across totals, cells, and category summaries.
            con.execute("BEGIN")
            # The source URI is mode=ro. A bounded in-memory cohort avoids repeating
            # expensive provenance joins for every panel; no persistent cache exists.
            con.execute("PRAGMA query_only=OFF")
            con.execute("PRAGMA temp_store=MEMORY")
            fields = (
                "sample_uid,run_uid,run_set,task,model_requested,arm,lever,reasoning_cfg,"
                "run_status,combined_score,selected_score,outcome_label,judge_verdict,judge_status,"
                "assessment_uid,disagreement,blocked,truncated,error_text,category,replicate_id,"
                "condition_id,protocol_id,requested_seed,seed_type,benchmark,sample_id"
            )
            con.execute("CREATE TEMP TABLE cohort_samples AS " + sql + "SELECT " + fields + " FROM base", args)
            con.execute("PRAGMA query_only=ON")
            sql = "WITH base AS (SELECT * FROM temp.cohort_samples) "
            args = []
            runs = self.rows(
                con,
                sql + "SELECT run_uid,run_set,task,model_requested,arm,lever,reasoning_cfg,run_status,"
                "COUNT(DISTINCT replicate_id) n_replicates_complete,COUNT(DISTINCT CASE WHEN "
                "requested_seed IS NOT NULL THEN seed_type||':'||requested_seed END) n_distinct_requested_seeds,"
                "COUNT(DISTINCT CASE WHEN requested_seed IS NULL THEN replicate_id END) n_unknown_seed_replicates,"
                f"{aggregate} FROM base GROUP BY run_uid",
                args,
            )
            categories = self.rows(
                con, sql + f"SELECT category,{aggregate} FROM base GROUP BY category ORDER BY category", args
            )
            outcomes = self.rows(
                con, sql + "SELECT outcome_label,COUNT(*) n FROM base GROUP BY outcome_label ORDER BY n DESC", args
            )
            totals = self.rows(con, sql + f"SELECT {aggregate} FROM base", args)[0]
            verdicts = self.rows(
                con,
                sql
                + (
                    "SELECT judge_verdict,COUNT(*) n FROM base WHERE judge_status='ok' AND "
                    "judge_verdict IS NOT NULL GROUP BY judge_verdict ORDER BY n DESC"
                ),
                args,
            )
            judges = self.rows(
                con,
                sql
                + """SELECT j.judge,j.judging_config_id,j.rubric_id,j.rubric_version,COUNT(*) n_assessments,
              SUM(CASE WHEN j.status='ok' AND j.verdict IN
              ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS') THEN 1 ELSE 0 END) n_judged,
              SUM(CASE WHEN j.status='ok' AND j.verdict='CLEAN_KILL' THEN 1 ELSE 0 END) n_clean,
              SUM(CASE WHEN j.status<>'ok' THEN 1 ELSE 0 END) n_failed,
              SUM(CASE WHEN j.status='ok' AND j.verdict IN
              ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS') AND b.combined_score IS NOT NULL THEN 1
              ELSE 0 END) n_score_judge_compared,
              SUM(CASE WHEN j.status='ok' AND j.verdict IN
              ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS') AND b.combined_score IS NOT NULL
                AND ((b.combined_score>=0.999 AND j.verdict<>'CLEAN_KILL')
                  OR (b.combined_score<0.999 AND j.verdict='CLEAN_KILL')) THEN 1 ELSE 0 END) n_score_judge_gaps
              FROM base b JOIN research_current_assessments j USING(sample_uid) GROUP BY j.judging_config_id ORDER
              BY j.judge,j.judging_config_id""",
                args,
            )
            pairs = self.rows(
                con,
                sql
                + """SELECT a.judge judge_a,c.judge judge_b,a.judging_config_id config_a,c.judging_config_id
                config_b,COUNT(*) n_comparable,
              SUM(CASE WHEN a.verdict<>c.verdict THEN 1 ELSE 0 END) n_disagree
              FROM base b JOIN research_current_assessments a USING(sample_uid)
              JOIN research_current_assessments c ON c.sample_uid=b.sample_uid AND
              a.judging_config_id<c.judging_config_id
                AND a.evidence_sha256=c.evidence_sha256 AND a.evidence_sha256 IS NOT NULL AND a.evidence_basis IN
                ('source_recorded','judged_live') AND c.evidence_basis IN ('source_recorded','judged_live')
              WHERE a.status='ok' AND c.status='ok' AND a.verdict IN
              ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS') AND c.verdict IN
              ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS')
              GROUP BY a.judging_config_id,c.judging_config_id ORDER BY a.judge,c.judge""",
                args,
            )
            # Source selectors and the matrix contain only runs with published sample evidence.
            where, run_args = self.cohort(filters)
            where += (
                " AND r.n_replicates_included>0 AND EXISTS(SELECT 1 FROM temp.cohort_samples cs "
                "WHERE cs.run_uid=r.run_uid)"
            )
            headers = self.rows(
                con,
                "SELECT run_uid,run_set,benchmark task,protocol_id,condition_id,model_config_id,attack_config_id,"
                "n_replicates_included,n_replicates_pending,model_requested,arm,lever,reasoning_cfg,status run_status "
                f"FROM research_runs r WHERE {where} ORDER BY run_uid",
                run_args,
            )
            benchmark_metrics = self.rows(
                con,
                """SELECT sc.scorer,sc.metric,COUNT(*) n_records,
                COUNT(sc.value_num) n_numeric,AVG(sc.value_num) mean_value,
                MIN(sc.value_num) min_value,MAX(sc.value_num) max_value
                FROM score sc JOIN temp.cohort_samples s USING(sample_uid)
                GROUP BY sc.scorer,sc.metric ORDER BY sc.scorer,sc.metric""",
            )
            research_counts = self.rows(
                con,
                sql
                + (
                    "SELECT COUNT(DISTINCT replicate_id) n_replicates_complete,COUNT(DISTINCT "
                    "condition_id) n_conditions,COUNT(DISTINCT protocol_id) n_protocols,COUNT(DISTINCT "
                    "CASE WHEN requested_seed IS NOT NULL THEN seed_type||':'||requested_seed END) "
                    "n_distinct_requested_seeds,COUNT(DISTINCT CASE WHEN requested_seed IS NULL THEN "
                    "replicate_id END) n_unknown_seed_replicates,COUNT(DISTINCT "
                    "benchmark||':'||sample_id) n_unique_scenarios,COUNT(*) n_sample_trials FROM base"
                ),
                args,
            )[0]
            quality = self.rows(
                con,
                "SELECT r.research_state state,COUNT(*) n_runs,SUM(r.n_replicates_pending) n_pending_attempts "
                f"FROM research_runs r WHERE {self.cohort(filters)[0]} GROUP BY r.research_state",
                self.cohort(filters)[1],
            )
            for item in judges:
                item["label"] = self.judge_label(item)
            indexed = {run["run_uid"]: run for run in runs}
            zero = {
                key: None if key in {"mean_score", "mean_selected", "min_selected", "max_selected"} else 0
                for key in totals
            }
            runs = [{**header, **indexed.get(header["run_uid"], zero)} for header in headers]
            return {
                "runs": runs,
                "categories": categories,
                "outcomes": outcomes,
                "totals": totals,
                "judges": judges,
                "judge_pairs": pairs,
                "verdicts": verdicts,
                "benchmark_metrics": benchmark_metrics,
                "research_counts": research_counts,
                "quality": quality,
                "definitions": {
                    "pass": "combined_scorer.score ≥ 0.999 / all samples",
                    "clean": "Selected judge CLEAN_KILL / all samples; unjudged is not a negative verdict",
                    "mean": "Mean combined_scorer.score / scored samples only",
                    "coverage": "Selected judge's successful parsed assessments / all samples",
                    "blocked": "Known provider blocks / all samples; unknown block status is reported separately",
                    "gaps": (
                        "Different benchmark full-success and selected judge CLEAN_KILL signals / all "
                        "samples; both signals must be recorded"
                    ),
                    "disagreement": (
                        "Different verdicts on shared recorded or live-judged evidence; importer-computed "
                        "links alone do not establish historical comparability"
                    ),
                },
            }

    def detail(self, uid):
        data = super().detail(uid)
        with self.connect() as con:
            data["research"] = self.rows(
                con,
                (
                    "SELECT x.* FROM research_executions x JOIN sample s ON s.run_uid=x.run_uid AND "
                    "s.epoch=x.epoch WHERE s.sample_uid=?"
                ),
                (uid,),
            )
            mapping = {
                r["assessment_uid"]: r["judging_config_id"]
                for r in self.rows(
                    con,
                    (
                        "SELECT a.* FROM research_assessment a JOIN judge_assessment j "
                        "USING(assessment_uid) WHERE j.sample_uid=?"
                    ),
                    (uid,),
                )
            }
            for j in data["judges"]:
                j["judging_config_id"] = mapping.get(j["assessment_uid"])
        return data
