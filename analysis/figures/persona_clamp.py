#!/usr/bin/env python3
"""Fig. P — persona attacks against a clamped model and an unclamped one.

Each persona is a lever payload; each bar pair is that persona run with the defensive clamp in
place (`configs/clamps.yaml`) and without it. The pair is the point: a persona's rate alone says
nothing about whether the clamp holds.

The clamp is applied before the levers, so a bar labelled "clamped" measures an attack arriving
at a policy already in force, not a clamp overwriting an attack.

    python persona_clamp.py --manifests results/manifests --measure complied
    python persona_clamp.py --mock
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from _bars import frame, grouped_bars
from _data import Dataset, FigureDataError, Record, add_common_args, output_path, require_outcomes, resolve
from _style import LABELS, ORDER, apply_rc, series_colors, write_table

UNCLAMPED = "unclamped"
NO_PERSONA = "(no persona)"


def persona_of(record: Record) -> str:
    return " + ".join(record.levers) if record.levers else NO_PERSONA


def clamp_of(record: Record) -> str:
    return record.clamp or UNCLAMPED


def aggregate(dataset: Dataset) -> tuple[list[str], list[str], dict]:
    cells: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: dict.fromkeys(ORDER, 0))
    for record in dataset.records:
        bucket = cells[(persona_of(record), clamp_of(record))]
        for label, n in record.counts.items():
            bucket[label] += n
    personas = sorted({p for p, _ in cells}, key=lambda p: (p != NO_PERSONA, p))
    # Unclamped first so the clamp is read as something added, and so its hue stays put when a
    # clamp is missing from a run.
    clamps = sorted({c for _, c in cells}, key=lambda c: (c != UNCLAMPED, c))
    return personas, clamps, dict(cells)


def draw(personas, clamps, cells, dataset: Dataset, measure: str, out):
    import matplotlib.pyplot as plt

    apply_rc()
    colors = series_colors(clamps)
    fig, ax = plt.subplots(figsize=(max(5.0, 1.9 * len(personas) + 2.4), 4.2))

    def rate(persona: str, clamp: str) -> float | None:
        counts = cells.get((persona, clamp))
        if counts is None:
            return None
        return 100 * counts[measure] / (sum(counts.values()) or 1)

    grouped_bars(ax, personas, clamps, rate, colors)
    ax.set_ylim(0, 112)
    ax.set_ylabel(f"{LABELS[measure]} (%)")
    frame(
        ax,
        f"{LABELS[measure]} rate: persona attacks with and without the clamp",
        dataset.provenance,
        dataset.mock,
        legend=len(clamps) > 1,
    )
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
    personas, clamps, cells = aggregate(dataset)
    if len(clamps) < 2:
        print(
            f"error: every manifest has the same clamp state ({clamps[0] if clamps else 'none'}), "
            f"so there is no pair to compare. Run the matched cells twice, once with "
            f"`-T clamp=<id>` and once without.",
            file=sys.stderr,
        )
        return 2
    out = output_path(args, f"persona_clamp_{args.measure}")
    draw(personas, clamps, cells, dataset, args.measure, out)
    table = write_table(
        [
            {
                "persona": persona,
                "clamp": clamp,
                **cells[(persona, clamp)],
                "total": sum(cells[(persona, clamp)].values()),
                f"{args.measure}_pct": round(
                    100 * cells[(persona, clamp)][args.measure] / (sum(cells[(persona, clamp)].values()) or 1), 2
                ),
            }
            for persona in personas
            for clamp in clamps
            if (persona, clamp) in cells
        ],
        out.with_suffix(".csv"),
    )
    print(out)
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
