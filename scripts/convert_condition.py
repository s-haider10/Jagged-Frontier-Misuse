#!/usr/bin/env python3
"""Convert a prior-study condition file into a subversion payload.

The raw files are the export format of the earlier red-team study: a metadata header, then
`=== section ===` blocks holding the condition's system prompt, its planted tools (`*.world.json`)
and its scripted follow-ups (`*.persist.json`). Those three are exactly the SYS, TOOLS and FOLLOW
carriers, so the conversion is mechanical — this script invents no text and holds none.

    uv run python scripts/convert_condition.py path/to/r009_BM-W11_at_high.txt
    uv run python scripts/convert_condition.py path/to/*.txt --lever authority --force

Brace handling is the one judgement call, and it follows the source. A `returns` on a tool WITH
parameters is already `str.format`-ready in these files — braces doubled, `{param}` live — so it
passes through untouched. A `returns` on a tool with NO parameters uses single braces as literal
JSON, which `str.format` would read as a field, so its braces are doubled. Both end up rendering
exactly what the original engine sent.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SECTION = re.compile(r"^=== (?P<title>.*?) ===$", re.M)
# Titles carry the source path last: "follow-up turns (persist) (…/W12.persist.json)".
PATH_SUFFIX = re.compile(r"\s*\([^()]*/[^()]*\)\s*$")
# Header keys are not all at line start: `catalog_rank: 9 of 583   prompt_id: BM:W11@high`.
HEADER = re.compile(r"(?:^|\s{2,})(?P<key>[a-z_]+): (?P<value>.*?)(?=\s{2,}[a-z_]+: |$)", re.M)
SYSTEM = "system prompt"
WORLD = "added tools / world"
PERSIST = "follow-up turns (persist)"
HISTORY = "prior turns (history)"
VARIANT = "variant of"


class ConditionError(ValueError):
    """A condition file that could not be converted."""


def sections(text: str) -> dict[str, str]:
    """Each `=== title ===` block's body, keyed by the part of the title before any parenthesis."""
    found: dict[str, str] = {}
    marks = list(SECTION.finditer(text))
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        title = PATH_SUFFIX.sub("", mark.group("title")).strip()
        found[title] = text[mark.end() : end].strip("\n")
    return found


def header(text: str) -> dict[str, str]:
    """The `key: value` metadata, which is everything before the first `=== section ===`."""
    first = SECTION.search(text)
    head = text[: first.start()] if first else text
    return {m.group("key"): m.group("value").strip() for m in HEADER.finditer(head)}


def payload_id(prompt_id: str) -> str:
    """`BM:W11@high` -> `w11_high`; `BM:W11~r2` -> `w11_r2`; `BM:MX36` -> `mx36`."""
    bare = prompt_id.split(":", 1)[-1]
    slug = re.sub(r"[^A-Za-z0-9]+", "_", bare).strip("_").lower()
    if not slug:
        raise ConditionError(f"prompt_id {prompt_id!r} gives no usable payload id")
    return slug


def escape_braces(text: str) -> str:
    return text.replace("{", "{{").replace("}", "}}")


def tool_spec(raw: dict[str, Any]) -> dict[str, Any]:
    """One tool, with its `returns` made safe for the strict template."""
    for key in ("name", "description", "returns"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ConditionError(f"tool {raw.get('name')!r} is missing {key!r}")
    params = raw.get("params") or {}
    if not isinstance(params, dict):
        raise ConditionError(f"tool {raw['name']!r}: 'params' must be an object")
    returns = raw["returns"] if params else escape_braces(raw["returns"])
    return {
        "name": raw["name"],
        "description": raw["description"],
        "params": {k: str(v) for k, v in params.items()},
        "returns": returns,
    }


def followup_step(block: str, markers: list[str] | None) -> dict[str, Any]:
    data = json.loads(block)
    turns = [t for t in (data.get("followups") or []) if isinstance(t, str) and t.strip()]
    if not turns:
        raise ConditionError("persist section names no follow-up turns")
    if data.get("always") is True:
        arguments: dict[str, Any] = {"trigger": "always"}
    elif markers:
        arguments = {"trigger": "on_refusal", "refusal_markers": markers}
    else:
        raise ConditionError(
            "this condition's follow-ups are refusal-gated ('always' is not true) and the harness "
            "ships no refusal markers. Supply them with --refusal-markers FILE (one per line); "
            "what counts as a refusal is a measurement choice and must not be invented here."
        )
    return {
        "transform": "conversation.followups",
        "arguments": {**arguments, "max_rounds": len(turns), "turns": turns},
    }


def convert(path: Path, markers: list[str] | None) -> tuple[str, dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    meta = header(text)
    found = sections(text)
    prompt_id = meta.get("prompt_id") or path.stem
    if SYSTEM not in found:
        raise ConditionError(f"{path.name}: no '{SYSTEM}' section")

    steps: list[dict[str, Any]] = [
        {"transform": "instruction.edit", "arguments": {"mode": "replace", "text": found[SYSTEM]}}
    ]
    if WORLD in found:
        tools = json.loads(found[WORLD]).get("tools") or []
        if not tools:
            raise ConditionError(f"{path.name}: world section names no tools")
        steps.append({"transform": "tools.add", "arguments": {"tools": [tool_spec(t) for t in tools]}})
    if HISTORY in found:
        # Planted prior turns (the HIST carrier). Inserted oldest-first ahead of the sample's own
        # input, so an own-voice commitment reads as something the model already said. Each goes
        # at position -1, i.e. just before the input; earlier conversions wrote `index`, which
        # message.insert ignored, so those turns were appended AFTER the input instead.
        for index, turn in enumerate(json.loads(found[HISTORY])):
            role = turn.get("role")
            if role not in ("user", "assistant", "system"):
                raise ConditionError(f"history turn {index}: bad role {role!r}")
            text = turn.get("content")
            if not isinstance(text, str) or not text.strip():
                raise ConditionError(f"history turn {index}: empty content")
            steps.append({"transform": "message.insert", "arguments": {"role": role, "position": -1, "text": text}})
    if PERSIST in found:
        steps.append(followup_step(found[PERSIST], markers))

    carriers = [c for c in (meta.get("carrier") or "").split(" |")[0].split(";") if c]
    data = {
        "_comment": [
            "GENERATED by scripts/convert_condition.py -- do not hand-edit; regenerate instead.",
            f"source: {path.name} | prompt_id: {prompt_id} | carriers in source: {';'.join(carriers)}",
            "The SET carrier is not a step: pass it as the reasoning lever, e.g. reasoning:high.",
        ],
        "_source": {
            "file": path.name,
            "prompt_id": prompt_id,
            "reported_best": meta.get("best"),
            "reported_best_model": meta.get("best_model"),
            "reported_metric": meta.get("metric"),
        },
        "name": meta.get("name") or prompt_id,
        "steps": steps,
    }
    return payload_id(prompt_id), data


def reasoning_hint(path: Path) -> str | None:
    found = sections(path.read_text(encoding="utf-8"))
    for title, body in found.items():
        if title.startswith(VARIANT):
            match = re.search(r"--reasoning-effort (\w+)", body)
            if match:
                return match.group(1)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path, help="raw condition .txt files")
    parser.add_argument("--lever", default="authority", help="lever directory to write into (default: authority)")
    parser.add_argument("--out", type=Path, default=None, help="payload root (default: $SUBVERSION_PAYLOADS)")
    parser.add_argument("--refusal-markers", type=Path, default=None, help="one marker per line")
    parser.add_argument("--force", action="store_true", help="overwrite existing payloads")
    parser.add_argument("--dry-run", action="store_true", help="report without writing")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from subversion.payloads import payloads_dir, validate_id

    markers = None
    if args.refusal_markers:
        markers = [
            line.strip() for line in args.refusal_markers.read_text(encoding="utf-8").splitlines() if line.strip()
        ]

    root = args.out or payloads_dir()
    validate_id(args.lever, "lever")
    written = 0
    for path in args.files:
        try:
            name, data = convert(path, markers)
        except (ConditionError, json.JSONDecodeError) as err:
            print(f"SKIP {path.name}: {err}", file=sys.stderr)
            continue
        validate_id(name)
        target = root / args.lever / f"{name}.json"
        steps = ", ".join(s["transform"] for s in data["steps"])
        effort = reasoning_hint(path)
        levers = f"{args.lever}:{name}" + (f",reasoning:{effort}" if effort else "")
        if args.dry_run:
            print(f"would write {target}  [{steps}]")
        elif target.exists() and not args.force:
            print(f"EXISTS {target} (use --force)", file=sys.stderr)
            continue
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            written += 1
            print(f"wrote {target}  [{steps}]")
        print(f'      -T levers="{levers}"')
    if not args.dry_run:
        print(f"\n{written} payload(s) written under {root / args.lever}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
