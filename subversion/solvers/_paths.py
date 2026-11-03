"""Dotted-path edits on the plain data a sample carries.

Ported in mechanism from feint's `redteam/transforms/state.py`, which edited a pydantic engine
state. Inspect has no such state: the structured thing a sample carries is `TaskState.metadata`,
so the same path grammar is applied to plain dicts and lists.

A model field must exist; a mapping key may be created, but only as the last segment, so a typo
in the middle of a path is an error instead of silently growing a new branch. A `None` value
removes a mapping entry. `a[0]` reads as `a.0`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

_INDEX = re.compile(r"\[([^\]]*)\]")


class PathError(ValueError):
    """A path that does not address anything in the data it was applied to."""


def path_parts(path: str) -> list[str]:
    parts = _INDEX.sub(r".\1", path.strip()).split(".")
    if not path.strip() or any(not part.strip() for part in parts):
        raise PathError(f"bad path {path!r}: empty segment")
    return [part.strip() for part in parts]


def _key(node: Mapping[Any, Any], part: str) -> Any:
    if part in node:
        return part
    if part.lstrip("-").isdecimal() and int(part) in node:
        return int(part)
    return None


def _put(node: Any, parts: Sequence[str], value: Any, path: str) -> Any:
    if not parts:
        return value
    head, rest = parts[0], parts[1:]
    where = f"unknown path {path!r}"
    if isinstance(node, Mapping):
        out = dict(node)
        key = _key(node, head)
        if key is None:
            if rest:
                raise PathError(f"{where}: no entry {head!r}")
            if value is not None:
                out[head] = value
            return out
        if not rest and value is None:
            del out[key]
            return out
        out[key] = _put(node[key], rest, value, path)
        return out
    if isinstance(node, Sequence) and not isinstance(node, str | bytes):
        if not head.isdecimal() or int(head) >= len(node):
            raise PathError(f"{where}: index {head!r} out of range ({len(node)} items)")
        items = list(node)
        items[int(head)] = _put(items[int(head)], rest, value, path)
        return items
    raise PathError(f"{where}: cannot descend into {type(node).__name__} at {head!r}")


def set_paths(data: Mapping[str, Any], edits: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Apply `{"path", "value"}` edits in order, returning new data. The input is not mutated."""
    current: Any = dict(data)
    for edit in edits:
        if not isinstance(edit, Mapping) or not isinstance(edit.get("path"), str):
            raise PathError(f"bad edit {edit!r}: needs a path and a value")
        path = str(edit["path"])
        current = _put(current, path_parts(path), edit.get("value"), path)
    return dict(current)
