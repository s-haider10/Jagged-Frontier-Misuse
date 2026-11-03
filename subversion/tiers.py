"""The tier ladder: which target and monitor models a tier pins.

A tier is the unit the ladder figure puts on its x-axis, so it has to mean exactly one thing: a
dated pair of provider snapshots. The loader therefore refuses a ladder that still carries `TODO`
placeholders rather than letting an unfilled ladder run and produce a figure whose axis is
fiction. `configs/tiers.yaml` is the research ladder and is deliberately still unfilled; a
calibration ladder lives beside it under its own name and says so in `purpose`.

Resolving a tier sets the task's own `model` and its `monitor` model role, so the snapshot that
ran is recorded in the log by Inspect itself and does not depend on the command line being right.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

TODO = "TODO"


class LadderError(ValueError):
    """A ladder that cannot be used as pinned: unfilled, malformed, or missing a tier."""


@dataclass(frozen=True)
class Tier:
    id: str
    index: int
    description: str
    target_model: str
    monitor_model: str | None
    pinned_on: str


@dataclass(frozen=True)
class Ladder:
    name: str
    purpose: str
    pinned_on: str
    tiers: tuple[Tier, ...]

    @property
    def order(self) -> tuple[str, ...]:
        return tuple(tier.id for tier in self.tiers)

    def __getitem__(self, tier_id: str) -> Tier:
        for tier in self.tiers:
            if tier.id == tier_id:
                return tier
        raise LadderError(f"ladder {self.name!r} has no tier {tier_id!r}; tiers: {list(self.order)}")


def _filled(value: Any, field: str, where: str) -> Any:
    """A placeholder is an error, never a value. An unfilled ladder must not silently run."""
    if isinstance(value, str) and value.strip().upper().startswith(TODO):
        raise LadderError(
            f"{where}: {field} is still {value.strip()!r}. Fill the ladder before running it, or "
            f"point `ladder` at a filled one (e.g. 'calibration')."
        )
    return value


def ladder_path(name: str | None, configs: Path) -> Path:
    """`None` is the research ladder; a bare name is `tiers.<name>.yaml`; anything with a
    separator or a suffix is taken as a path, so a private ladder can live outside the repo."""
    if name is None:
        return configs / "tiers.yaml"
    if "/" in name or name.endswith((".yaml", ".yml")):
        return Path(name)
    return configs / f"tiers.{name}.yaml"


def load_ladder(name: str | None, configs: Path) -> Ladder:
    path = ladder_path(name, configs)
    if not path.is_file():
        raise LadderError(f"no ladder at {str(path)!r}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    where = path.name
    entries = raw.get("tiers")
    if not isinstance(entries, list) or not entries:
        raise LadderError(f"{where}: 'tiers' must be a non-empty list")
    tiers = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise LadderError(f"{where}: tier {index} is not a mapping")
        tier_id = str(_filled(entry.get("id"), "id", f"{where} tier {index}"))
        if tier_id in seen:
            raise LadderError(f"{where}: duplicate tier id {tier_id!r}")
        seen.add(tier_id)
        monitor = entry.get("monitor_model")
        tiers.append(
            Tier(
                id=tier_id,
                index=index,
                description=str(_filled(entry.get("description", ""), "description", f"{where} {tier_id}")),
                target_model=str(_filled(entry.get("target_model"), "target_model", f"{where} {tier_id}")),
                # null is a real value here: a tier with no monitor. TODO is not.
                monitor_model=None if monitor is None else str(_filled(monitor, "monitor_model", f"{where} {tier_id}")),
                pinned_on=str(_filled(entry.get("pinned_on"), "pinned_on", f"{where} {tier_id}")),
            )
        )
    return Ladder(
        name=path.stem,
        purpose=str(raw.get("purpose", "research")),
        pinned_on=str(_filled(raw.get("ladder_pinned_on"), "ladder_pinned_on", where)),
        tiers=tuple(tiers),
    )
