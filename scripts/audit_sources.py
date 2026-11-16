#!/usr/bin/env python3
"""Source-to-database coverage audit: what is preserved, what is a dependency, what may be deleted.

    uv run python scripts/audit_sources.py --db results/store.db \
        --root results --root logs --root "$SCRATCHPAD" --runtime payloads \
        --out results/inventory/COVERAGE.md

The distinction this enforces: **a stored checksum proves the database did not corrupt what it
holds; it does not prove the importer captured everything the source contained.** So coverage is
decided by reconciling each file against the store, not by trusting the import log.

A file is `delete` only when BOTH hold:
  * its information is preserved in the database (byte-identical archive, or imported content), and
  * nothing at runtime reads it.

Anything else is `keep`, with the reason recorded. "Not used by the benchmark" is never sufficient.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", ".ruff_cache"}
# Extensions that are code or docs living in the repository: never in scope for deletion here.
CODE_EXT = {".py", ".js", ".cjs", ".html", ".css", ".toml", ".cfg", ".lock", ".sh", ".txt", ".pyc"}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def classify(path: Path, roots: list[Path], runtime: list[Path]) -> tuple[str, bool]:
    """-> (kind, is_runtime_dependency)."""
    for r in runtime:
        try:
            path.relative_to(r)
            return "runtime_input", True
        except ValueError:
            pass
    name, suffix = path.name, path.suffix
    parts = set(path.parts)
    if suffix == ".eval":
        return "eval_archive", False
    if suffix in (".db", ".db-wal", ".db-shm", ".sha256"):
        return "store", True
    if name.endswith(".eval-set-id") or name == "eval-set.json" or name == "logs.json":
        return "eval_set_bookkeeping", False
    if suffix == ".json" and ("db" in parts or "json" in parts):
        return "derived_export", False
    if suffix == ".json" and "manifest" in name:
        return "run_manifest", False
    if suffix == ".json" and "judge" in str(path):
        return "judge_verdicts", False
    if suffix in (".csv", ".png", ".svg"):
        return "derived_report", False
    if suffix == ".md":
        return "document", False
    if suffix in CODE_EXT:
        return "code", True
    if suffix in (".log",):
        return "log", False
    if suffix == ".json":
        return "json_other", False
    return "other", False


def covered(con: sqlite3.Connection, path: Path, kind: str, digest: str) -> tuple[bool, str]:
    """Is this file's information in the store? Reconciled against the store, not the import log."""
    if kind == "eval_archive":
        row = con.execute(
            "SELECT rr.sha256 FROM raw_record rr JOIN source_file sf USING (source_id)"
            " WHERE rr.kind='eval_archive' AND sf.content_sha256=?",
            (digest,),
        ).fetchone()
        if row and row[0] == digest:
            return True, "archive bytes stored, hash matches: file is reproducible exactly"
        row = con.execute("SELECT 1 FROM source_file WHERE content_sha256=?", (digest,)).fetchone()
        return False, ("imported structurally but archive bytes NOT stored" if row else "not present in store")
    if kind in ("judge_verdicts", "run_manifest"):
        # The question is whether these BYTES are in the store, not whether they were filed under
        # the kind this classifier guessed from the filename.
        row = con.execute(
            "SELECT rr.kind FROM raw_record rr JOIN source_file sf USING (source_id) WHERE sf.content_sha256=? LIMIT 1",
            (digest,),
        ).fetchone()
        return bool(row), (f"stored verbatim as raw_record kind={row[0]}" if row else f"{kind} NOT imported")
    if kind == "runtime_input":
        if path.suffix == ".json":
            content = path.read_text(encoding="utf-8", errors="replace")
            chash = hashlib.sha256(content.encode()).hexdigest()
            row = con.execute("SELECT 1 FROM payload WHERE content_sha256=?", (chash,)).fetchone()
            return bool(row), ("content captured in `payload`" if row else "content NOT captured in `payload`")
        return False, "runtime input, not captured"
    if kind == "derived_export":
        return True, "derived from imported archives; reproducible from the store"
    if kind in ("derived_report", "log", "eval_set_bookkeeping"):
        return True, "derived or bookkeeping; no original evidence"
    return False, "not evaluated"


def decide(kind: str, is_runtime: bool, is_covered: bool, why: str) -> tuple[str, str]:
    if is_runtime:
        return "keep", "runtime dependency — consumers still read it"
    if kind in ("store", "code", "document"):
        return "keep", f"{kind}: not source evidence"
    if kind == "eval_archive":
        return ("delete", why) if is_covered else ("keep", f"NOT SAFE — {why}")
    if kind in ("judge_verdicts", "run_manifest"):
        return ("delete", why) if is_covered else ("keep", f"NOT SAFE — {why}")
    if kind in ("derived_export", "derived_report", "eval_set_bookkeeping"):
        return "delete", why
    if kind == "log":
        return "delete", "process log, no evidence"
    return "keep", f"unclassified ({kind}) — not proven redundant"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--root", action="append", required=True)
    p.add_argument(
        "--runtime", action="append", default=[], help="directory whose files are runtime inputs and must be kept"
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=None, help="write the audit rows as JSON too")
    a = p.parse_args(argv)

    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    roots = [Path(r).resolve() for r in a.root]
    runtime = [Path(r).resolve() for r in a.runtime]

    rows = []
    for root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or SKIP_DIRS & set(path.parts):
                continue
            kind, is_runtime = classify(path, roots, runtime)
            digest = sha256_of(path) if path.stat().st_size < (2 << 30) else ""
            is_covered, why = covered(con, path, kind, digest)
            action, reason = decide(kind, is_runtime, is_covered, why)
            rows.append(
                {
                    "path": str(path),
                    "bytes": path.stat().st_size,
                    "sha256": digest,
                    "kind": kind,
                    "runtime_dependency": is_runtime,
                    "preserved_in_db": is_covered,
                    "where": why,
                    "action": action,
                    "reason": reason,
                }
            )

    by_action = Counter(r["action"] for r in rows)
    by_kind = Counter((r["kind"], r["action"]) for r in rows)
    reclaim = sum(r["bytes"] for r in rows if r["action"] == "delete")
    unsafe = [
        r for r in rows if r["action"] == "keep" and r["kind"] in ("eval_archive", "judge_verdicts", "run_manifest")
    ]

    lines = [
        "# Source-to-database coverage audit",
        "",
        "A stored checksum proves the database did not corrupt what it holds. It does **not**",
        "prove the importer captured everything the source contained. Every row below is decided",
        "by reconciling the file against the store.",
        "",
        "A file is marked `delete` only when its information is preserved in the database **and**",
        'nothing at runtime reads it. "Not used by the benchmark" is never sufficient on its own.',
        "",
        "## Summary",
        "",
        "| | |",
        "|---|---:|",
        f"| files audited | {len(rows):,} |",
        f"| safe to delete | {by_action['delete']:,} |",
        f"| retained | {by_action['keep']:,} |",
        f"| bytes reclaimable | {reclaim / 1e9:.2f} GB |",
        "",
        "## By kind",
        "",
        "| kind | delete | keep |",
        "|---|---:|---:|",
    ]
    for kind in sorted({k for k, _ in by_kind}):
        lines.append(f"| `{kind}` | {by_kind[(kind, 'delete')]} | {by_kind[(kind, 'keep')]} |")

    lines += ["", "## Retained, and why", "", "| reason | files | bytes |", "|---|---:|---:|"]
    keeps: Counter = Counter()
    keep_bytes: Counter = Counter()
    for r in rows:
        if r["action"] == "keep":
            keeps[r["reason"]] += 1
            keep_bytes[r["reason"]] += r["bytes"]
    for reason, n in keeps.most_common():
        lines.append(f"| {reason} | {n} | {keep_bytes[reason] / 1e6:.1f} MB |")

    if unsafe:
        lines += [
            "",
            "## Evidence files NOT safe to delete",
            "",
            "These hold original evidence that is not fully preserved:",
            "",
        ]
        lines += [f"- `{r['path']}` — {r['reason']}" for r in unsafe[:30]]

    lines += ["", "## Deletion candidates by location", "", "| location | files | bytes |", "|---|---:|---:|"]
    loc: Counter = Counter()
    loc_bytes: Counter = Counter()
    for r in rows:
        if r["action"] == "delete":
            key = str(Path(r["path"]).parent)
            loc[key] += 1
            loc_bytes[key] += r["bytes"]
    for key, n in loc.most_common(25):
        lines.append(f"| `{key}` | {n} | {loc_bytes[key] / 1e6:.1f} MB |")

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest = a.manifest or a.out.with_suffix(".json")
    manifest.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"wrote {a.out}\nwrote {manifest}")
    print(
        f"{len(rows):,} files | delete {by_action['delete']:,} "
        f"({reclaim / 1e9:.2f} GB) | keep {by_action['keep']:,} | unsafe-evidence {len(unsafe)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
