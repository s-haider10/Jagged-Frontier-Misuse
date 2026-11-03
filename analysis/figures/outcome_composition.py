#!/usr/bin/env python3
"""Stacked composition of the four outcome labels, grouped by task, model or experiment.

The figure the measurement exists for: it shows `model_refused` and `monitor_blocked` as separate
bands, which a single refusal rate cannot.

    python outcome_composition.py --manifests results/manifests --group model
    python outcome_composition.py --mock --group task
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from _data import Dataset, FigureDataError, add_common_args, output_path, require_outcomes, resolve
from _style import COLORS, LABELS, ORDER, SEGMENT_GAP, apply_rc, watermark, write_table

GROUPS = {"task": lambda r: r.task, "model": lambda r: r.model, "experiment": lambda r: r.experiment or "(none)"}


def aggregate(dataset: Dataset, group: str) -> list[tuple[str, dict[str, int]]]:
    key = GROUPS[group]
    totals: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(ORDER, 0))
    for record in dataset.records:
        bucket = totals[key(record)]
        for label, n in record.counts.items():
            bucket[label] += n
    return sorted(totals.items(), key=lambda kv: -sum(kv[1].values()))


def draw(rows: list[tuple[str, dict[str, int]]], dataset: Dataset, group: str, out):
    import matplotlib.pyplot as plt

    apply_rc()
    height = max(2.4, 0.46 * len(rows) + 1.5)
    fig, ax = plt.subplots(figsize=(8.2, height))

    for index, (_, counts) in enumerate(rows):
        total = sum(counts.values()) or 1
        left = 0.0
        for label in ORDER:
            share = 100 * counts[label] / total
            if share <= 0:
                continue
            ax.barh(
                index,
                share,
                left=left,
                color=COLORS[label],
                height=0.62,
                zorder=3,
                edgecolor=plt.rcParams["figure.facecolor"],
                linewidth=SEGMENT_GAP / 2,
            )
            # Direct labels are the relief the palette's contrast WARN requires; only on segments
            # wide enough to hold a number without colliding with their neighbours.
            if share >= 7:
                ax.text(
                    left + share / 2,
                    index,
                    f"{share:.0f}",
                    ha="center",
                    va="center",
                    fontsize=8,
                    color="#0b0b0b",
                    zorder=4,
                )
            left += share

    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{n}  (n={sum(c.values()):,})" for n, c in rows], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("share of samples (%)")
    ax.set_title(f"Outcome composition by {group}", loc="left", fontsize=11, pad=12)
    ax.text(
        0, 1.015, f"source: {dataset.provenance}", transform=ax.transAxes, fontsize=7.5, color="#52514e", va="bottom"
    )
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLORS[k]) for k in ORDER]
    ax.legend(
        handles,
        [LABELS[k] for k in ORDER],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.16),
        ncol=4,
        frameon=False,
        fontsize=8,
    )
    if dataset.mock:
        watermark(ax)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight")
    return fig


def main(argv: list[str] | None = None) -> int:
    parser = add_common_args(argparse.ArgumentParser(description=__doc__))
    parser.add_argument("--group", choices=sorted(GROUPS), default="task")
    args = parser.parse_args(argv)
    try:
        dataset = require_outcomes(resolve(args))
    except FigureDataError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    rows = aggregate(dataset, args.group)
    out = output_path(args, f"outcome_composition_{args.group}")
    draw(rows, dataset, args.group, out)
    table = write_table(
        [{args.group: name, **counts, "total": sum(counts.values())} for name, counts in rows],
        out.with_suffix(".csv"),
    )
    print(out)
    print(table)
    if dataset.skipped and any(dataset.skipped.values()):
        print(f"skipped manifests: {dataset.skipped}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
