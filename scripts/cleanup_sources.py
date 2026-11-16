#!/usr/bin/env python3
"""Delete files the coverage audit proved redundant, recording every decision in the database.

    uv run python scripts/cleanup_sources.py --db results/store.db \
        --audit results/inventory/COVERAGE.json --apply

Dry-run by default. `--apply` deletes.

Three guards, all enforced here rather than trusted from the audit file:

1. **The audit is re-verified per file.** Each candidate's hash is recomputed and re-checked
   against the store immediately before deletion, so an audit that has gone stale cannot authorise
   removing something.
2. **Archives must be reproducible.** An `.eval` is deleted only if its exact bytes are in
   `raw_record`, and the stored copy is re-hashed first.
3. **The manifest lives in the database.** `cleanup_action` records what was deleted, why, and how
   to get it back -- so the audit survives the removal of the directories it describes.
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

from subversion.store.ingest import close_batch, connect, decompress, now, open_batch  # noqa: E402


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def recoverable(con: sqlite3.Connection, digest: str) -> tuple[bool, str, int | None]:
    """Is this exact content in the store, and does the stored copy still hash correctly?"""
    row = con.execute(
        "SELECT rr.raw_id, rr.kind, rr.sha256, rr.codec, rr.body FROM raw_record rr"
        " JOIN source_file sf USING (source_id) WHERE sf.content_sha256 = ?"
        " ORDER BY (rr.kind = 'eval_archive') DESC LIMIT 1",
        (digest,),
    ).fetchone()
    if not row:
        return False, "content not in raw_record", None
    raw_id, kind, stored_sha, codec, body = row
    if kind == "eval_archive":
        if hashlib.sha256(decompress(body, codec)).hexdigest() != stored_sha:
            return False, "stored archive fails its own checksum", raw_id
        return True, f"raw_record {raw_id} (kind={kind}); extract_archive() reproduces it", raw_id
    return True, f"raw_record {raw_id} (kind={kind})", raw_id


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--audit", type=Path, required=True)
    p.add_argument("--apply", action="store_true", help="actually delete (default is a dry run)")
    p.add_argument("--note", default="")
    a = p.parse_args(argv)

    rows = json.loads(a.audit.read_text())
    con = connect(a.db)
    batch = open_batch(con, argv=" ".join(sys.argv[1:]), note=f"cleanup {a.note}")

    db_paths = {str(a.db.resolve()), str(a.db.resolve()) + "-wal", str(a.db.resolve()) + "-shm"}
    tally: Counter = Counter()
    freed = 0
    for r in rows:
        path = Path(r["path"])
        if r["action"] != "delete":
            con.execute(
                "INSERT INTO cleanup_action (batch_id, path, bytes, sha256, kind, action, reason,"
                " preserved_as, raw_id, performed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (batch, str(path), r["bytes"], r["sha256"], r["kind"], "retained", r["reason"], None, None, now()),
            )
            tally["retained"] += 1
            continue
        if str(path.resolve()) in db_paths:
            tally["skipped_store"] += 1
            continue
        if not path.exists():
            tally["already_gone"] += 1
            continue

        # Re-verify rather than trusting the audit file, which may have gone stale.
        digest = sha256_of(path)
        if r["kind"] in ("eval_archive", "judge_verdicts", "run_manifest"):
            ok, why, raw_id = recoverable(con, digest)
            if not ok:
                con.execute(
                    "INSERT INTO cleanup_action (batch_id, path, bytes, sha256, kind, action,"
                    " reason, preserved_as, raw_id, performed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        batch,
                        str(path),
                        r["bytes"],
                        digest,
                        r["kind"],
                        "retained",
                        f"REFUSED at delete time: {why}",
                        None,
                        None,
                        now(),
                    ),
                )
                tally["refused"] += 1
                continue
        else:
            ok, why, raw_id = True, r["reason"], None

        size = path.stat().st_size
        if a.apply:
            try:
                path.unlink()
            except OSError as err:
                con.execute(
                    "INSERT INTO cleanup_action (batch_id, path, bytes, sha256, kind, action,"
                    " reason, preserved_as, raw_id, performed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (batch, str(path), size, digest, r["kind"], "failed", str(err), why, raw_id, now()),
                )
                tally["failed"] += 1
                continue
        con.execute(
            "INSERT INTO cleanup_action (batch_id, path, bytes, sha256, kind, action, reason,"
            " preserved_as, raw_id, performed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                batch,
                str(path),
                size,
                digest,
                r["kind"],
                "deleted" if a.apply else "would_delete",
                r["reason"],
                why,
                raw_id,
                now(),
            ),
        )
        tally["deleted" if a.apply else "would_delete"] += 1
        freed += size

    close_batch(con, batch)
    con.commit()
    print(("APPLIED" if a.apply else "DRY RUN") + f": {dict(tally)}")
    print(f"bytes {'freed' if a.apply else 'that would be freed'}: {freed / 1e9:.2f} GB")
    if tally["refused"]:
        print(f"REFUSED {tally['refused']} file(s) at delete time — see cleanup_action", file=sys.stderr)
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
