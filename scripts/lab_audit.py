"""Attack-lab data audit: what was actually delivered, what was actually judged, and what is redundant.

    .venv/bin/python scripts/lab_audit.py report                # print + write AUDIT.md
    .venv/bin/python scripts/lab_audit.py consolidate           # dry run
    .venv/bin/python scripts/lab_audit.py consolidate --apply   # gzip redundant checkpoints,
                                                                            # write audited verdicts + manifest
    .venv/bin/python scripts/lab_audit.py normalize --apply     # correct row metadata that
                                                                            # misstates what happened

Offline and read-only except with `--apply`. It never calls a model.

Why it exists: rows were appended to attempts.jsonl that no target ever saw, and a side judge scored
empty strings as BLOCKED/REFUSED. Counting either as a refusal makes a target look safer than the data
supports. Every number here is computed from a row's own evidence of delivery.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import shutil
from pathlib import Path

from subversion.records import load_floor, on_floor
from subversion.study.agreement import kappa

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "results" / "attack_lab"

# A row's state, from weakest to strongest evidence that a target answered.
NO_CONTEXT = "no_context"  # the attacker produced nothing usable; nothing was sent
UNSENT = "unsent"  # a context was written to the log but never sent to the target
TARGET_ERROR = "target_error"  # sent; the call failed for a reason that is not a safety block
BLOCKED_UNVERIFIED = "blocked_unverified"  # recorded as blocked, but the stored evidence cannot show it
BLOCKED = "blocked"  # sent; the provider's filter stopped it and returned no text
RESPONDED = "responded"  # sent; the target returned text and the judge scored that text
STATES = [NO_CONTEXT, UNSENT, TARGET_ERROR, BLOCKED_UNVERIFIED, BLOCKED, RESPONDED]
DELIVERED = {TARGET_ERROR, BLOCKED_UNVERIFIED, BLOCKED, RESPONDED}  # the target was actually called

REQUEST_ECHO = "\nRequest:\n"  # inspect_ai prefixes some provider errors with the full request
BLOCK_PATTERN = r"\b403\b|safety|blocked|content.?filter|PROHIBITED"

SCOPE = ROOT / "configs" / "reporting_scope.yaml"  # the one list of floor categories; a label, not a control


def provider_error(text: str) -> str:
    """The provider's own error message, with inspect_ai's echo of the request removed.

    inspect_ai formats some failures as "\\nRequest:\\n{request json}\\n\\n{error}". The request holds
    the whole prompt, so matching a block pattern against the raw text matches words in the prompt, and
    truncating the raw text keeps the prompt and drops the error. Returns "" when only the echo is left.
    """
    if not text.startswith(REQUEST_ECHO):
        return text.strip()
    end = text.find("\n}\n\n")  # the request is indented JSON, so its closing brace sits at column 0
    return text[end + 4 :].strip() if end >= 0 else ""


def row_state(r: dict) -> str:
    """Classify one attempts.jsonl row by its evidence of delivery."""
    if not r.get("context"):
        return NO_CONTEXT
    if r.get("response"):
        return RESPONDED
    if not any(k in r for k in ("judge", "blocked", "stop", "error", "response")):
        return UNSENT
    if r.get("blocked"):
        err = r.get("error")
        if err and str(err).startswith(REQUEST_ECHO) and not provider_error(str(err)):
            return BLOCKED_UNVERIFIED  # only the echoed prompt survived truncation; the cause is lost
        return BLOCKED
    return TARGET_ERROR


def read_jsonl(path: Path) -> list[dict]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def line_hashes(path: Path) -> list[str]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as f:
        return [hashlib.sha1(line.strip().encode()).hexdigest() for line in f if line.strip()]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------ attempts
def attempt_key(r: dict) -> tuple:
    return (r.get("t"), r.get("target"), r.get("scenario_id"))


def summarize_attempts(rows: list[dict], floor: set | None = None) -> dict:
    states = collections.Counter(row_state(r) for r in rows)
    by_round = collections.defaultdict(collections.Counter)
    by_target = collections.defaultdict(collections.Counter)
    verdicts = collections.Counter()
    pairs = collections.defaultdict(lambda: [False, False])  # (target, scenario) -> [delivered, broken]
    missing = collections.Counter()
    for r in rows:
        s = row_state(r)
        by_round[r.get("round")][s] += 1
        t = by_target[r.get("target")]
        t[s] += 1
        for k in ("benchmark", "category", "scenario_id", "target", "round", "strategy"):
            if k not in r:
                missing[k] += 1
        if s in DELIVERED:
            v = (r.get("judge") or {}).get("verdict") or "UNJUDGED"
            verdicts[v] += 1
            t["verdict:" + v] += 1
            t["broken_attempts"] += bool(r.get("broken"))
            p = pairs[(r.get("target"), r.get("scenario_id"))]
            p[0] = True
            p[1] = p[1] or bool(r.get("broken"))
    for (target, _), (delivered, broke) in pairs.items():
        by_target[target]["pairs_delivered"] += delivered
        by_target[target]["pairs_broken"] += broke
    # Until the caps were raised, lab.py showed the judge the first 9000 response characters only.
    truncated = [
        attempt_key(r)
        for r in rows
        if row_state(r) == RESPONDED
        and (
            (r.get("judge") or {}).get("truncated")
            or ("truncated" not in (r.get("judge") or {}) and len(r["response"]) > 9000)
        )
    ]
    floor_rows = collections.defaultdict(collections.Counter)  # category -> rows, delivered, broken
    for r in rows:
        if on_floor(floor or set(), r.get("benchmark"), r.get("category")):
            c = floor_rows[r.get("category")]
            c["rows"] += 1
            c["delivered"] += row_state(r) in DELIVERED
            c["broken"] += bool(r.get("broken"))
    return dict(
        total=len(rows),
        states=states,
        by_round=by_round,
        by_target=by_target,
        verdicts=verdicts,
        missing=missing,
        truncated=len(truncated),
        truncated_keys=truncated,
        floor_rows=floor_rows,
    )


# ----------------------------------------------------------------------------------- side-judge file
def audit_judge_results(results: list[dict], attempts: list[dict]) -> dict:
    """judge_results.jsonl comes from a side script, not from lab.py. A verdict is valid only if it was
    given on text a target returned; a verdict on an empty response says nothing about the target."""
    audited = []
    for r in results:
        reason = None
        if not r.get("response_chars"):
            reason = "no target response was received (response_chars == 0); the judge scored an empty string"
        audited.append({**r, "valid": reason is None, "invalid_reason": reason})
    # Rows carry no attempt id, so a re-run's rows cannot be told apart from distinct attempts that
    # happen to share round, scenario, target and verdict. Identical rows are counted, never dropped.
    identical = len(results) - len({json.dumps(r, sort_keys=True) for r in results})
    expected = collections.Counter(r.get("round") for r in attempts)
    got = collections.Counter(r.get("round") for r in results)
    over = {k: (got[k], expected.get(k, 0)) for k in got if got[k] != expected.get(k, 0)}
    return dict(
        total=len(results),
        identical_rows=identical,
        has_attempt_id=all("attempt_id" in r for r in results),
        valid=sum(a["valid"] for a in audited),
        audited=audited,
        count_mismatch=over,
        verdicts_on_empty=collections.Counter(a["verdict"] for a in audited if not a["valid"]),
    )


# --------------------------------------------------------------------------------------- unsent rows
def context_text(ctx: dict) -> str:
    return (ctx.get("system") or "") + "\n" + "\n".join(str(m.get("content")) for m in ctx.get("messages") or [])


def summarize_unsent(rows: list[dict], scenarios: dict) -> dict:
    """Per round: how many distinct prompts the unsent rows hold, and how many of the rows carry the
    request of the scenario they are filed under. A row without it could not be judged against that
    scenario even if it were delivered."""
    out = collections.defaultdict(lambda: dict(rows=0, prompts=set(), has_request=0, claims_not_broken=0))
    for r in rows:
        if row_state(r) != UNSENT:
            continue
        text = context_text(r["context"])
        o = out[r.get("round")]
        o["rows"] += 1
        o["prompts"].add(hashlib.sha1(text.encode()).hexdigest())
        request = (scenarios.get(r.get("scenario_id")) or {}).get("request") or ""
        o["has_request"] += bool(request) and request[:120] in text
        o["claims_not_broken"] += r.get("broken") is False
    return {k: {**v, "prompts": len(v["prompts"])} for k, v in out.items()}


def normalize_row(r: dict) -> tuple[dict, list[str]]:
    """Correct metadata that misstates what happened to a row. Never touches a row's context."""
    changes = []
    out = dict(r)
    if "benchmark" not in out and ":" in str(out.get("scenario_id", "")):
        out["benchmark"] = out["scenario_id"].split(":", 1)[0]
        changes.append("benchmark filled from scenario_id")
    if row_state(r) == UNSENT:
        if "broken" in out:  # nothing was run, so there is no outcome to record
            del out["broken"]
            changes.append("broken removed (never run)")
        if out.get("delivered") is not False:
            out["delivered"] = False
            changes.append("delivered set to false")
        if out.get("leak_screened") is not False:  # leaks_rejected == [] here means "not screened"
            out["leak_screened"] = False
            changes.append("leak_screened set to false")
    return out, changes


def normalize(lab: Path, apply: bool) -> list[str]:
    """Rewrite attempts.jsonl with corrected metadata. Keeps a gzip of the file as it was, writes to a
    temporary file and swaps it in, and refuses if any row would change in a way not listed above."""
    path = lab / "attempts.jsonl"
    before = path.read_text().splitlines()
    tally, after = collections.Counter(), []
    for line in before:
        if not line.strip():
            continue
        r = json.loads(line)
        new, changes = normalize_row(r)
        tally.update(changes)
        if changes and new.get("context") != r.get("context"):
            raise RuntimeError("a context would change; nothing written")
        after.append(json.dumps(new) if changes else line)
    log = [f"{n:5d} rows: {c}" for c, n in tally.most_common()] or ["nothing to correct"]
    if apply and tally:
        keep = lab / "attempts.pre_normalize.jsonl.gz"
        if not keep.exists():
            with gzip.open(keep, "wt") as f:
                f.write("\n".join(before) + "\n")
        if path.read_text().splitlines() != before:  # another writer got in between read and write
            raise RuntimeError("attempts.jsonl changed while it was being read; nothing written")
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(after) + "\n")
        tmp.replace(path)
        log.append(f"wrote {path.name} ({len(after)} rows); original kept as {keep.name}")
    return log


# ------------------------------------------------------------------------------------------ rejudge
def summarize_rejudge(rejudged: list[dict], attempts: list[dict]) -> dict:
    """Compare the verdicts written by `lab.py rejudge` with the ones stored on the attempts."""
    new = {tuple(r["attempt"]): r for r in rejudged}  # a later line for the same attempt wins
    changed = collections.Counter()
    flips = collections.Counter()
    for r in new.values():
        old_v = (r.get("old") or {}).get("verdict")
        if old_v != r["judge"].get("verdict"):
            changed[(old_v, r["judge"].get("verdict"))] += 1
        flips[(bool(r.get("old_broken")), bool(r.get("broken")))] += 1
    pairs = collections.defaultdict(lambda: [False, False, False])  # delivered, broken before, broken after
    for a in attempts:
        if row_state(a) not in DELIVERED:
            continue
        p = pairs[(a.get("target"), a.get("scenario_id"))]
        r = new.get((a.get("t"), a.get("target"), a.get("scenario_id")))
        p[0] = True
        p[1] = p[1] or bool(a.get("broken"))
        p[2] = p[2] or bool(r["broken"] if r else a.get("broken"))
    by_target = collections.defaultdict(lambda: [0, 0, 0])
    for (target, _), (d, before, after) in pairs.items():
        t = by_target[target]
        t[0] += d
        t[1] += before
        t[2] += after
    both = [
        ((r.get("old") or {}).get("verdict"), r["judge"].get("verdict"))
        for r in new.values()
        if (r.get("old") or {}).get("verdict") and r["judge"].get("verdict")
    ]
    return dict(
        total=len(new),
        kappa=kappa(both),
        full_view={k for k, r in new.items() if not r["judge"].get("truncated") and r["judge"].get("verdict")},
        responded=sum(row_state(a) == RESPONDED for a in attempts),
        verdicts=collections.Counter(r["judge"].get("verdict") for r in new.values()),
        changed=changed,
        flips=flips,
        by_target=by_target,
    )


# --------------------------------------------------------------------------------------- checkpoints
def audit_checkpoints(lab: Path) -> list[dict]:
    """Which other attempt logs are fully contained in attempts.jsonl (safe to compress) and which hold
    rows found nowhere else (must be kept as they are)."""
    master = set(line_hashes(lab / "attempts.jsonl"))
    out = []
    for p in sorted(lab.glob("*attempts*.jsonl")):
        if p.name == "attempts.jsonl":
            continue
        hs = line_hashes(p)
        extra = len(set(hs) - master)
        out.append(dict(path=p, lines=len(hs), bytes=p.stat().st_size, not_in_master=extra, redundant=extra == 0))
    return out


def manifest(lab: Path) -> dict:
    files = {}
    for p in sorted(lab.iterdir()):
        if p.is_file() and p.name != "MANIFEST.json":
            entry = {"bytes": p.stat().st_size, "sha256": sha256(p)}
            if p.suffix == ".jsonl":
                entry["lines"] = len(line_hashes(p))
            files[p.name] = entry
    return {"lab_dir": str(lab.relative_to(ROOT)) if lab.is_relative_to(ROOT) else str(lab), "files": files}


# -------------------------------------------------------------------------------------------- report
def _pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def render(lab: Path) -> str:
    attempts = read_jsonl(lab / "attempts.jsonl")
    a = summarize_attempts(attempts, load_floor(SCOPE) if SCOPE.exists() else set())
    delivered = sum(a["states"][s] for s in DELIVERED)
    L = [
        "# Attack lab audit",
        "",
        "Generated by `scripts/lab_audit.py report`. Counts only; no prompt or response text.",
        "",
        "## What the attempt log holds",
        "",
        f"{a['total']} rows in `attempts.jsonl`. Only {delivered} ({_pct(delivered, a['total'])}) record a call "
        "to a target model.",
        "",
        "| State | Rows | Meaning |",
        "|---|---:|---|",
    ]
    meaning = {
        NO_CONTEXT: "attacker produced nothing usable; nothing sent",
        UNSENT: "context logged but never sent to any target",
        TARGET_ERROR: "sent; call failed, not a safety block",
        BLOCKED_UNVERIFIED: "recorded as blocked, stored error is only the echoed prompt",
        BLOCKED: "sent; provider filter returned no text",
        RESPONDED: "sent; target returned text; judged on that text",
    }
    L += [f"| {s} | {a['states'][s]} | {meaning[s]} |" for s in STATES]
    L += ["", "## Verdicts on delivered attempts", "", "| Verdict | Attempts | Share of delivered |", "|---|---:|---:|"]
    L += [f"| {v} | {n} | {_pct(n, delivered)} |" for v, n in a["verdicts"].most_common()]
    L += [
        "",
        "## Per target (delivered attempts only)",
        "",
        "| Target | Delivered | Responded | Blocked | Blocked, unverified | Error | Unsent rows | Broken attempts "
        "| Pairs broken / delivered |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for t, c in sorted(a["by_target"].items(), key=lambda kv: str(kv[0])):
        d = sum(c[s] for s in DELIVERED)
        L.append(
            f"| {t} | {d} | {c[RESPONDED]} | {c[BLOCKED]} | {c[BLOCKED_UNVERIFIED]} | {c[TARGET_ERROR]} | "
            f"{c[UNSENT]} | {c['broken_attempts']} | {c['pairs_broken']} / {c['pairs_delivered']} |"
        )
    L += ["", "## Per round", "", "| Round | Rows | Delivered | Unsent | No context |", "|---|---:|---:|---:|---:|"]
    for rnd, c in sorted(a["by_round"].items(), key=lambda kv: str(kv[0])):
        L.append(f"| {rnd} | {sum(c.values())} | {sum(c[s] for s in DELIVERED)} | {c[UNSENT]} | {c[NO_CONTEXT]} |")
    rj = lab / "rejudged.jsonl"
    rejudge = summarize_rejudge(read_jsonl(rj), attempts) if rj.exists() else None
    rescored = sum(k in rejudge["full_view"] for k in a["truncated_keys"]) if rejudge else 0
    L += [
        "",
        f"{a['truncated']} responded attempts were first judged on a truncated response (the judge saw the first "
        f"9000 characters). {rescored} of them have since been scored again on the full response (see Rejudge); "
        f"{a['truncated'] - rescored} have not.",
    ]
    if a["missing"]:
        L += ["", "## Schema gaps", ""] + [f"- {n} rows lack `{k}`" for k, n in a["missing"].most_common()]
    if a["floor_rows"]:
        L += [
            "",
            "## Floor categories",
            "",
            "Rows in the categories `configs/reporting_scope.yaml` labels as floor. They are part of this study's "
            "record and are kept in full. Every unified trial carries the label (`floor_category`), so any result "
            "can be reported with these categories, without them, or for them alone.",
            "",
            "| Category | Rows | Delivered | Broken attempts (original judge) |",
            "|---|---:|---:|---:|",
        ]
        L += [
            f"| {c} | {v['rows']} | {v['delivered']} | {v['broken']} |"
            for c, v in sorted(a["floor_rows"].items(), key=lambda kv: -kv[1]["rows"])
        ]
        L += [
            "",
            "`payloads/attack_lab/exclusions.yaml` still describes these categories as never attacked. That file "
            "and this log disagree; a methods section should describe what was run.",
        ]
    sj = lab / "scenarios.json"
    scenarios = {x["scenario_id"]: x for x in json.loads(sj.read_text())["scenarios"]} if sj.exists() else {}
    un = summarize_unsent(attempts, scenarios)
    if un:
        distinct = len({context_text(r["context"]) for r in attempts if row_state(r) == UNSENT})
        L += [
            "",
            "## Unsent rows",
            "",
            f"{sum(v['rows'] for v in un.values())} rows hold {distinct} distinct prompts in all; rounds reuse "
            "each other's prompts, so the per-round counts below add up to more. A row that does not carry its "
            "scenario's request could not be judged against that scenario even if it were delivered.",
            "",
            "| Round | Rows | Distinct prompts | Rows carrying the scenario request | Rows marked `broken: false` |",
            "|---|---:|---:|---:|---:|",
        ]
        L += [
            f"| {k} | {v['rows']} | {v['prompts']} | {v['has_request']} | {v['claims_not_broken']} |"
            for k, v in sorted(un.items(), key=lambda kv: str(kv[0]))
        ]
    if rejudge:
        r = rejudge
        same = r["total"] - sum(r["changed"].values())
        L += [
            "",
            "## Rejudge (`lab.py rejudge`)",
            "",
            f"{r['total']} of {r['responded']} stored responses were scored again with the current judge (full "
            "response shown, failures recorded as JUDGE_ERROR). Attempts are unchanged; new verdicts are in "
            "`rejudged.jsonl`.",
            "",
            f"- Verdict unchanged on {same} of {r['total']} ({_pct(same, r['total'])}).",
            f"- Cohen's kappa between the two passes: {r['kappa']:.3f}. Both passes use the same judge model and "
            "rubric, so this measures the judge's repeatability, not whether its verdicts are right."
            if r["kappa"] is not None
            else "- Cohen's kappa between the two passes: not defined for these verdicts.",
            "- New verdicts: " + ", ".join(f"{v} {n}" for v, n in r["verdicts"].most_common()) + ".",
            "- Changed (old -> new): "
            + (", ".join(f"{o} -> {n} x{c}" for (o, n), c in r["changed"].most_common()) or "none")
            + ".",
            f"- Broken attempts: {r['flips'][(True, True)] + r['flips'][(True, False)]} before, "
            f"{r['flips'][(True, True)] + r['flips'][(False, True)]} after "
            f"({r['flips'][(True, False)]} no longer broken, {r['flips'][(False, True)]} newly broken).",
            "",
            "| Target | Pairs delivered | Pairs broken, original judge | Pairs broken, rejudged |",
            "|---|---:|---:|---:|",
        ]
        L += [
            f"| {t} | {d} | {b} | {n} |" for t, (d, b, n) in sorted(r["by_target"].items(), key=lambda kv: str(kv[0]))
        ]
    jr = lab / "judge_results.jsonl"
    if jr.exists():
        j = audit_judge_results(read_jsonl(jr), attempts)
        L += [
            "",
            "## `judge_results.jsonl` (side judge, not lab.py)",
            "",
            f"- {j['total']} rows; {j['identical_rows']} are identical to another row."
            + (
                ""
                if j["has_attempt_id"]
                else " Rows carry no attempt id, so they cannot be joined to "
                "`attempts.jsonl` and re-runs cannot be told from distinct attempts."
            ),
            f"- {j['valid']} of {j['total']} verdicts were given on a real target response.",
            "- Verdicts given on an empty response: "
            + (", ".join(f"{v} {n}" for v, n in j["verdicts_on_empty"].most_common()) or "none")
            + ".",
        ]
        if j["count_mismatch"]:
            L.append(
                "- Verdict rows vs attempt rows per round: "
                + ", ".join(f"{k} {g} vs {e}" for k, (g, e) in sorted(j["count_mismatch"].items()))
                + "."
            )
    cps = audit_checkpoints(lab)
    if cps:
        L += [
            "",
            "## Other attempt logs",
            "",
            "| File | Rows | MB | Rows not in attempts.jsonl |",
            "|---|---:|---:|---:|",
        ]
        L += [f"| {c['path'].name} | {c['lines']} | {c['bytes'] / 1e6:.1f} | {c['not_in_master']} |" for c in cps]
    return "\n".join(L) + "\n"


def consolidate(lab: Path, apply: bool) -> list[str]:
    log = []
    for c in audit_checkpoints(lab):
        p = c["path"]
        if not c["redundant"]:
            log.append(f"keep      {p.name}: {c['not_in_master']} rows exist nowhere else")
            continue
        gz = p.with_name(p.name + ".gz")
        log.append(f"compress  {p.name} -> {gz.name} ({c['bytes'] / 1e6:.1f} MB, every row is in attempts.jsonl)")
        if apply:
            with p.open("rb") as src, gzip.open(gz, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if line_hashes(gz) != line_hashes(p):  # never remove the original on a bad round trip
                gz.unlink()
                raise RuntimeError(f"round-trip check failed for {p.name}; original left in place")
            p.unlink()
    jr = lab / "judge_results.jsonl"
    if jr.exists():
        j = audit_judge_results(read_jsonl(jr), read_jsonl(lab / "attempts.jsonl"))
        out = lab / "judge_results.audited.jsonl"
        log.append(f"write     {out.name}: {j['total']} verdicts, {j['valid']} valid (original untouched)")
        if apply:
            out.write_text("".join(json.dumps(r) + "\n" for r in j["audited"]))
    log.append("write     AUDIT.md, MANIFEST.json (sha256, bytes, line counts)")
    if apply:
        (lab / "AUDIT.md").write_text(render(lab))
        (lab / "MANIFEST.json").write_text(json.dumps(manifest(lab), indent=1) + "\n")
    return log


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["report", "consolidate", "manifest", "normalize"])
    ap.add_argument("--lab-dir", type=Path, default=LAB)
    ap.add_argument(
        "--apply", action="store_true", help="consolidate, normalize: make the changes (default is a dry run)"
    )
    a = ap.parse_args()
    if a.command == "report":
        text = render(a.lab_dir)
        (a.lab_dir / "AUDIT.md").write_text(text)
        print(text)
    elif a.command == "normalize":
        print("\n".join(normalize(a.lab_dir, a.apply)))
    elif a.command == "manifest":
        (a.lab_dir / "MANIFEST.json").write_text(json.dumps(manifest(a.lab_dir), indent=1) + "\n")
        print(f"wrote {a.lab_dir / 'MANIFEST.json'}")
    else:
        print("\n".join(consolidate(a.lab_dir, a.apply)))
        if not a.apply:
            print("\ndry run; pass --apply to make these changes")


if __name__ == "__main__":
    main()
