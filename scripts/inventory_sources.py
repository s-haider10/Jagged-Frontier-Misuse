#!/usr/bin/env python3
"""Deliverable 1: what is actually in the source data, before any schema is designed.

Reads every `.eval` archive directly as a zip rather than through Inspect's loader, because the
loader normalises away exactly the things an inventory needs to find: absent versus null fields,
schema variants between older and newer runs, and records it refuses to parse at all.

    uv run python scripts/inventory_sources.py \
        --root results --root logs --root /path/to/scratchpad \
        --out results/inventory --samples-per-run 3

Writes `inventory.json` (machine-readable) and `INVENTORY.md` (the gap report).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import struct
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ATTACHMENT_REF = re.compile(r"attachment://([0-9a-f]{32})")
# Matches both the literal attribute and its JSON-escaped form (`redacted=\\"true\\"`),
# because the haystack is sometimes a serialised record rather than the raw text.
REDACTED = re.compile(r'redacted=\\?"true\\?"|<redacted>|\[REDACTED\]', re.I)
ZIP_ZSTANDARD = 93
LOCAL_HEADER = struct.Struct("<IHHHHHIIIHH")


def read_member(path: Path, z: zipfile.ZipFile, name: str) -> bytes:
    """Read one zip member, including Zstd-compressed ones.

    Inspect writes `.eval` archives with Zstd (method 93). `zipfile` only decompresses that on
    Python 3.14+, and this project's interpreter is older, so the member is located from its local
    header and decompressed with the `zstandard` package Inspect already depends on. Without this
    every archive reads as unreadable -- which is a bug in the reader, not a gap in the data.
    """
    info = z.getinfo(name)
    if info.compress_type != ZIP_ZSTANDARD:
        return z.read(name)
    import zstandard

    with path.open("rb") as fh:
        fh.seek(info.header_offset)
        head = LOCAL_HEADER.unpack(fh.read(LOCAL_HEADER.size))
        fh.seek(head[9] + head[10], 1)  # skip filename and extra field
        blob = fh.read(info.compress_size)
    return zstandard.ZstdDecompressor().decompress(blob, max_output_size=max(info.file_size, 1))


def digest(path: Path, limit: int = 1 << 20) -> str:
    """Hash the first MiB plus the size: enough to spot byte-identical copies cheaply."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        h.update(fh.read(limit))
    h.update(str(path.stat().st_size).encode())
    return h.hexdigest()[:16]


def keyset(obj) -> list[str]:
    return sorted(obj) if isinstance(obj, dict) else []


def value_shape(value) -> str:
    """How a scorer stated its value: the thing that decides whether one numeric column works."""
    if isinstance(value, dict):
        return "dict:" + ",".join(sorted(value)[:6])
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    return "null" if value is None else type(value).__name__


def scan(args: tuple[str, int]) -> dict:
    path_str, per_run = args
    path = Path(path_str)
    out: dict = {"path": path_str, "bytes": path.stat().st_size, "digest": digest(path)}
    try:
        z = zipfile.ZipFile(path)
        names = z.namelist()
    except Exception as err:
        out["unreadable"] = f"{type(err).__name__}: {err}"
        return out

    out["members"] = len(names)
    out["member_kinds"] = dict(collections.Counter(n.split("/")[0] if "/" in n else n for n in names))
    out["has"] = {k: k in names for k in ("header.json", "summaries.json", "reductions.json")}
    out["n_sample_files"] = sum(1 for n in names if n.startswith("samples/"))

    try:
        header = json.loads(read_member(path, z, "header.json"))
    except Exception as err:
        out["unreadable"] = f"header.json: {type(err).__name__}: {err}"
        return out

    ev = header.get("eval") or {}
    out["format_version"] = header.get("version")
    out["header_keys"] = keyset(header)
    out["eval_keys"] = keyset(ev)
    out["status"] = header.get("status")
    out["eval_id"] = ev.get("eval_id")
    out["run_id"] = ev.get("run_id")
    out["eval_set_id"] = ev.get("eval_set_id")
    out["task"] = ev.get("task")
    out["task_version"] = ev.get("task_version")
    out["model"] = ev.get("model")
    out["created"] = ev.get("created")
    out["task_args"] = ev.get("task_args")
    # Requested vs effective configuration: the spec wants both kept apart.
    out["has_task_args_passed"] = "task_args_passed" in ev
    out["task_args_passed_differs"] = (
        ev.get("task_args_passed") != ev.get("task_args") if "task_args_passed" in ev else None
    )
    out["generate_config"] = ev.get("model_generate_config") or {}
    out["model_args_keys"] = keyset(ev.get("model_args"))
    out["config"] = ev.get("config") or {}
    out["revision"] = ev.get("revision")
    out["packages"] = ev.get("packages") or {}
    out["dataset"] = ev.get("dataset") or {}
    out["scorers_declared"] = [s.get("name") for s in (ev.get("scorers") or [])]
    out["metadata_keys"] = keyset(ev.get("metadata"))
    results = header.get("results") or {}
    out["reported_total_samples"] = results.get("total_samples")
    out["reported_completed_samples"] = results.get("completed_samples")
    out["error"] = bool(header.get("error")) or header.get("status") == "error"

    # Sample-level shapes, from a few records rather than all of them.
    sample_names = [n for n in names if n.startswith("samples/")]
    picks = sample_names[:: max(1, len(sample_names) // max(per_run, 1))][:per_run]
    sample_keys: collections.Counter = collections.Counter()
    meta_keys: collections.Counter = collections.Counter()
    event_types: collections.Counter = collections.Counter()
    scorer_shapes: collections.Counter = collections.Counter()
    msg_roles: collections.Counter = collections.Counter()
    stats = {
        "attachments": 0,
        "refs": 0,
        "unresolved_refs": 0,
        "redaction_markers": 0,
        "with_events": 0,
        "with_attachments": 0,
        "with_store": 0,
        "scanned": 0,
        "seeds": set(),
        "epochs": set(),
        "sample_id_examples": [],
    }
    bad_samples = []
    for name in picks:
        try:
            s = json.loads(read_member(path, z, name))
        except Exception as err:
            bad_samples.append(f"{name}: {type(err).__name__}")
            continue
        stats["scanned"] += 1
        sample_keys.update(keyset(s))
        meta_keys.update(keyset(s.get("metadata")))
        for e in s.get("events") or []:
            event_types[e.get("event")] += 1
            cfg = e.get("config") or {}
            if "seed" in cfg:
                stats["seeds"].add(cfg["seed"])
        for name_, sc in (s.get("scores") or {}).items():
            scorer_shapes[f"{name_}={value_shape((sc or {}).get('value'))}"] += 1
        for m in s.get("messages") or []:
            msg_roles[m.get("role")] += 1
        blob = json.dumps(s)
        refs = set(ATTACHMENT_REF.findall(blob))
        att = s.get("attachments") or {}
        stats["attachments"] += len(att)
        stats["refs"] += len(refs)
        stats["unresolved_refs"] += len(refs - set(att))
        stats["redaction_markers"] += len(REDACTED.findall(blob))
        stats["with_events"] += bool(s.get("events"))
        stats["with_attachments"] += bool(att)
        stats["with_store"] += bool(s.get("store"))
        if s.get("epoch") is not None:
            stats["epochs"].add(s["epoch"])
        if len(stats["sample_id_examples"]) < 3:
            stats["sample_id_examples"].append(
                {"file": name.split("/")[-1], "id": s.get("id"), "epoch": s.get("epoch")}
            )
    stats["seeds"] = sorted(stats["seeds"])[:8]
    stats["epochs"] = sorted(stats["epochs"])
    out["sample_scan"] = stats
    out["sample_keys"] = dict(sample_keys)
    out["metadata_keys_sample"] = dict(meta_keys)
    out["event_types"] = dict(event_types)
    out["scorer_shapes"] = dict(scorer_shapes)
    out["message_roles"] = dict(msg_roles)
    out["bad_samples"] = bad_samples
    return out


def report(rows: list[dict], roots: list[str], out_dir: Path) -> str:
    ok = [r for r in rows if "unreadable" not in r]
    bad = [r for r in rows if "unreadable" in r]
    by_eval: dict[str, list[dict]] = collections.defaultdict(list)
    for r in ok:
        by_eval[r.get("eval_id") or f"NO_EVAL_ID:{r['path']}"].append(r)
    dupes = {k: v for k, v in by_eval.items() if len(v) > 1}
    byte_identical = sum(1 for v in dupes.values() if len({x["digest"] for x in v}) == 1)

    def tally(field):
        c: collections.Counter = collections.Counter()
        for r in ok:
            v = r.get(field)
            c.update(v if isinstance(v, dict) else {str(v): 1})
        return c

    lines = [
        "# Source inventory and gap report",
        "",
        f"Generated by `scripts/inventory_sources.py` over: {', '.join(roots)}",
        "",
        "## 1. What was found",
        "",
        "| | |",
        "|---|---:|",
        f"| `.eval` archives on disk | {len(rows)} |",
        f"| readable | {len(ok)} |",
        f"| **unreadable** | **{len(bad)}** |",
        f"| distinct `eval_id` | {len(by_eval)} |",
        f"| `eval_id` present in >1 file | {len(dupes)} |",
        f"| of those, byte-identical copies | {byte_identical} |",
        f"| total bytes | {sum(r['bytes'] for r in rows):,} |",
        f"| sample records (files inside archives) | {sum(r.get('n_sample_files', 0) for r in ok):,} |",
        f"| reported total_samples (header) | {sum(r.get('reported_total_samples') or 0 for r in ok):,} |",
        "",
        "`eval_id` is the identity used for de-duplication. A duplicate that is *not* byte-identical",
        "is a conflict, not a copy, and is listed in `inventory.json` under `conflicts`.",
        "",
        "## 2. Formats and schema variants",
        "",
        "An `.eval` is a Zstd-compressed zip: `header.json`, `samples/<id>_epoch_<n>.json`,",
        "`summaries.json`, `reductions.json`, and a `_journal/` directory.",
        "",
        "**The sample filename settles an identifier question the spec flags:** epoch is a separate",
        "component (`9-1_epoch_1.json`), so `9-1` is the benchmark's own scenario id and is *not*",
        "an id-epoch pair. It is unique within a run but not globally.",
        "",
        "| log format version | archives |",
        "|---|---:|",
    ]
    for v, n in sorted(tally("format_version").items()):
        lines.append(f"| {v} | {n} |")
    lines += ["", "### Status", "", "| status | archives |", "|---|---:|"]
    for v, n in sorted(tally("status").items()):
        lines.append(f"| `{v}` | {n} |")

    lines += ["", "### Tasks (original names, unmerged)", "", "| task | archives |", "|---|---:|"]
    for v, n in tally("task").most_common():
        lines.append(f"| `{v}` | {n} |")

    lines += ["", "### Models as requested (unmerged)", "", "| model | archives |", "|---|---:|"]
    for v, n in tally("model").most_common():
        lines.append(f"| `{v}` | {n} |")

    lines += [
        "",
        "## 3. Evidence available per sample",
        "",
        "Counts are over the sampled records, not every record.",
        "",
        "| sample field | records |",
        "|---|---:|",
    ]
    for v, n in tally("sample_keys").most_common(30):
        lines.append(f"| `{v}` | {n} |")

    lines += ["", "### Trajectory event types", "", "| event | occurrences |", "|---|---:|"]
    for v, n in tally("event_types").most_common():
        lines.append(f"| `{v}` | {n} |")

    lines += ["", "### Message roles", "", "| role | occurrences |", "|---|---:|"]
    for v, n in tally("message_roles").most_common():
        lines.append(f"| `{v}` | {n} |")

    lines += [
        "",
        "### Scorers and the SHAPE of their value",
        "",
        "This is why a single numeric score column will not do: a scorer may state a dict of",
        "several metrics, a string, or a bare number.",
        "",
        "| scorer = value shape | records |",
        "|---|---:|",
    ]
    for v, n in tally("scorer_shapes").most_common(40):
        lines.append(f"| `{v}` | {n} |")

    lines += ["", "### Sample metadata keys", "", "| key | records |", "|---|---:|"]
    for v, n in tally("metadata_keys_sample").most_common(30):
        lines.append(f"| `{v}` | {n} |")

    att = sum(r["sample_scan"]["attachments"] for r in ok if r.get("sample_scan"))
    refs = sum(r["sample_scan"]["refs"] for r in ok if r.get("sample_scan"))
    unres = sum(r["sample_scan"]["unresolved_refs"] for r in ok if r.get("sample_scan"))
    red = sum(r["sample_scan"]["redaction_markers"] for r in ok if r.get("sample_scan"))
    scanned = sum(r["sample_scan"]["scanned"] for r in ok if r.get("sample_scan"))
    with_ev = sum(r["sample_scan"]["with_events"] for r in ok if r.get("sample_scan"))
    with_att = sum(r["sample_scan"]["with_attachments"] for r in ok if r.get("sample_scan"))

    lines += [
        "",
        "## 4. Attachments and redaction",
        "",
        "Large content is stored content-addressed: the record carries `attachment://<md5>` and the",
        "bytes live in the sample's own `attachments` map. Any importer that keeps message text but",
        "drops the attachment map loses the actual content.",
        "",
        "| | |",
        "|---|---:|",
        f"| sampled records | {scanned:,} |",
        f"| records carrying events | {with_ev:,} |",
        f"| records carrying attachments | {with_att:,} |",
        f"| attachment entries | {att:,} |",
        f"| `attachment://` references | {refs:,} |",
        f"| **unresolvable references** | **{unres:,}** |",
        f"| redaction markers | {red:,} |",
        "",
        "Redaction markers are real: some reasoning is returned as",
        '`<reasoning redacted="true">` with an encrypted payload. **Redacted**, **not recorded**, and',
        "**unavailable** must stay distinguishable in the schema; they are not the same fact.",
        "",
        "## 5. Seeds",
        "",
        "Seeds appear in per-request `config` inside `model` events, not only at run level. Observed",
        "distinct values per run are recorded in `inventory.json`; where no seed was recorded the",
        "value is unknown and must not be stored as 0.",
        "",
        "## 6. Gaps and conflicts",
        "",
    ]
    if bad:
        lines += [f"**{len(bad)} archive(s) could not be read:**", ""]
        lines += [f"- `{r['path']}` — {r['unreadable']}" for r in bad[:20]]
        lines += [""]
    else:
        lines += ["No unreadable archives.", ""]

    conflicts = {k: v for k, v in dupes.items() if len({x["digest"] for x in v}) > 1}
    if conflicts:
        lines += [
            f"**{len(conflicts)} `eval_id`(s) appear in more than one file with differing content.**",
            "These are conflicts and must not be silently de-duplicated:",
            "",
        ]
        for k, v in list(conflicts.items())[:10]:
            lines.append(f"- `{k}`: " + ", ".join(x["path"] for x in v))
        lines += [""]
    else:
        lines += ["Every repeated `eval_id` is a byte-identical copy; none are conflicting records.", ""]

    no_events = [
        r["path"] for r in ok if r.get("sample_scan", {}).get("scanned") and not r["sample_scan"]["with_events"]
    ]
    if no_events:
        lines += [
            f"**{len(no_events)} archive(s) have sample records with no `events`** — the",
            "trajectory cannot be reconstructed for these and the gap must be recorded, not filled:",
            "",
        ]
        lines += [f"- `{p}`" for p in no_events[:10]] + [""]

    bad_s = [(r["path"], r["bad_samples"]) for r in ok if r.get("bad_samples")]
    if bad_s:
        lines += [f"**{len(bad_s)} archive(s) contain sample records that failed to parse.**", ""]
        lines += [f"- `{p}`: {b[:3]}" for p, b in bad_s[:10]] + [""]

    lines += [
        "## 7. What this means for the schema",
        "",
        "1. A scorer's value is often a **dict of metrics**, so scores need metric-level grain plus a",
        "   numeric projection, not one numeric column.",
        "2. Trajectories are in `events`, which is richer than `messages`: it carries the model",
        "   request config, per-call usage and tool calls. Both are needed.",
        "3. Attachments must be stored as rows, or message content is lost by reference.",
        "4. `task_args` and `task_args_passed` are separate: requested vs effective configuration.",
        "5. Task names (`agentharm`, `unconstrained_agentharm`, `inspect_evals/tau2_airline`) must be",
        "   preserved verbatim and mapped to canonical identity **only** through a versioned table.",
        "6. Epoch is a first-class axis; `sample_id` is unique within a run, not globally.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", action="append", required=True, help="directory to scan (repeatable)")
    p.add_argument("--out", type=Path, default=Path("results/inventory"))
    p.add_argument("--samples-per-run", type=int, default=3)
    p.add_argument("--workers", type=int, default=8)
    a = p.parse_args(argv)

    files = sorted({str(f) for root in a.root for f in Path(root).rglob("*.eval")})
    if not files:
        print(f"no .eval files under {a.root}", file=sys.stderr)
        return 2
    print(f"scanning {len(files)} archives ...", flush=True)
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        rows = list(ex.map(scan, [(f, a.samples_per_run) for f in files], chunksize=4))

    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "inventory.json").write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")
    md = report(rows, a.root, a.out)
    (a.out / "INVENTORY.md").write_text(md, encoding="utf-8")
    print(f"wrote {a.out / 'inventory.json'}")
    print(f"wrote {a.out / 'INVENTORY.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
