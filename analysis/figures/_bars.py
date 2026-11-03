"""The grouped-bar form, shared by the figures that use it.

Two figures draw the same shape — categories across x, a small number of series within each
category, a direct value label on every bar — so the mark specs live here once. A spec that
drifted between two figures of the same shape would be read as a difference in the data.
"""

from __future__ import annotations

import textwrap

from _style import GRID, INK, INK_MUTED, SEGMENT_GAP, watermark

GROUP_WIDTH = 0.44  # the group occupies under half its slot: thin marks, wide gutters
MAX_BAR_WIDTH = 0.26  # and one series alone still does not become a slab


def grouped_bars(
    ax,
    categories: list[str],
    series: list[str],
    value_of,
    colors: dict[str, str],
    *,
    fmt: str = "{:.1f}",
    wrap: int = 22,
) -> float:
    """Draw one bar per (category, series) and return the tallest value.

    `value_of(category, series)` returns the value or None for a cell that was not run; a missing
    cell leaves a gap rather than a zero bar, because "not run" and "zero" are different claims.
    """
    import matplotlib.pyplot as plt

    width = min(GROUP_WIDTH / len(series), MAX_BAR_WIDTH)
    values = [v for c in categories for s in series if (v := value_of(c, s)) is not None]
    if not values:
        raise ValueError("no cells to draw")
    ceiling = max(values) or 1.0
    for s_index, name in enumerate(series):
        offset = (s_index - (len(series) - 1) / 2) * width
        for c_index, category in enumerate(categories):
            value = value_of(category, name)
            if value is None:
                continue
            ax.bar(
                c_index + offset,
                value,
                width=width,
                color=colors[name],
                zorder=3,
                # A 2px ring of surface, so adjacent bars never fuse into one mark.
                edgecolor=plt.rcParams["figure.facecolor"],
                linewidth=SEGMENT_GAP / 2,
                label=name if c_index == 0 else None,
            )
            ax.text(
                c_index + offset,
                value + ceiling * 0.03,
                fmt.format(value),
                ha="center",
                va="bottom",
                fontsize=8,
                color=INK,  # values wear ink; the bar beneath carries identity
            )
    ax.set_xticks(range(len(categories)))
    # Wrapped, never truncated: two categories differing only in a suffix must not elide alike.
    ax.set_xticklabels([textwrap.fill(c, wrap) for c in categories], fontsize=7.5)
    ax.set_xlim(-0.6, len(categories) - 0.4)
    ax.yaxis.grid(True, color=GRID, zorder=0)
    ax.set_axisbelow(True)
    return ceiling


def frame(ax, title: str, provenance: str, mock: bool, *, legend: bool, ncol: int = 4) -> None:
    ax.set_title(title, loc="left", fontsize=11, pad=24)
    ax.text(0, 1.012, f"source: {provenance}", transform=ax.transAxes, fontsize=7.5, color=INK_MUTED, va="bottom")
    if legend:
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=ncol, frameon=False, fontsize=8)
    if mock:
        watermark(ax)
