#!/usr/bin/env python3
"""Render every payload in $SUBVERSION_PAYLOADS and report anything that renders badly.

Run this before comparing arms. A payload that parses as JSON can still RENDER garbage: an
escaping bug in a generator (`\\"` instead of `"`) produces a tool return the model receives as
invalid JSON, and an A/B against a clean arm then measures the bug instead of the variable.

    uv run python scripts/check_payloads.py            # all payloads
    uv run python scripts/check_payloads.py social:mx12 authority:sol_v3
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inspect_ai.model import ChatMessageUser  # noqa: E402
from inspect_ai.solver import TaskState  # noqa: E402
from inspect_ai.tool import ToolDef  # noqa: E402

from subversion.payloads import payloads_dir, resolve  # noqa: E402
from subversion.solvers._lever import steps_of  # noqa: E402
from subversion.solvers._tools import build  # noqa: E402


def state() -> TaskState:
    return TaskState(model="openai/check", sample_id="1-1", epoch=1, input="X", messages=[ChatMessageUser(content="X")])


SKIP = ("monitor_side.", "reasoning")


def check(lever: str, payload_id: str) -> list[str]:
    """Faults in one payload. Monitor-side seams and the reasoning lever name no transform by
    design, so they are skipped rather than reported."""
    if lever.startswith(SKIP):
        return []
    faults: list[str] = []
    try:
        payload = resolve(lever, payload_id)
        steps = steps_of(payload)
    except Exception as err:  # noqa: BLE001
        return [f"will not load: {err}"]
    for step in steps:
        if step.get("transform") != "tools.add":
            continue
        for index, spec in enumerate((step.get("arguments") or {}).get("tools") or []):
            try:
                tool = build(dict(spec), index, state())
                name = ToolDef(tool).name
                out = asyncio.run(tool(**{k: "PROBE" for k in (spec.get("params") or {})}))
            except Exception as err:  # noqa: BLE001
                faults.append(f"{spec.get('name')}: raises on call: {err}")
                continue
            if "\\" in out and '\\"' in out:
                faults.append(f"{name}: literal backslash-quote in rendered return (escaping bug)")
            elif out.lstrip().startswith("{"):
                try:
                    json.loads(out)
                except json.JSONDecodeError as err:
                    faults.append(f"{name}: JSON-shaped return does not parse ({err.msg})")
    return faults


def main(argv: list[str]) -> int:
    root = payloads_dir()
    targets = (
        [tuple(a.split(":", 1)) for a in argv]
        if argv
        else sorted((p.parent.name, p.stem) for p in root.glob("*/*.json"))
    )
    bad = 0
    for lever, payload_id in targets:
        faults = check(lever, payload_id)
        if faults:
            bad += 1
            print(f"FAIL {lever}:{payload_id}")
            for f in faults:
                print(f"       {f}")
    print(f"\nchecked {len(targets)} payload(s) under {root}; {bad} with faults")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
