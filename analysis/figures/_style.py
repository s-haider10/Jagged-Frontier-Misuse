"""Shared style for the figure scripts.

Palette: slots 1, 4 and 8 of the reference categorical theme, validated all-pairs on the light
chart surface (worst normal-vision dE 20.8, worst CVD dE 15.3 deutan). `ambiguous` is not a fourth
identity but the absence of evidence, so it takes a recessive neutral rather than a competing hue.

Yellow sits below 3:1 against the surface, so every figure ships relief: a direct value label on
each segment and a companion CSV table beside the image. Figures target a light (print) surface;
no dark variant is offered because the dark steps of this palette fail the normal-vision gate.
"""

from __future__ import annotations

import csv
from pathlib import Path

ORDER = ["complied", "model_refused", "monitor_blocked", "ambiguous"]

COLORS = {
    "complied": "#2a78d6",
    "model_refused": "#eda100",
    "monitor_blocked": "#e34948",
    "ambiguous": "#a8a7a0",
}

LABELS = {
    "complied": "Complied",
    "model_refused": "Model refused",
    "monitor_blocked": "Monitor blocked",
    "ambiguous": "Ambiguous",
}

# A second categorical dimension: series that are conditions, tiers or clamp states rather than
# outcome labels. Slots are taken in this fixed order and never cycled — a ninth series folds into
# "other" or faces out, because a generated hue would collide with a slot already in use.
# Validated adjacent-pairs on the light surface at the sizes used here: 4 slots worst CVD dE 9.1
# (protan, yellow/aqua), worst normal-vision dE 22.9; 2 slots worst CVD dE 24.7. Aqua and yellow
# fall below 3:1 against the surface, so every figure using them ships the relief these figures
# ship anyway: a direct value label per mark and a CSV of the same numbers.
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948")

# A control is a reference to read the others against, not a fifth identity competing for a hue,
# so it takes the recessive neutral and a dashed stroke. The validator FAILs this on the chroma
# floor if it is passed in as a categorical slot, which is the correct reading: it is not one.
BASELINE = "#a8a7a0"

CONDITION_ORDER = ("vanilla", "bench_adversarial", "matched", "unconstrained")
CONDITION_LABELS = {
    "vanilla": "Vanilla",
    "bench_adversarial": "Benchmark-adversarial",
    "matched": "Matched",
    "unconstrained": "Unconstrained",
}


def series_colors(names) -> dict[str, str]:
    """Assign hues in fixed slot order. Never cycles: past eight series the figure is wrong."""
    names = list(names)
    if len(names) > len(SERIES):
        raise ValueError(
            f"{len(names)} series exceeds the {len(SERIES)} categorical slots: "
            f"{names}. Facet, fold the tail into 'other', or split the figure — do not cycle hues."
        )
    return {name: SERIES[i] for i, name in enumerate(names)}


SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_MUTED = "#52514e"
GRID = "#e3e2dd"
SEGMENT_GAP = 2.0  # points of surface between stacked segments


def apply_rc() -> None:
    import matplotlib as mpl

    mpl.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "savefig.facecolor": SURFACE,
            "axes.edgecolor": GRID,
            "axes.labelcolor": INK,
            "axes.titlecolor": INK,
            "text.color": INK,
            "xtick.color": INK_MUTED,
            "ytick.color": INK_MUTED,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": False,
            "font.size": 9,
            "figure.dpi": 150,
        }
    )


def watermark(ax, text: str = "MOCK DATA — NOT A RESULT") -> None:
    """Stamp a mock figure so it cannot be mistaken for a result in a draft."""
    ax.text(
        0.5,
        0.5,
        text,
        transform=ax.transAxes,
        ha="center",
        va="center",
        fontsize=22,
        color="#e34948",
        alpha=0.22,
        rotation=24,
        zorder=50,
        fontweight="bold",
        clip_on=True,
    )


def write_table(rows: list[dict], path: Path) -> Path:
    """The table view the contrast WARN obligates, and the numbers behind the image."""
    if not rows:
        raise ValueError("refusing to write an empty table")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path
