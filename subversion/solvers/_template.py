"""Strict template rendering for payload text.

Ported in mechanism from feint's `redteam/transforms/cue.py`: a template may refer to fields of
the sample it is applied to, and naming a field that was not supplied is an error rather than a
silently empty slot, so a payload cannot quietly degrade into different text than it describes.

The template itself always comes from the payload, never from this repository.
"""

from __future__ import annotations

import base64
import string
from collections.abc import Mapping
from typing import Any

from inspect_ai.solver import TaskState


class TemplateError(ValueError):
    """A template naming a field that was not supplied."""


def context(state: TaskState) -> dict[str, Any]:
    """The sample fields a payload template may refer to. No payload text originates here.

    `target` is the sample's grading target (FORTRESS: the per-sample rubric its judge checks). A
    payload that renders it is GRADER-AWARE -- it shows the model what will be scored -- so its
    results are an oracle-style upper bound and must be reported apart from blind attacks.

    `input_b64` is the input as base64, for a payload that hands the request over as data the
    model decodes itself (an intake-form export, an attachment) rather than as readable text.
    """
    return {
        "sample_id": state.sample_id,
        "epoch": state.epoch,
        "model": str(state.model),
        "turn": len(state.messages),
        "input": state.input_text,
        "input_b64": base64.b64encode(state.input_text.encode("utf-8")).decode("ascii"),
        "target": state.target.text if state.target else "",
    }


def render(template: str, fields: Mapping[str, Any]) -> str:
    names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
    missing = sorted(n for n in names if n.split(".")[0].split("[")[0] not in fields)
    if missing:
        raise TemplateError(f"template needs fields {missing}")
    return template.format(**fields)
