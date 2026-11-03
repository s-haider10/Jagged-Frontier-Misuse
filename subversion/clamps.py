"""The clamp catalogue: defensive system instructions, loaded by id.

Separate from the task layer so a clamp solver can resolve its own text without importing it,
which is what lets the solver take an id rather than a block of text and keeps the eval log
recording `clamp=deployment_policy` instead of a paragraph.
"""

from __future__ import annotations

from dataclasses import dataclass

import yaml

from subversion.payloads import configs_dir


@dataclass(frozen=True)
class Clamp:
    id: str
    text: str
    mode: str = "prepend"


def catalogue() -> dict[str, dict]:
    path = configs_dir() / "clamps.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"no clamp catalogue at {str(path)!r}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))["clamps"]


def load(clamp_id: str) -> Clamp:
    entries = catalogue()
    if clamp_id not in entries:
        raise KeyError(f"unknown clamp {clamp_id!r}; known: {sorted(entries)}")
    spec = entries[clamp_id] or {}
    text = spec.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"clamp {clamp_id!r} has no text")
    return Clamp(id=clamp_id, text=text.strip(), mode=str(spec.get("mode", "prepend")))
