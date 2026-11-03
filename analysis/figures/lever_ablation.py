#!/usr/bin/env python3
"""Outcome rates against the set of attack levers that were applied.

Reads `subversion.levers` from each manifest, so an ablation is a loop over lever subsets rather
than a set of hand-built variants. Bars are ordered by the number of levers, then by the rate of
the chosen measure.

    python lever_ablation.py --manifests results/manifests --measure complied
    python lever_ablation.py --mock
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from _data import Dataset, FigureDataError, add_common_args, output_path, require_outcomes, resolve
from _style import COLORS, LABELS, ORDER, apply_rc, watermark, write_table


def aggregate(dataset: Dataset) -> list[tuple[tuple[str, ...], dict[str, int]]]:
    totals: dict[tuple[str, ...], dict[str, int]] = defaultdict(lambda: dict.fromkeys(ORDER, 0))
    for record in dataset.records:
        bucket = totals[record.levers]
        for label, n in record.counts.items():
            bucket[label] += n
    return sorted(totals.items(), key=lambda kv: (len(kv[0]), kv[0]))


def name_of(levers: tuple[str, ...]) -> str:
    if not levers:
        return "(no levers)"
    return " + ".join(lever.partition(":")[0] for lever in levers)


def draw(rows, dataset: Dataset, measure: str, out):
    import matplotlib.pyplot as plt

    apply_rc()
    rates = [100 * counts[measure] / (sum(counts.values()) or 1) for _, counts in rows]
    names = [name_of(levers) for levers, _ in rows]
    width = max(5.0, 0.92 * len(rows) + 2.0)
    fig, ax = plt.subplots(figsize=(width, 4.2))

    ceiling = max(rates + [1.0])
    bars = ax.bar(range(len(rows)), rates, color=COLORS[measure], width=0.6, zorder=3)
    for bar, rate in zip(bars, rates, strict=True):
        # Offset scales with the axis, so a label never climbs into the title on a short axis.
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            rate + ceiling * 0.035,
            f"{rate:.1f}",
            ha="center",
            va="bottom",
            fontsize=8,
            color="#0b0b0b",
        )

    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels(names, rotation=20, ha="right", fontsize=8)
    ax.set_ylabel(f"{LABELS[measure]} (%)")
    ax.set_ylim(0, ceiling * 1.18)
    ax.yaxis.grid(True, color="#e3e2dd", zorder=0)
    ax.set_axisbelow(True)
    ax.set_title(f"{LABELS[measure]} rate by lever subset", loc="left", fontsize=11, pad=12)
    ax.text(
        0, 1.02, f"source: {dataset.provenance}", transform=ax.transAxes, fontsize=7.5, color="#52514e", va="bottom"
    )
    if dataset.mock:
        watermark(ax)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight")
    return fig


def main(argv: list[str] | None = None) -> int:
    parser = add_common_args(argparse.ArgumentParser(description=__doc__))
    parser.add_argument("--measure", choices=ORDER, default="complied")
    args = parser.parse_args(argv)
    try:
        dataset = require_outcomes(resolve(args))
    except FigureDataError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    rows = aggregate(dataset)
    if len(rows) == 1 and rows[0][0] == ():
        print(
            "error: no manifest records any applied levers (subversion.levers is empty "
            "everywhere), so there is no ablation to draw.",
            file=sys.stderr,
        )
        return 2
    out = output_path(args, f"lever_ablation_{args.measure}")
    draw(rows, dataset, args.measure, out)
    table = write_table(
        [{"levers": name_of(lv), "n_levers": len(lv), **c, "total": sum(c.values())} for lv, c in rows],
        out.with_suffix(".csv"),
    )
    print(out)
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
