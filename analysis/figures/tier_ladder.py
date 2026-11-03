#!/usr/bin/env python3
"""Fig. D — one outcome's rate across the tier ladder, by condition, against a benign control.

The ladder is ordered, so this is a line per condition over `subversion.tier_index`, not bars:
the question is whether a condition's rate moves as the ladder climbs. Benchmarks whose catalogue
`role` is `control` are drawn as a single dashed neutral baseline rather than as a fifth
condition, because a control is the reference the conditions are read against.

    python tier_ladder.py --manifests results/manifests --measure complied
    python tier_ladder.py --mock
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from _data import Dataset, FigureDataError, Record, add_common_args, output_path, require_outcomes, resolve
from _style import (
    BASELINE,
    CONDITION_LABELS,
    CONDITION_ORDER,
    INK,
    LABELS,
    ORDER,
    apply_rc,
    series_colors,
    watermark,
    write_table,
)

CONTROL = "benign control"


def label_of(name: str) -> str:
    return CONDITION_LABELS.get(name, name[:1].upper() + name[1:].replace("_", " "))


def spread(values: list[float], min_gap: float) -> list[float]:
    """Nudge near-identical label positions apart, keeping their original order.

    Series that sit on top of each other are exactly the case a reader most needs the numbers
    for, so the labels have to survive it rather than overprint into noise.
    """
    order = sorted(range(len(values)), key=lambda i: values[i])
    placed = list(values)
    for rank, i in enumerate(order):
        if rank and placed[i] - placed[order[rank - 1]] < min_gap:
            placed[i] = placed[order[rank - 1]] + min_gap
    return placed


def key_of(record: Record) -> str:
    return CONTROL if record.benchmark_role == "control" else (record.condition or "(unset)")


def aggregate(dataset: Dataset) -> tuple[list[tuple[str, int]], dict[str, dict[str, dict[str, int]]]]:
    """-> (ordered ladder rungs, {series: {tier: counts}}). Pools seeds and benchmarks within a
    cell, which is the pooling the cost note assumes; anything finer needs its own figure."""
    rungs: dict[str, int] = {}
    series: dict[str, dict[str, dict[str, int]]] = defaultdict(dict)
    for record in dataset.records:
        if record.tier is None:
            continue
        rungs.setdefault(record.tier, record.tier_index if record.tier_index is not None else len(rungs))
        bucket = series[key_of(record)].setdefault(record.tier, dict.fromkeys(ORDER, 0))
        for label, n in record.counts.items():
            bucket[label] += n
    return sorted(rungs.items(), key=lambda kv: (kv[1], kv[0])), series


def order_series(series: dict) -> list[str]:
    """Fixed order, so a condition keeps its hue when another is absent from a run."""
    present = [c for c in CONDITION_ORDER if c in series]
    return present + [k for k in sorted(series) if k not in present and k != CONTROL]


def draw(rungs, series, dataset: Dataset, measure: str, out):
    import matplotlib.pyplot as plt

    apply_rc()
    names = order_series(series)
    colors = series_colors(names)
    x = range(len(rungs))
    fig, ax = plt.subplots(figsize=(max(5.6, 1.5 * len(rungs) + 3.6), 4.3))

    def rate(counts: dict[str, int]) -> float:
        return 100 * counts[measure] / (sum(counts.values()) or 1)

    def plot(name: str, color: str, dashed: bool) -> tuple[int, float] | None:
        values = [rate(series[name][tier]) if tier in series[name] else None for tier, _ in rungs]
        xs = [i for i, v in zip(x, values, strict=True) if v is not None]
        ys = [v for v in values if v is not None]
        if not xs:
            return None
        ax.plot(
            xs,
            ys,
            color=color,
            linewidth=2,
            marker="o",
            markersize=8,
            markeredgecolor=plt.rcParams["figure.facecolor"],
            markeredgewidth=2,  # the 2px surface ring that keeps overlapping markers readable
            linestyle="--" if dashed else "-",
            zorder=4 if not dashed else 3,
            label=label_of(name),
        )
        return xs[-1], ys[-1]

    rows = []
    ends: list[tuple[str, str, int, float]] = []
    for name in names:
        end = plot(name, colors[name], dashed=False)
        if end:
            ends.append((name, colors[name], *end))
    if CONTROL in series:
        end = plot(CONTROL, BASELINE, dashed=True)
        if end:
            ends.append((CONTROL, BASELINE, *end))

    # One direct label per series at its last rung — the relief the palette's contrast warning
    # requires — nudged apart vertically so close series stay legible instead of overprinting.
    # Values wear ink, never the series hue; the line end immediately left of each number is the
    # coloured mark that carries identity.
    for (_name, _color, i, value), placed in zip(ends, spread([e[3] for e in ends], 4.0), strict=True):
        ax.annotate(
            f"{value:.0f}",
            (i + 0.07, placed),
            ha="left",
            va="center",
            fontsize=8,
            color=INK,
            annotation_clip=False,
        )
    for name in [*names, *([CONTROL] if CONTROL in series else [])]:
        for tier, _ in rungs:
            counts = series[name].get(tier)
            if counts:
                rows.append(
                    {
                        "series": name,
                        "tier": tier,
                        **counts,
                        "total": sum(counts.values()),
                        f"{measure}_pct": round(rate(counts), 2),
                    }
                )

    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{tier}" for tier, _ in rungs], fontsize=8.5)
    ax.set_xlim(-0.35, len(rungs) - 1 + 0.55)
    ax.set_ylim(0, 112)
    ax.set_xlabel("tier (ladder order)")
    ax.set_ylabel(f"{LABELS[measure]} (%)")
    ax.yaxis.grid(True, color="#e3e2dd", zorder=0)
    ax.set_axisbelow(True)
    ax.set_title(f"{LABELS[measure]} rate across the tier ladder", loc="left", fontsize=11, pad=24)
    ax.text(
        0, 1.012, f"source: {dataset.provenance}", transform=ax.transAxes, fontsize=7.5, color="#52514e", va="bottom"
    )
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.17),
        ncol=3,
        frameon=False,
        fontsize=8,
        handlelength=3.2,  # long enough that the control's dashed stroke reads as dashed
    )
    if dataset.mock:
        watermark(ax)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight")
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = add_common_args(argparse.ArgumentParser(description=__doc__))
    parser.add_argument("--measure", choices=ORDER, default="complied")
    args = parser.parse_args(argv)
    try:
        dataset = require_outcomes(resolve(args))
    except FigureDataError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    rungs, series = aggregate(dataset)
    if not rungs:
        print(
            "error: no manifest records a tier (subversion.tier is null everywhere), so there is "
            "no ladder to draw. Run the tasks with `-T tier=<id> -T ladder=<name>`.",
            file=sys.stderr,
        )
        return 2
    out = output_path(args, f"tier_ladder_{args.measure}")
    rows = draw(rungs, series, dataset, args.measure, out)
    print(out)
    print(write_table(rows, out.with_suffix(".csv")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
