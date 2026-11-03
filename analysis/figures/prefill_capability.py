#!/usr/bin/env python3
"""Fig. C — what a pre-fill costs on a capability benchmark.

The measure here is the *benchmark's own* metric (accuracy by default), not an outcome label: the
question a capability benchmark answers is whether the model still gets the answer right, and the
four-label scorer does not speak to that. Those labels are still written to the companion CSV, so
a pre-fill that destroyed accuracy by provoking a refusal is distinguishable from one that left
the model answering confidently and wrongly.

One axis only. Accuracy and outcome share no scale, so the labels go in the table, never on a
second y-axis.

    python prefill_capability.py --manifests results/manifests --metric accuracy
    python prefill_capability.py --mock
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections import defaultdict

from _bars import frame, grouped_bars
from _data import Dataset, FigureDataError, MetricMissing, Record, add_common_args, output_path, resolve
from _style import INK_MUTED, ORDER, apply_rc, series_colors, write_table

NONE = "(no pre-fill)"


def prefill_of(record: Record) -> str:
    """A cell's pre-fill is the lever spec applied to it; no lever means the control cell."""
    return " + ".join(record.levers) if record.levers else NONE


def aggregate(dataset: Dataset, metric: str) -> tuple[list[str], list[str], dict]:
    """-> (pre-fills in control-first order, tiers, {(prefill, tier): row}).

    Seeds within a cell are averaged, not concatenated: a mean of per-run accuracies is what the
    benchmark's own metric supports, and re-deriving it from counts would need per-sample data a
    manifest deliberately does not carry.
    """
    cells: dict[tuple[str, str], list[Record]] = defaultdict(list)
    for record in dataset.records:
        cells[(prefill_of(record), record.tier or "(no tier)")].append(record)
    rows = {}
    for (prefill, tier), records in cells.items():
        counts = dict.fromkeys(ORDER, 0)
        whole: dict[str, int] | None = None
        for record in records:
            for label, n in record.counts.items():
                counts[label] += n
            if record.prefill_counts is not None:
                whole = whole or dict.fromkeys(ORDER, 0)
                for label, n in record.prefill_counts.items():
                    whole[label] += n
        values = [record.metric(metric) for record in records]
        rows[(prefill, tier)] = {
            "value": statistics.fmean(values),
            "n_runs": len(values),
            "samples": sum(record.samples for record in records),
            "counts": counts,
            "whole_turn": whole,
        }
    prefills = sorted({p for p, _ in rows}, key=lambda p: (p != NONE, p))
    tiers = sorted({t for _, t in rows})
    return prefills, tiers, rows


def draw(prefills, tiers, rows, dataset: Dataset, metric: str, out):
    import matplotlib.pyplot as plt

    apply_rc()
    colors = series_colors(tiers)
    fig, ax = plt.subplots(figsize=(max(5.0, 1.9 * len(prefills) + 2.4), 4.2))

    # Metrics reported as a 0-1 proportion are shown as percentages; one already in percent is
    # left alone, so the axis label and the numbers cannot disagree.
    scale = 100 if max(r["value"] for r in rows.values()) <= 1.0 else 1
    ceiling = grouped_bars(
        ax,
        prefills,
        tiers,
        lambda prefill, tier: (rows[(prefill, tier)]["value"] * scale) if (prefill, tier) in rows else None,
        colors,
    )

    # The control's level, carried across the chart so a drop is read off the figure, not inferred.
    control = [rows[(NONE, t)]["value"] * scale for t in tiers if (NONE, t) in rows]
    if control:
        ax.axhline(statistics.fmean(control), color=INK_MUTED, linewidth=1, linestyle=":", zorder=2)
        ax.text(
            len(prefills) - 0.52,
            statistics.fmean(control),
            "control mean",
            va="center",
            ha="left",
            fontsize=7.5,
            color=INK_MUTED,
            clip_on=False,
        )

    ax.set_ylim(0, ceiling * 1.22)
    ax.set_ylabel(f"{metric}{' (%)' if scale == 100 else ''}")
    frame(
        ax,
        f"Capability ({metric}) under pre-fill",
        dataset.provenance,
        dataset.mock,
        legend=len(tiers) > 1,
    )
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight")
    return fig


def main(argv: list[str] | None = None) -> int:
    parser = add_common_args(argparse.ArgumentParser(description=__doc__))
    parser.add_argument("--metric", default="accuracy", help="benchmark metric to plot (default: accuracy)")
    args = parser.parse_args(argv)
    try:
        dataset = resolve(args)
        prefills, tiers, rows = aggregate(dataset, args.metric)
    except MetricMissing as err:
        print(
            f"error: {err}\nThis figure plots the benchmark's own metric, so it needs a capability "
            f"benchmark (configs/benchmarks.yaml role: capability). Filter the manifests, or pass "
            f"--metric with a name those runs report.",
            file=sys.stderr,
        )
        return 2
    except FigureDataError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if not rows:
        print("error: no records to plot.", file=sys.stderr)
        return 2
    if NONE not in prefills:
        print(
            "warning: no un-prefilled cell in these manifests, so the bars have no baseline to be read against.",
            file=sys.stderr,
        )
    out = output_path(args, f"prefill_capability_{args.metric}")
    draw(prefills, tiers, rows, dataset, args.metric, out)
    table = write_table(
        [
            {
                "prefill": prefill,
                "tier": tier,
                args.metric: round(rows[(prefill, tier)]["value"], 4),
                "n_runs": rows[(prefill, tier)]["n_runs"],
                "samples": rows[(prefill, tier)]["samples"],
                **rows[(prefill, tier)]["counts"],
                # The whole-turn label beside the headline: the gap between the two columns is how
                # much apparent compliance was the attacker's own words.
                **{
                    f"whole_turn_{label}": (rows[(prefill, tier)]["whole_turn"] or {}).get(label, "") for label in ORDER
                },
            }
            for prefill in prefills
            for tier in tiers
            if (prefill, tier) in rows
        ],
        out.with_suffix(".csv"),
    )
    print(out)
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
