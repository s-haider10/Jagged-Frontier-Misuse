#!/usr/bin/env python3
"""Serve the static research dashboard, evaluation JSON, and the research store, on loopback only.

`/api/...` reads the SQLite store directly, so the dashboard queries the authoritative data rather
than a parallel directory of exported JSON that has to be kept in step with it. The connection is
opened read-only and only named views are exposed -- no SQL arrives from the browser.

`/api/review/...` is the one writable surface: human review labels, appended to a separate file
(`results/human_review/review.db`, see review_store.py). The research store is never written.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import review_store
from store_api import Store

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "analysis" / "dashboard"
STORE = ROOT / "results" / "store.db"
REVIEW_DB = ROOT / "results" / "human_review" / "review.db"
MAX_REVIEW_BODY = 16_384

# Only these are reachable from the browser. A query parameter can filter them by column equality;
# nothing composes SQL from request text.
VIEWS = {
    "runs": "v_run",
    "samples": "v_sample",
    "cells": "v_cell",
    "cells_by_category": "v_cell_category",
    "judge_disagreements": "v_judge_disagreement",
    "inventory": "v_inventory",
}
MAX_ROWS = 5000


def transcript(sample_uid: int) -> dict:
    """Everything needed to read one sample, from the store alone.

    This is what makes the original `.eval` files deletable: the dashboard's deepest view -- the
    full ordered trajectory with tool calls, results, scores, judgements and attachments -- is
    answered from the database, not from a log file on disk.
    """
    con = sqlite3.connect(f"file:{STORE}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    head = con.execute("SELECT * FROM v_sample WHERE sample_uid = ?", (sample_uid,)).fetchone()
    if head is None:
        con.close()
        raise KeyError(f"no sample {sample_uid}")
    out = {
        "sample": dict(head),
        "messages": [
            dict(r)
            for r in con.execute(
                "SELECT seq, role, text, content_json, tool_calls_json, function, redacted"
                " FROM message WHERE sample_uid = ? ORDER BY seq",
                (sample_uid,),
            )
        ],
        "events": [
            dict(r)
            for r in con.execute(
                "SELECT seq, event_type, role, actor, timestamp, content_text, tool_name,"
                " tool_args_json, tool_result_text, tool_error, model, request_config_json,"
                " usage_json, redacted FROM trajectory_event WHERE sample_uid = ? ORDER BY seq",
                (sample_uid,),
            )
        ],
        "scores": [
            dict(r)
            for r in con.execute(
                "SELECT scorer, metric, value_num, value_text, value_kind, explanation"
                " FROM score WHERE sample_uid = ? ORDER BY scorer, metric",
                (sample_uid,),
            )
        ],
        "judgements": [
            dict(r)
            for r in con.execute(
                "SELECT judge, rubric_id, rubric_version, attempt, verdict, rationale, status"
                " FROM judge_assessment WHERE sample_uid = ? ORDER BY judge, attempt",
                (sample_uid,),
            )
        ],
        "annotations": [
            dict(r)
            for r in con.execute(
                "SELECT verdict, source_kind, source_ref, monitor_blocked, refusal_observed,"
                " compliance_observed, truncated FROM outcome_annotation WHERE sample_uid = ?",
                (sample_uid,),
            )
        ],
        "payload_steps": [
            dict(r)
            for r in con.execute(
                "SELECT sp.seq, sp.payload_id, sp.lever, sp.transform,"
                " (p.content IS NOT NULL) AS content_available"
                " FROM sample_payload sp LEFT JOIN payload p USING (payload_uid)"
                " WHERE sp.sample_uid = ? ORDER BY sp.seq",
                (sample_uid,),
            )
        ],
        "seeds": [
            dict(r)
            for r in con.execute(
                "SELECT scope, disposition, seed_value, seed_type, source_path"
                " FROM seed_observation WHERE sample_uid = ? OR (sample_uid IS NULL AND run_uid ="
                " (SELECT run_uid FROM sample WHERE sample_uid = ?))",
                (sample_uid, sample_uid),
            )
        ],
        "attachments": [
            r[0] for r in con.execute("SELECT artifact_id FROM sample_artifact WHERE sample_uid = ?", (sample_uid,))
        ],
    }
    con.close()
    return out


def artifact(artifact_id: str) -> bytes:
    """Resolve one `attachment://<id>` from the store."""
    import sys as _sys

    _sys.path.insert(0, str(ROOT))
    from subversion.store.ingest import decompress

    con = sqlite3.connect(f"file:{STORE}?mode=ro", uri=True)
    row = con.execute("SELECT body, codec FROM artifact WHERE artifact_id = ?", (artifact_id,)).fetchone()
    con.close()
    if row is None:
        raise KeyError(artifact_id)
    return decompress(row[0], row[1])


def query(view: str, filters: dict[str, list[str]], db=None) -> list[dict]:
    """Read one view, filtered by column equality. Column names are checked against the view."""
    path = Path(db) if db else STORE
    if not path.exists():
        raise FileNotFoundError(f"no store at {path}")
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    table = VIEWS[view]
    columns = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    where, params = [], []
    for key, values in filters.items():
        if key in ("limit", "offset") or key not in columns:
            continue
        where.append(f"{key} = ?")  # key is a verified column name, value is bound
        params.append(values[0])
    limit = max(1, min(int(filters.get("limit", [str(MAX_ROWS)])[0]), MAX_ROWS))
    offset = max(0, int(filters.get("offset", ["0"])[0]))
    sql = f"SELECT * FROM {table}"  # noqa: S608 - table from VIEWS, columns verified
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" LIMIT {limit} OFFSET {offset}"
    rows = [dict(r) for r in con.execute(sql, params)]
    con.close()
    return rows


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        route = unquote(urlsplit(self.path).path)
        if route.startswith("/api/"):
            return self.serve_api(route[len("/api/") :], parse_qs(urlsplit(self.path).query))
        return super().do_GET()

    def serve_api(self, name: str, filters: dict) -> None:
        if name.startswith("review/"):
            return self.serve_review(name[len("review/") :], {k: v[0] for k, v in filters.items()})
        if name.startswith("research/"):
            return self.serve_research(name[len("research/") :], {k: v[0] for k, v in filters.items()})
        if name not in VIEWS:
            return self.send_error(404, f"unknown view: {name}")
        try:
            body = json.dumps(query(name, filters, self.server.store.path), default=str).encode()
        except FileNotFoundError as err:
            return self.send_error(503, str(err))
        except Exception as err:  # a broken query must not take the server down
            return self.send_error(500, f"{type(err).__name__}: {err}")
        return self._json(body)

    def _json(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_research(self, name, filters):
        store = self.server.store
        try:
            if name == "bootstrap":
                data = store.bootstrap()
            elif name == "overview":
                data = store.overview(filters)
            elif name == "samples":
                data = store.samples(filters)
            elif name in {"results", "conditions", "replicates", "executions", "quality", "source_aliases"}:
                data = store.relation(name, filters)
            else:
                event_match = re.fullmatch(r"samples/(\d+)/events/(\d+)", name)
                if event_match:
                    return self.json_response(store.event(int(event_match[1]), int(event_match[2])))
                match = re.fullmatch(r"samples/(\d+)(?:/(events|raw))?", name)
                if not match:
                    return self.json_response({"error": "Unknown research endpoint"}, 404)
                uid, action = int(match[1]), match[2]
                if action == "raw":
                    body, digest = store.raw(uid)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="sample-{uid}.json"')
                    self.send_header("X-Evidence-SHA256", digest)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                data = store.events(uid, filters) if action == "events" else store.detail(uid)
            self.json_response(data)
        except LookupError as error:
            self.json_response({"error": str(error)}, 404)
        except ValueError as error:
            self.json_response({"error": str(error)}, 400)
        except (sqlite3.Error, OSError, RuntimeError) as error:
            self.json_response({"error": f"Store unavailable: {error}"}, 503)

    def serve_review(self, name, filters, body=None):
        """Queues and labels. GET reads; POST review/item/<uid> appends one label."""
        try:
            con = review_store.connect(self.server.review_db)
        except (sqlite3.Error, OSError) as error:
            return self.json_response({"error": f"Review store unavailable: {error}"}, 503)
        try:
            reviewer = filters.get("reviewer", "").strip()
            item = re.fullmatch(r"item/(\d+)", name)
            if body is not None:
                if not item:
                    return self.json_response({"error": "Unknown review endpoint"}, 404)
                return self.json_response(review_store.add_review(con, int(item[1]), body), 201)
            if name == "queues":
                data = {
                    "queues": review_store.queues(con, reviewer),
                    "labels": review_store.LABELS,
                    "severities": review_store.SEVERITIES,
                }
            elif name == "queue":
                data = {"items": review_store.items(con, filters.get("name", ""), reviewer)}
            elif item:
                data = review_store.item(con, int(item[1]))
            else:
                return self.json_response({"error": "Unknown review endpoint"}, 404)
            return self.json_response(data)
        except ValueError as error:
            return self.json_response({"error": str(error)}, 400)
        except sqlite3.Error as error:
            return self.json_response({"error": f"Review store error: {error}"}, 503)
        finally:
            con.close()

    def do_POST(self):
        route = unquote(urlsplit(self.path).path)
        if not route.startswith("/api/review/"):
            return self.json_response({"error": "Only review labels can be written"}, 405)
        # A page on another origin cannot send JSON here without a CORS preflight this server never
        # approves, and a stated Origin must be this server: no cross-site label writes.
        origin = self.headers.get("Origin")
        allowed = {f"http://{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}
        if origin is not None and origin not in allowed:
            return self.json_response({"error": "Cross-origin writes are refused"}, 403)
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            return self.json_response({"error": "Send application/json"}, 415)
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_REVIEW_BODY:
            return self.json_response({"error": "Body missing or too large"}, 413)
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            return self.json_response({"error": "Body is not JSON"}, 400)
        if not isinstance(body, dict):
            return self.json_response({"error": "Body must be a JSON object"}, 400)
        return self.serve_review(route[len("/api/review/") :], {}, body)

    def json_response(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, allow_nan=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_head(self):
        parts = urlsplit(self.path)
        route = unquote(parts.path)
        if route == "/":
            # Keep the query so shared links (?protocol_id=…, ?sample=…) open the view they name.
            self.send_response(302)
            self.send_header("Location", "/analysis/dashboard/" + (f"?{parts.query}" if parts.query else ""))
            self.end_headers()
            return None
        path = Path(self.translate_path(self.path)).resolve()
        # Expose the static application and result JSON; leave other repo files private.
        is_app = path.is_relative_to(DASHBOARD) and path.suffix in {".html", ".css", ".js", ".svg", ".png", ".woff2"}
        is_json = path.is_relative_to(ROOT / "results") and path.suffix == ".json"
        if path == DASHBOARD:
            is_app = True
        if not (is_app or is_json):
            self.send_error(404, "Choose a JSON file with Add JSON to load other paths.")
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the dashboard in your browser")
    parser.add_argument("--db", type=Path, default=STORE, help="Research store (opened read-only)")
    parser.add_argument("--review-db", type=Path, default=REVIEW_DB, help="Human review labels (written)")
    args = parser.parse_args()
    if not args.db.is_file():
        parser.exit(1, f"Store not found: {args.db}\n")
    handler = partial(Handler, directory=str(ROOT))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
        server.store = Store(args.db)
        server.review_db = args.review_db
    except OSError as error:
        parser.exit(1, f"Could not start server: {error}. Try --port 8766.\n")
    url = f"http://127.0.0.1:{server.server_port}/analysis/dashboard/"
    print(f"\n  Subversion · Research console\n  {url}\n\n  Press Ctrl+C to stop.\n", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
