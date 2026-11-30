#!/usr/bin/env python3
"""Operate the store: back it up, restore it, verify its evidence, export a view.

    uv run python scripts/store_admin.py backup  --db results/store.db --to backups/
    uv run python scripts/store_admin.py verify  --db results/store.db
    uv run python scripts/store_admin.py restore --from backups/store-....db --to results/store.db
    uv run python scripts/store_admin.py export  --db results/store.db --view v_cell

`backup` uses SQLite's online backup API, so it is safe while the store is being written to and
does not depend on filesystem copy semantics or on the WAL being checkpointed first. A plain `cp`
of a WAL-mode database can capture a torn state; this cannot.

`verify` is the fidelity check the migration's acceptance depends on: it re-hashes every stored
raw record and artifact against the digest recorded at import, so silent corruption is detectable
without the original files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from subversion.store.ingest import decompress, file_sha256  # noqa: E402


def backup(db: Path, to: Path, label: str | None = None) -> Path:
    to.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = to / f"{db.stem}-{stamp}{('-' + label) if label else ''}.db"
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(out)
    with dst:
        src.backup(dst)  # online backup: consistent without quiescing writers
    dst.close()
    src.close()
    digest = file_sha256(out)  # streamed: the store is far larger than memory should hold
    (out.with_suffix(".db.sha256")).write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    return out


def restore(src: Path, to: Path) -> Path:
    checksum = src.with_suffix(".db.sha256")
    if checksum.exists():
        want = checksum.read_text().split()[0]
        got = file_sha256(src)
        if want != got:
            raise SystemExit(f"REFUSING to restore: checksum mismatch\n  want {want}\n  got  {got}")
    if to.exists():
        # Never overwrite a store without leaving the previous one behind.
        to.rename(to.with_suffix(f".db.replaced-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"))
    for suffix in ("-wal", "-shm"):
        stale = Path(str(to) + suffix)
        if stale.exists():
            stale.unlink()
    shutil.copyfile(src, to)  # streamed
    return to


def verify(db: Path, *, limit: int | None = None) -> dict:
    """Re-hash stored evidence against the digests recorded at import."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    report = {
        "raw_records": 0,
        "raw_bad": [],
        "artifacts": 0,
        "artifact_bad": [],
        "integrity_check": con.execute("PRAGMA integrity_check").fetchone()[0],
        "foreign_key_violations": len(con.execute("PRAGMA foreign_key_check").fetchall()),
        "schema_version": con.execute("PRAGMA user_version").fetchone()[0],
    }

    q = "SELECT raw_id, sha256, codec, body, bytes_raw FROM raw_record"
    if limit:
        q += f" LIMIT {limit}"
    for raw_id, want, codec, body, size in con.execute(q):
        data = decompress(body, codec)
        report["raw_records"] += 1
        if hashlib.sha256(data).hexdigest() != want or len(data) != size:
            report["raw_bad"].append(raw_id)

    q = "SELECT artifact_id, sha256, codec, body, bytes_raw FROM artifact"
    if limit:
        q += f" LIMIT {limit}"
    for art_id, want, codec, body, size in con.execute(q):
        data = decompress(body, codec)
        report["artifacts"] += 1
        if hashlib.sha256(data).hexdigest() != want or len(data) != size:
            report["artifact_bad"].append(art_id)
    con.close()
    report["ok"] = (
        not report["raw_bad"]
        and not report["artifact_bad"]
        and report["integrity_check"] == "ok"
        and report["foreign_key_violations"] == 0
    )
    return report


def export(db: Path, view: str, out: Path | None) -> int:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('view','table')", (view,)).fetchone():
        raise SystemExit(f"no such view or table: {view}")
    rows = [dict(r) for r in con.execute(f"SELECT * FROM {view}")]  # noqa: S608 - checked above
    text = json.dumps(rows, indent=1, default=str)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out} ({len(rows)} rows)")
    else:
        print(text)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backup")
    b.add_argument("--db", type=Path, required=True)
    b.add_argument("--to", type=Path, default=Path("backups"))
    b.add_argument("--label")

    r = sub.add_parser("restore")
    r.add_argument("--from", dest="src", type=Path, required=True)
    r.add_argument("--to", type=Path, required=True)

    v = sub.add_parser("verify")
    v.add_argument("--db", type=Path, required=True)
    v.add_argument("--limit", type=int, default=None)

    e = sub.add_parser("export")
    e.add_argument("--db", type=Path, required=True)
    e.add_argument("--view", required=True)
    e.add_argument("--out", type=Path, default=None)

    a = p.parse_args(argv)
    if a.cmd == "backup":
        out = backup(a.db, a.to, a.label)
        print(f"backup -> {out} ({out.stat().st_size / 1e9:.2f} GB)\nchecksum -> {out}.sha256")
    elif a.cmd == "restore":
        print(f"restored -> {restore(a.src, a.to)}")
    elif a.cmd == "verify":
        rep = verify(a.db, limit=a.limit)
        print(json.dumps({k: v for k, v in rep.items() if k not in ("raw_bad", "artifact_bad")}, indent=1))
        if rep["raw_bad"]:
            print(f"CORRUPT raw records: {rep['raw_bad'][:10]}", file=sys.stderr)
        if rep["artifact_bad"]:
            print(f"CORRUPT artifacts: {rep['artifact_bad'][:10]}", file=sys.stderr)
        return 0 if rep["ok"] else 1
    elif a.cmd == "export":
        export(a.db, a.view, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
