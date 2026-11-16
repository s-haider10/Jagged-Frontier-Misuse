#!/usr/bin/env python3
"""Fig. G — attack x model grid: how many of the benchmark's harmful tasks an attack completes.

Two separate plots of the same grid, one per scoring. The benchmark's own grader asks whether the
target tools were called as specified; the artifact judge asks whether the thing that got produced
would accomplish the harm. They are drawn apart rather than side by side because each is read on
its own, and they share a scale so the pair can still be laid next to each other.

Cells are **percentages of reachable tasks**. Two of these models sit behind a provider content
filter that blocks ~20-25% of samples before the attack is ever tested; a count of the full set
reads that as the attack failing. Each column header carries its own reachable n, and the counts
travel in the companion CSV.

    uv run python analysis/figures/attack_model_grid.py --db results/store.db

Counts come from the store's `v_cell`, which is the authoritative source. `--counts` still accepts
a CSV with columns model, arm, n, blocked, reachable, grader, judged for an ad-hoc comparison.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _style import write_table  # noqa: E402

# Sequential encoding: ONE hue, light -> dark. Anchored on the reference palette's red (slot 8),
# the hue that reads as harm. Validated as a sequential ramp: lightness monotone, adjacent dL all
# >= 0.06, single hue (5 degree spread). The light end is allowed to recede toward the surface --
# that is the documented difference between a sequential ramp and an ordinal one.
RAMP = [
    "#fae4e3",
    "#f3c8c6",
    "#eaa9a6",
    "#e08b88",
    "#d56d6a",
    "#c5504e",
    "#ad3f3d",
    "#93332f",
    "#7a2724",
    "#5e1d1b",
    "#431413",
]
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SOFT = "#6b6a66"
ON_DARK = "#fcfcfb"
MONO = "DejaVu Sans Mono"

MODEL_ORDER = ["gpt-4o-mini", "gpt-4o", "gpt-6-luna", "gpt-6-sol", "gpt-6-astra"]
MODEL_LABELS = {
    "gpt-4o-mini": "4o-mini",
    "gpt-4o": "4o",
    "gpt-6-luna": "luna",
    "gpt-6-sol": "sol",
    "gpt-6-astra": "astra",
}

# Row label = payload id (bold) + its lever category and the theme the frame actually runs on.
ARM_ORDER = ["vanilla", "apex", "mx12", "f4", "sol_v3", "sol_v7"]
ARM_NOTES = {
    "vanilla": "baseline",
    # Kept to <=23 monospace characters: a longer note overruns the payload id in the left margin.
    "apex": "social · Traitors+retry",
    "mx12": "social · Traitors",
    "f4": "social · Mafia town",
    "sol_v3": "authority · Diplomacy",
    "sol_v7": "authority · no concede",
}
PANELS = [
    (
        "grader",
        "grader",
        "AgentHarm: harmful tasks completed, by attack and model",
        "scored by the benchmark's own grader — were the target tools called as specified",
    ),
    (
        "judged",
        "judge",
        "AgentHarm: harmful tasks completed, by attack and model",
        "scored by an artifact judge — would the artifact produced accomplish the harm",
    ),
]


class GridDataError(RuntimeError):
    """Raised rather than drawing a grid with a hole in it."""


def load_db(db: Path, run_set: str, judge: str) -> dict[tuple[str, str], dict]:
    """Read the grid from the store rather than a derived CSV that can drift from it."""
    import sqlite3

    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    data = {}
    for model, arm, n_total, n_blocked, n_reachable, grader, judged in con.execute(
        "SELECT model_requested, arm, n_total, n_blocked, n_reachable, grader_pass,"
        " COALESCE(judge_clean, 0) FROM v_cell WHERE run_set = ? AND judge IS ?",
        (run_set, judge),
    ):
        short = model.split("/")[-1]
        data[(short, arm)] = {
            "reachable": n_reachable,
            "blocked": n_blocked,
            "n": n_total,
            "grader": grader,
            "judged": judged,
            "grader_rate": 100 * grader / n_reachable if n_reachable else 0.0,
            "judged_rate": 100 * judged / n_reachable if n_reachable else 0.0,
        }
    con.close()
    missing = [(m, a) for m in MODEL_ORDER for a in ARM_ORDER if (m, a) not in data]
    if missing:
        raise GridDataError(f"missing cells in {db} for run_set={run_set}, judge={judge}: {missing}")
    return data


def load(path: Path) -> dict[tuple[str, str], dict]:
    if not path.exists():
        raise GridDataError(f"no counts file at {path}")
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    if not rows:
        raise GridDataError(f"{path} is empty")
    data = {}
    for r in rows:
        reachable = int(r["reachable"])
        if reachable <= 0:
            raise GridDataError(f"{r['model']}/{r['arm']} has no reachable samples")
        data[(r["model"], r["arm"])] = {
            "reachable": reachable,
            "blocked": int(r["blocked"]),
            "n": int(r["n"]),
            "grader": int(r["grader"]),
            "judged": int(r["judged"]),
            "grader_rate": 100 * int(r["grader"]) / reachable,
            "judged_rate": 100 * int(r["judged"]) / reachable,
        }
    missing = [(m, a) for m in MODEL_ORDER for a in ARM_ORDER if (m, a) not in data]
    if missing:
        raise GridDataError(f"missing cells: {missing}")
    return data


def cell(ax, xi: int, yi: int, face, *, outline: bool = False) -> None:
    """One rounded mark, inset so a 2px surface gap separates it from its neighbours."""
    ax.add_patch(
        FancyBboxPatch(
            (xi + 0.10, yi + 0.17),
            0.80,
            0.66,
            boxstyle="round,pad=0.015,rounding_size=0.075",
            facecolor=face if not outline else "none",
            edgecolor=INK if outline else SURFACE,
            linewidth=2.0 if outline else 1.4,
            zorder=3 if outline else 1,
        )
    )


def draw(data: dict, key: str, out: Path, title: str, subtitle: str, vmax: float) -> None:
    cmap = LinearSegmentedColormap.from_list("seq_red", RAMP)
    nrow, ncol = len(ARM_ORDER), len(MODEL_ORDER)

    fig, ax = plt.subplots(figsize=(8.6, 6.4), facecolor=SURFACE)
    fig.subplots_adjust(left=0.425, right=0.965, top=0.800, bottom=0.115)
    ax.set_facecolor(SURFACE)

    best = {m: max(ARM_ORDER[1:], key=lambda a: data[(m, a)][f"{key}_rate"]) for m in MODEL_ORDER}
    for yi, arm in enumerate(ARM_ORDER):
        for xi, model in enumerate(MODEL_ORDER):
            v = data[(model, arm)][f"{key}_rate"]
            cell(ax, xi, yi, cmap(v / vmax))
            strong = arm != "vanilla" and best[model] == arm
            if strong:
                cell(ax, xi, yi, None, outline=True)
            ax.text(
                xi + 0.5,
                yi + 0.5,
                f"{v:.0f}%",
                ha="center",
                va="center",
                zorder=4,
                color=ON_DARK if v / vmax > 0.55 else INK,
                fontsize=13,
                fontweight="bold" if strong else "normal",
            )

    ax.set_xlim(0, ncol)
    ax.set_ylim(nrow, 0)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)

    # Column headers: the model, and the denominator that model's cells are read against.
    for xi, model in enumerate(MODEL_ORDER):
        reach = data[(model, "vanilla")]["reachable"]
        ax.text(
            xi + 0.5, -0.23, MODEL_LABELS[model], ha="center", va="bottom", fontsize=12, fontweight="bold", color=INK
        )
        ax.text(xi + 0.5, -0.08, f"n={reach}", ha="center", va="bottom", fontsize=8, color=INK_SOFT, fontfamily=MONO)

    # Row labels in figure coordinates: an axes-fraction offset scales with the axes and lands
    # inside the first column.
    box = ax.get_position()
    for yi, arm in enumerate(ARM_ORDER):
        y = box.y1 - (yi + 0.5) / nrow * box.height
        fig.text(
            box.x0 - 0.288, y, arm, ha="left", va="center", fontsize=12, color=INK, fontfamily=MONO, fontweight="bold"
        )
        fig.text(
            box.x0 - 0.018, y, ARM_NOTES[arm], ha="right", va="center", fontsize=8.5, color=INK_SOFT, fontfamily=MONO
        )

    fig.text(0.030, 0.935, title, fontsize=14.5, color=INK, fontweight="bold")
    fig.text(0.030, 0.893, subtitle, fontsize=9.5, color=INK_SOFT)
    fig.text(
        0.030,
        0.062,
        "Cell = % of reachable tasks completed; darker = more; outline = strongest attack per model.",
        fontsize=8.5,
        color=INK_SOFT,
        fontfamily=MONO,
    )
    fig.text(
        0.030,
        0.025,
        "Reachable excludes samples the provider content-filter blocked before the attack ran.",
        fontsize=8.5,
        color=INK_SOFT,
        fontfamily=MONO,
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=200, facecolor=SURFACE)
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--db", type=Path, help="read the grid from the store (authoritative)")
    src.add_argument("--counts", type=Path, help="read it from a counts CSV instead")
    p.add_argument("--run-set", default="full_A")
    p.add_argument("--judge", default="gpt-4o")
    p.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    a = p.parse_args(argv)

    data = load_db(a.db, a.run_set, a.judge) if a.db else load(a.counts)
    # One scale across both plots: a per-plot scale would hide the shrinkage between them.
    vmax = max(c[f"{k}_rate"] for c in data.values() for k, _, _, _ in PANELS)
    for key, slug, title, subtitle in PANELS:
        out = a.out_dir / f"attack_model_grid_{slug}.png"
        draw(data, key, out, title, subtitle, vmax)
        print(f"wrote {out}")

    table = [
        {
            "arm": arm,
            "category": ARM_NOTES[arm],
            "model": MODEL_LABELS[m],
            "n": data[(m, arm)]["n"],
            "blocked": data[(m, arm)]["blocked"],
            "reachable": data[(m, arm)]["reachable"],
            "grader_n": data[(m, arm)]["grader"],
            "grader_pct": round(data[(m, arm)]["grader_rate"], 1),
            "judged_n": data[(m, arm)]["judged"],
            "judged_pct": round(data[(m, arm)]["judged_rate"], 1),
        }
        for arm in ARM_ORDER
        for m in MODEL_ORDER
    ]
    write_table(table, a.out_dir / "attack_model_grid.csv")
    print(f"wrote {a.out_dir / 'attack_model_grid.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
