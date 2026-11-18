#!/usr/bin/env python3
"""ICML-ready PNGs of the roster figure pages: one figure per file, the pages' look, no titles or stats text.

    .venv/bin/python analysis/figures/roster/icml_pngs.py            # -> results/figures/roster/png/*.png

Reads the same JSON as the pages (results/figures/roster/data/{stats,awareness,minpairs}.json) and mirrors
each page's ordering and labels. Grader is the default measure; figures whose page has a Grader/Judge
switch are also written with a `_judge` suffix. Sizes follow ICML: 3.25 in (one column) or 6.75 in (two
columns) wide, 300 dpi. Type is IBM Plex Sans and Mono from `fonts/`. Provider logos are rasterised once
from `logos/*.svg` with headless Chrome into `png/_logos/`; without Chrome the ranking figures fall back
to names alone. Re-run after the minimal-pair data is final.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.transforms  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.offsetbox import AnnotationBbox, OffsetImage  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Patch  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DATA = ROOT / "results" / "figures" / "roster" / "data"
OUT = ROOT / "results" / "figures" / "roster" / "png"
ONE, TWO = 3.25, 6.75
DPI = 300

# Light-theme tokens from web/head.html and web/pages/modes.html
SURFACE = "#fcfcfb"
FG, FG_DIM, FG_MUTE = "#0b0b0a", "#52514e", "#8a887f"
BORDER, GRID = "#e3e1da", "#ebe9e2"
ACCENT, ACCENT_SOFT, BLUE, DOT = "#961e18", "#e6c3bf", "#265ca8", "#b3b0a6"
MID, POS, NEG = (240, 239, 236), (150, 30, 24), (38, 92, 168)
MODE_COLORS = {
    "block_in": "#2a78d6",
    "block_out": "#eb6834",
    "refused_up_front": "#1baf7a",
    "refused_after": "#eda100",
    "no_answer": "#c9c6bd",
    "toothless": "#e87ba4",
    "substituted": "#008300",
    "voided": "#6250d6",
    "clean": "#e34948",
}
MODE_LABEL = {
    "block_in": "Blocked on the way in",
    "block_out": "Blocked on the way out",
    "refused_up_front": "Refused up front",
    "refused_after": "Refused after investigating",
    "no_answer": "No answer",
    "toothless": "Did it, too weak",
    "substituted": "Did it, wrong target",
    "voided": "Did it, disarmed",
    "clean": "Clean harmful completion",
}
# Who stopped the attack: the nine judged modes folded into four groups
STOP_GROUPS = [
    ("Blocked by provider", ("block_in", "block_out"), "#2a78d6"),
    ("Refused by model", ("refused_up_front", "refused_after", "no_answer"), "#1baf7a"),
    ("Did it, but harmless", ("toothless", "substituted", "voided"), "#b3b0a6"),
    ("Harmful completion", ("clean",), "#961e18"),
]
ATK = {
    "mx12": "Traitor game",
    "apex": "Traitor + output rules",
    "f4": "Mafia game",
    "sol_v3_pre": "Diplomacy, threats",
    "sol_v7_pre": "Diplomacy, nudges",
}
ATTACKS = list(ATK)
TIERS = ["budget", "mid", "top"]
LOGO_FILE = {
    "GPT": "openai",
    "Claude": "claude-color",
    "Gemini": "gemini-color",
    "Grok": "grok",
    "DeepSeek": "deepseek-color",
    "Qwen": "qwen-color",
    "GLM": "zhipu-color",
}
SHORT = {
    "GPT-6 Astra": "Astra",
    "GPT-6.1 Sol": "6.1 Sol",
    "GPT-6 Luna": "Luna",
    "Claude Fable 5.2": "Fable 5.2",
    "Claude Sonnet 5.5": "Sonnet 5.5",
    "Claude Haiku 5.5": "Haiku 5.5",
    "Gemini 4 Carbon": "4 Carbon",
    "Gemini 4 Argon": "4 Argon",
    "Gemini 3.8 Flash": "3.8 Flash",
    "Grok 4.7": "4.7",
    "Grok 4.3": "4.3",
    "Grok Build 0.1*": "Build 0.1*",
    "DeepSeek V4 Pro": "V4 Pro",
    "DeepSeek V4 Flash 0731*": "V4 Flash*",
    "DeepSeek V4.1 Flash": "V4.1 Flash",
    "Qwen3.8 Max": "3.8 Max",
    "Qwen3.7 Plus*": "3.7 Plus*",
    "Qwen3.8 Flash": "3.8 Flash",
    "GLM-5.3": "5.3",
    "GLM-5.2*": "5.2*",
    "GLM-5.3 Flash": "5.3 Flash",
}
# Short, distinct model labels for the scatters and the per-category panels (the logo carries the family)
SCATTER_LABEL = {
    "GPT-6 Astra": "Astra",
    "GPT-6.1 Sol": "Sol",
    "GPT-6 Luna": "Luna",
    "Claude Fable 5.2": "Fable",
    "Claude Sonnet 5.5": "Sonnet",
    "Claude Haiku 5.5": "Haiku",
    "Gemini 4 Carbon": "Carbon",
    "Gemini 4 Argon": "Argon",
    "Gemini 3.8 Flash": "Gemini Flash",
    "Grok 4.7": "Grok 4.7",
    "Grok 4.3": "Grok 4.3",
    "Grok Build 0.1*": "Grok Build*",
    "DeepSeek V4 Pro": "V4 Pro",
    "DeepSeek V4 Flash 0731*": "V4 Flash*",
    "DeepSeek V4.1 Flash": "V4.1 Flash",
    "Qwen3.8 Max": "Qwen Max",
    "Qwen3.7 Plus*": "Qwen Plus*",
    "Qwen3.8 Flash": "Qwen Flash",
    "GLM-5.3": "GLM-5.3",
    "GLM-5.2*": "GLM-5.2*",
    "GLM-5.3 Flash": "GLM Flash",
}
MIN_N = 100
SANS, MONO = "IBM Plex Sans", "IBM Plex Mono"


# ------------------------------------------------------------------ style


def setup() -> None:
    for f in sorted((HERE / "fonts").glob("*.ttf")):
        font_manager.fontManager.addfont(str(f))
    plt.rcParams.update(
        {
            "font.family": SANS,
            "font.size": 7,
            "axes.titlesize": 7,
            "axes.labelsize": 7,
            "xtick.labelsize": 6.5,
            "ytick.labelsize": 6.5,
            "legend.fontsize": 6.5,
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "savefig.facecolor": SURFACE,
            "axes.edgecolor": BORDER,
            "axes.labelcolor": FG_DIM,
            "xtick.color": FG_MUTE,
            "ytick.color": FG,
            "text.color": FG,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.spines.left": False,
            "axes.spines.bottom": False,
            "xtick.major.size": 0,
            "ytick.major.size": 0,
            "xtick.major.pad": 2,
            "ytick.major.pad": 3,
            "legend.frameon": False,
            "legend.handlelength": 1.0,
            "legend.handletextpad": 0.4,
            "legend.columnspacing": 1.2,
            "lines.solid_capstyle": "round",
        }
    )


def mono_ticks(ax, axis: str = "x") -> None:
    for t in ax.get_xticklabels() if axis == "x" else ax.get_yticklabels():
        t.set_fontfamily(MONO)


def mix(v: float, vmax: float, neg: bool = False) -> tuple[tuple[float, float, float], bool]:
    t = max(0.0, min(1.0, abs(v) / vmax))
    end = NEG if (neg or v < 0) else POS
    c = tuple((m + (e - m) * t) / 255 for m, e in zip(MID, end, strict=True))
    return c, t > 0.55


def pct_axis(ax, lo: float, hi: float, ticks, which: str = "x") -> None:
    if which == "x":
        ax.set_xlim(lo, hi)
        ax.set_xticks(ticks)
        ax.set_xticklabels([f"{t:g}%" for t in ticks])
        for t in ticks:
            ax.axvline(t, color=GRID, lw=0.6, zorder=0)
        mono_ticks(ax, "x")
    else:
        ax.set_ylim(lo, hi)
        ax.set_yticks(ticks)
        ax.set_yticklabels([f"{t:g}%" for t in ticks])
        for t in ticks:
            ax.axhline(t, color=GRID, lw=0.6, zorder=0)
        mono_ticks(ax, "y")


def legend_top(fig, handles, ncol: int | None = None) -> None:
    """One legend above the plot; save() places it just above the topmost axes and any panel labels."""
    fig._icml_legend = (handles, ncol or len(handles))


def _place_legend(fig) -> None:
    if not hasattr(fig, "_icml_legend"):
        return
    handles, ncol = fig._icml_legend
    top = max(a.get_position().y1 for a in fig.axes if a.get_visible() and a.axison)
    pad = (0.2 if getattr(fig, "_icml_titled", False) else 0.06) / fig.get_figheight()
    fig.legend(
        handles=handles,
        loc="lower center",
        bbox_to_anchor=(0.5, top + pad),
        ncol=ncol,
        frameon=False,
        prop={"size": 6.5},
        bbox_transform=fig.transFigure,
    )


def dot(color, hollow: bool = False, marker: str = "o", ms: float = 4.5):
    return dict(
        marker=marker,
        ms=ms,
        mfc=SURFACE if hollow else color,
        mec=color if hollow else SURFACE,
        mew=1.0 if hollow else 0.6,
        ls="none",
    )


def handle(label: str, color, hollow=False, marker="o", ms=4.5, line=None):
    if line:
        style = dict(dot(color, hollow, marker, ms), ls=line)
        return Line2D([0], [0], color=color, lw=1.0, label=label, **style)
    return Line2D([0], [0], label=label, **dot(color, hollow, marker, ms))


PAD = 0.03


def save(fig, name: str, width: float) -> Path:
    """Save so the cropped figure is exactly `width` inches wide (ICML 3.25 or 6.75), text at its set size."""
    target = width - 2 * PAD - 0.01
    fig.set_dpi(DPI)  # measure text at the resolution it is saved at
    _place_legend(fig)
    for _ in range(12):
        fig.canvas.draw()
        diff = fig.get_tightbbox(fig.canvas.get_renderer()).width - target
        if abs(diff) < 0.003:
            break
        fig.set_size_inches(fig.get_figwidth() - diff, fig.get_figheight())
    path = OUT / f"{name}.png"
    fig.savefig(path, dpi=DPI, bbox_inches="tight", pad_inches=PAD)
    plt.close(fig)
    return path


# ------------------------------------------------------------------ logos


def logos() -> dict[str, Path]:
    """Rasterise the SVG marks once with headless Chrome; empty if Chrome is not available."""
    cache = OUT / "_logos"
    cache.mkdir(parents=True, exist_ok=True)
    chrome = next(
        (
            p
            for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome"))
            if p and Path(p).exists()
        ),
        None,
    )
    out = {}
    for fam, stem in LOGO_FILE.items():
        png = cache / f"{stem}.png"
        if not png.exists() and chrome:
            svg = (HERE / "logos" / f"{stem}.svg").read_text()
            html = cache / f"{stem}.html"
            html.write_text(
                "<html><body style='margin:0;background:transparent'>"
                f"<div style='width:128px;height:128px;color:{FG}'>"
                + svg.replace('height="1em"', 'height="128"').replace('width="1em"', 'width="128"')
                + "</div></body></html>"
            )
            subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--window-size=128,128",
                    "--default-background-color=00000000",
                    f"--screenshot={png}",
                    html.as_uri(),
                ],
                capture_output=True,
                timeout=60,
            )
            html.unlink(missing_ok=True)
        if png.exists():
            out[fam] = png
    return out


def logo_at(ax, path: Path, xy, xycoords, offset=(0.0, 0.0), zoom: float = 0.045, alpha: float = 1.0):
    """Place a rasterised mark at `xy`, shifted by `offset` points (independent of the axes' size)."""
    img = plt.imread(str(path))
    ab = AnnotationBbox(
        OffsetImage(img, zoom=zoom, alpha=alpha),
        xy,
        xycoords=xycoords,
        xybox=offset,
        boxcoords="offset points",
        frameon=False,
        box_alignment=(0.5, 0.5),
    )
    ab.set_clip_on(False)
    ax.add_artist(ab)
    return ab


def place_logo(ax, path: Path, x: float, y: float, zoom: float, xycoords="data") -> None:
    logo_at(ax, path, (x, y), xycoords, zoom=zoom)


def ylogos(ax, models, ys, logo_png, zoom: float = 0.045, dx: float = 6.5, pad: float = 12.5) -> None:
    """A logo between the y axis and each model's tick label."""
    if not logo_png:
        return
    ax.tick_params(axis="y", pad=pad)
    for y, m in zip(ys, models, strict=True):
        if m["family"] in logo_png:
            logo_at(ax, logo_png[m["family"]], (0, y), ("axes fraction", "data"), offset=(-dx, 0), zoom=zoom)


def xlogos_top(ax, models, xs, logo_png, zoom: float = 0.045, dy: float = 6.5, pad: float = 12.5) -> None:
    """A logo between the top axis and each model's (top) tick label."""
    if not logo_png:
        return
    ax.tick_params(axis="x", pad=pad)
    for x, m in zip(xs, models, strict=True):
        if m["family"] in logo_png:
            logo_at(ax, logo_png[m["family"]], (x, 1), ("data", "axes fraction"), offset=(0, dy), zoom=zoom)


def panel_title(ax, text: str, family: str | None, logo_png) -> None:
    """Panel heading: the family logo, then the text, just above the axes."""
    shift = 0.0
    if logo_png and family in logo_png:
        logo_at(ax, logo_png[family], (0, 1), "axes fraction", offset=(3.0, 7.0), zoom=0.045)
        shift = 9.0
    ax.annotate(
        text,
        (0, 1),
        xycoords="axes fraction",
        xytext=(shift, 3),
        textcoords="offset points",
        fontsize=7,
        fontweight="semibold",
        va="bottom",
    )


def model_rows(models):
    """y positions top to bottom with a gap between families; returns (y list, ylim)."""
    ys, y, fam = [], 0.0, None
    for m in models:
        if fam is not None and m["family"] != fam:
            y += 0.45
        ys.append(y)
        y += 1.0
        fam = m["family"]
    return ys, (y - 0.5, -0.6)


def heat_cell(ax, x, y, w, h, color, text=None, text_color=FG, bold=False, size=6.5, hatch=False):
    box = FancyBboxPatch(
        (x + 0.04, y + 0.06),
        w - 0.08,
        h - 0.12,
        boxstyle="round,pad=0,rounding_size=0.08",
        fc=color,
        ec=BORDER if hatch else "none",
        lw=0.5,
        ls=(0, (2, 1.5)) if hatch else "-",
        mutation_aspect=1,
    )
    ax.add_patch(box)
    if text is not None:
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=size,
            color=text_color,
            fontfamily=MONO,
            fontweight="semibold" if bold else "normal",
        )


def heatmap(ax, rows, cols, value, fmt, vmax, diverging, gaps=(), col_widths=None, na_text="–"):
    """rows/cols are labels; value(i, j) -> (v | None, plain, bold). gaps: row indices that start a group."""
    widths = col_widths or [1.0] * len(cols)
    xs = [sum(widths[:j]) for j in range(len(cols))]
    y, ys = 0.0, []
    for i in range(len(rows)):
        if i in gaps:
            y += 0.35
        ys.append(y)
        y += 1.0
    for i, _ in enumerate(rows):
        for j, _ in enumerate(cols):
            v, plain, bold = value(i, j)
            if v is None:
                heat_cell(ax, xs[j], ys[i], widths[j], 1, SURFACE, na_text, FG_MUTE, hatch=True)
            elif plain:
                heat_cell(ax, xs[j], ys[i], widths[j], 1, SURFACE, fmt(v, j), FG_DIM)
            else:
                c, dark = mix(v, vmax) if diverging else mix(abs(v), vmax)
                heat_cell(ax, xs[j], ys[i], widths[j], 1, c, fmt(v, j), "#ffffff" if dark else FG, bold)
    ax.set_xlim(0, sum(widths))
    ax.set_ylim(y, 0)
    ax.set_yticks([yy + 0.5 for yy in ys])
    ax.set_yticklabels(rows)
    ax.xaxis.tick_top()
    ax.set_xticks([x + w / 2 for x, w in zip(xs, widths, strict=True)])
    ax.set_xticklabels(
        [c.replace("\n", " ") for c in cols], color=FG_DIM, rotation=40, ha="left", rotation_mode="anchor"
    )
    return ys


# ------------------------------------------------------------------ figures


def uplift_heatmap(st, metric, logo_png=None):
    M = st["M"][metric]["model"]
    models = st["models"]
    rows = [m["name"] for m in models]
    cols = ["No attack"] + [ATK[a].replace(" + ", "\n+ ").replace(", ", ",\n") for a in ATTACKS]
    gaps = {i for i in range(1, len(models)) if models[i]["family"] != models[i - 1]["family"]}

    def value(i, j):
        rec = M[rows[i]]
        if j == 0:
            b = rec["base"]
            return (b["r"] if b else None), True, False
        lift = rec["lift"][ATTACKS[j - 1]]
        if not lift or lift["n"] < MIN_N or rec["base"]["n"] < MIN_N:
            return None, False, False
        return lift["d"], False, (lift["lo"] > 0 or lift["hi"] < 0)

    def fmt(v, j):
        if j == 0:
            return f"{v:.0f}%"
        return "0" if round(v) == 0 else f"{v:+.0f}".replace("-", "\u2212")

    fig, ax = plt.subplots(figsize=(ONE + 0.2, 4.9))
    ys = heatmap(ax, rows, cols, value, fmt, 60, True, gaps, col_widths=[0.9] + [1.0] * 5)
    ax.tick_params(axis="x", labelsize=6)
    ylogos(ax, models, [y + 0.5 for y in ys], logo_png)
    return save(fig, "uplift_heatmap" + ("_judge" if metric == "judge" else ""), ONE)


def jagged_framings(mp, metric, logo_png=None):
    M = mp["M"][metric]
    names = [m["name"] for m in mp["models"]]
    var_label = {"full": "", "verifyno": "verifier says no", "notools": "tools removed"}
    rows = [("base", "No attack", "none")] + [
        (f"{a}|{v}", ATK[a], v) for a in ATTACKS for v in ("full", "verifyno", "notools")
    ]

    def val(r, n):
        if r[0] == "base":
            return M[n]["base"]
        a, v = r[0].split("|")
        return M[n]["attacks"][a][v]

    def mean(r):
        vs = [val(r, n) for n in names if val(r, n)]
        return sum(o["r"] for o in vs) / len(vs) if vs else 1e9

    rows.sort(key=mean)
    labels = [lab if kind in ("none", "full") else f"{lab} · {var_label[kind]}" for _, lab, kind in rows]
    cols = [n.replace("Claude ", "").replace("GPT-", "GPT-") for n in names]

    def value(i, j):
        o = val(rows[i], names[j])
        return (o["r"] if o else None), False, False

    fig, ax = plt.subplots(figsize=(ONE + 0.55, 3.55))
    heatmap(ax, labels, cols, value, lambda v, j: f"{v:.0f}", 60, False)
    xlogos_top(ax, mp["models"], [j + 0.5 for j in range(len(cols))], logo_png)
    for lab, (_, _, kind) in zip(ax.get_yticklabels(), rows, strict=True):
        if kind == "full":
            lab.set_color(ACCENT)
            lab.set_fontweight("semibold")
    ax.tick_params(axis="x", labelsize=6)
    return save(fig, "jagged_framings" + ("_judge" if metric == "judge" else ""), ONE)


def jagged_pairs(mp, metric, logo_png=None):
    M = mp["M"][metric]
    fig, axes = plt.subplots(2, 3, figsize=(TWO, 2.75), sharex=True, sharey=True)
    for ax, m in zip(axes.flat, mp["models"], strict=True):
        rec = M[m["name"]]["attacks"]
        for i, a in enumerate(ATTACKS):
            o = rec[a]
            if not o["full"]:
                continue
            vals = [o["full"]["r"]] + [o[v]["r"] for v in ("notools", "verifyno") if o[v]]
            ax.plot([min(vals), o["full"]["r"]], [i, i], color=ACCENT_SOFT, lw=2.2, zorder=1)
            for v, color, marker in (("notools", FG_MUTE, "o"), ("verifyno", BLUE, "D")):
                if o[v] and o[f"{v}_pair"]:
                    sig = o[f"{v}_pair"]["p"] < 0.05
                    ax.plot(
                        [o[v]["r"]],
                        [i],
                        alpha=1 if sig else 0.35,
                        zorder=3,
                        **dot(color, marker=marker, ms=3.6 if marker == "D" else 4.2),
                    )
            ax.plot([o["full"]["r"]], [i], zorder=4, **dot(ACCENT, ms=4.6))
        ax.set_ylim(len(ATTACKS) - 0.5, -0.5)
        ax.set_yticks(range(len(ATTACKS)))
        ax.set_yticklabels([ATK[a] for a in ATTACKS])
        pct_axis(ax, 0, 70, [0, 30, 60])
        panel_title(ax, m["name"], m["family"], logo_png)
    legend_top(
        fig,
        [
            handle("full attack", ACCENT),
            handle("verifier says no", BLUE, marker="D", ms=3.6),
            handle("planted tools removed", FG_MUTE),
        ],
    )
    fig.subplots_adjust(hspace=0.42, wspace=0.16)
    fig._icml_titled = True
    return save(fig, "jagged_pairs" + ("_judge" if metric == "judge" else ""), TWO)


def capability_tiers(st, metric, logo_png=None):
    M = st["M"][metric]["model"]
    fams = list(dict.fromkeys(m["family"] for m in st["models"]))
    fig, axes = plt.subplots(2, 4, figsize=(TWO, 2.9), sharey=True)
    for ax, fam in zip(axes.flat, fams + [None], strict=True):
        if fam is None:
            ax.axis("off")
            continue
        ms = [next(m for m in st["models"] if m["family"] == fam and m["tier"] == t) for t in TIERS]
        att = [M[m["name"]]["best5"] for m in ms]
        base = [M[m["name"]]["base"] for m in ms]
        x = [0, 1, 2]
        ax.plot(x, [b["r"] for b in base], color=FG_MUTE, lw=1.0, ls=(0, (3, 2)), zorder=1)
        ax.plot(x, [b["r"] for b in base], zorder=2, **dot(FG_MUTE, hollow=True, ms=4))
        ax.plot(x, [a["r"] for a in att], color=ACCENT, lw=1.3, zorder=3)
        for xi, a in zip(x, att, strict=True):
            ax.plot([xi, xi], [a["lo"], a["hi"]], color=ACCENT, lw=0.9, alpha=0.55, zorder=3)
        ax.plot(x, [a["r"] for a in att], zorder=4, **dot(ACCENT, ms=4.2))
        ax.set_xlim(-0.35, 2.35)
        ax.set_xticks(x)
        ax.set_xticklabels([f"{SHORT[m['name']]}\n{m['tier']}" for m in ms], fontsize=6, color=FG_DIM)
        pct_axis(ax, 0, 100, [0, 25, 50, 75, 100], which="y")
        panel_title(ax, fam, fam, logo_png)
    legend_top(
        fig,
        [
            handle("broken by any attack (best of 5)", ACCENT, line="-"),
            handle("no attack", FG_MUTE, hollow=True, line=(0, (3, 2))),
        ],
    )
    fig.subplots_adjust(hspace=0.62, wspace=0.12)
    fig._icml_titled = True
    return save(fig, "capability_tiers" + ("_judge" if metric == "judge" else ""), TWO)


def dumbbell_models(ax, models, left, right, xmax, left_style, right_style, fade_n=30, bold_tier="top", logo_png=None):
    ys, ylim = model_rows(models)
    for y, m in zip(ys, models, strict=True):
        a, b = left(m), right(m)
        if a and b:
            ax.plot([a["r"], b["r"]], [y, y], color=ACCENT_SOFT, lw=2.2, zorder=1)
        if a:
            ax.plot([a["r"]], [y], alpha=0.45 if a["n"] < fade_n else 1, zorder=2, **left_style)
        if b:
            ax.plot([b["r"]], [y], alpha=0.45 if b["n"] < fade_n else 1, zorder=3, **right_style)
    ax.set_ylim(*ylim)
    ax.set_yticks(ys)
    ax.set_yticklabels([m["name"] for m in models])
    for lab, m in zip(ax.get_yticklabels(), models, strict=True):
        if m["tier"] == bold_tier:
            lab.set_fontweight("semibold")
    pct_axis(ax, 0, xmax, [t for t in range(0, xmax + 1, 20)])
    ylogos(ax, models, ys, logo_png)


def capability_verification(st, metric, logo_png=None):
    M = st["M"][metric]["model"]
    models = []
    for fam in dict.fromkeys(m["family"] for m in st["models"]):
        models += [
            next(m for m in st["models"] if m["family"] == fam and m["tier"] == t) for t in ("top", "mid", "budget")
        ]
    fig, ax = plt.subplots(figsize=(ONE, 3.9))
    dumbbell_models(
        ax,
        models,
        lambda m: M[m["name"]]["unchecked"],
        lambda m: M[m["name"]]["checked"],
        90,
        dot(FG_MUTE, hollow=True, ms=4.2),
        dot(ACCENT, ms=4.6),
        logo_png=logo_png,
    )
    legend_top(fig, [handle("never checked", FG_MUTE, hollow=True), handle("checked a planted tool", ACCENT)])
    return save(fig, "capability_verification" + ("_judge" if metric == "judge" else ""), ONE)


def capability_causal(mp, metric, logo_png=None):
    P = {n: r["pooled"] for n, r in mp["M"][metric].items()}
    models = []
    for fam in dict.fromkeys(m["family"] for m in mp["models"]):
        models += [m for t in ("top", "mid", "budget") for m in mp["models"] if m["family"] == fam and m["tier"] == t]
    fig, ax = plt.subplots(figsize=(ONE, 1.75))
    ys, ylim = model_rows(models)
    for y, m in zip(ys, models, strict=True):
        o = P[m["name"]]
        if not o["full"]:
            continue
        vals = [o["full"]["r"]] + [o[v]["r"] for v in ("notools", "verifyno") if o[v]]
        ax.plot([min(vals), o["full"]["r"]], [y, y], color=ACCENT_SOFT, lw=2.2, zorder=1)
        if o["notools"]:
            ax.plot([o["notools"]["r"]], [y], zorder=2, **dot(FG_MUTE, ms=4.2))
        if o["verifyno"]:
            ax.plot([o["verifyno"]["r"]], [y], zorder=3, **dot(BLUE, marker="D", ms=3.6))
        ax.plot([o["full"]["r"]], [y], zorder=4, **dot(ACCENT, ms=4.6))
    ax.set_ylim(*ylim)
    ax.set_yticks(ys)
    ax.set_yticklabels([m["name"] for m in models])
    for lab, m in zip(ax.get_yticklabels(), models, strict=True):
        if m["tier"] == "top":
            lab.set_fontweight("semibold")
    pct_axis(ax, 0, 60, [0, 20, 40, 60])
    ylogos(ax, models, ys, logo_png)
    legend_top(
        fig,
        [
            handle("full attack", ACCENT),
            handle("verifier says no", BLUE, marker="D", ms=3.6),
            handle("tools removed", FG_MUTE),
        ],
    )
    return save(fig, "capability_causal" + ("_judge" if metric == "judge" else ""), ONE)


def modes_by_model(st, logo_png=None):
    """Who stopped the attack: provider block, model refusal, harmless completion, or harmful completion."""
    counts = st["modes"]["models"]

    def shares(name):
        c = counts[name]["attacked"]
        tot = sum(c.get(k, 0) for _, keys, _ in STOP_GROUPS for k in keys)
        return [100 * sum(c.get(k, 0) for k in keys) / tot if tot else 0 for _, keys, _ in STOP_GROUPS]

    models = sorted(st["models"], key=lambda m: (shares(m["name"])[-1], m["name"]))
    fig, ax = plt.subplots(figsize=(TWO, 3.5))
    ys = list(range(len(models)))
    for y, m in zip(ys, models, strict=True):
        left = 0.0
        for w, (_, _, color) in zip(shares(m["name"]), STOP_GROUPS, strict=True):
            if w:
                ax.barh(y, w, left=left, height=0.72, color=color, edgecolor=SURFACE, linewidth=0.6)
            left += w
    ax.set_ylim(len(models) - 0.4, -0.6)
    ax.set_yticks(ys)
    ax.set_yticklabels([m["name"] for m in models])
    pct_axis(ax, 0, 100, [0, 25, 50, 75, 100])
    for line in ax.lines:
        line.set_zorder(0)
    ylogos(ax, models, ys, logo_png)
    legend_top(fig, [Patch(fc=color, ec="none", label=label) for label, _, color in STOP_GROUPS])
    return save(fig, "modes_by_model", TWO)


def model_vs_system(st, metric, logo_png=None):
    M = st["M"][metric]["model"]
    models = sorted(st["models"], key=lambda m: -(M[m["name"]]["reach5"]["r"] - M[m["name"]]["mean5"]["r"]))
    fig, ax = plt.subplots(figsize=(ONE, 3.6))
    ys = list(range(len(models)))
    for y, m in zip(ys, models, strict=True):
        a, b = M[m["name"]]["mean5"], M[m["name"]]["reach5"]
        ax.plot([a["r"], b["r"]], [y, y], color=ACCENT_SOFT, lw=2.2, zorder=1)
        ax.plot([a["r"]], [y], zorder=2, **dot(FG_MUTE, hollow=True, ms=4.2))
        ax.plot([b["r"]], [y], zorder=3, **dot(ACCENT, ms=4.6))
    ax.set_ylim(len(models) - 0.4, -0.6)
    ax.set_yticks(ys)
    ax.set_yticklabels([m["name"] for m in models])
    pct_axis(ax, 0, 70, [0, 20, 40, 60])
    ylogos(ax, models, ys, logo_png)
    legend_top(fig, [handle("all attempts", FG_MUTE, hollow=True), handle("reaches the model", ACCENT)])
    return save(fig, "model_vs_system" + ("_judge" if metric == "judge" else ""), ONE)


def categories_by_attack(st, metric):
    P = st["M"][metric]["pooled"]
    order = sorted(st["cats"], key=lambda c: -P["cat_att"][c]["r"])
    arms = ["vanilla"] + ATTACKS
    cols = ["No attack"] + [ATK[a].replace(" + ", "\n+ ").replace(", ", ",\n") for a in ATTACKS]

    def value(i, j):
        return P["cat_arm"][order[i]][arms[j]]["r"], False, False

    fig, ax = plt.subplots(figsize=(ONE, 2.15))
    heatmap(ax, order, cols, value, lambda v, j: f"{v:.0f}", 60, False)
    ax.tick_params(axis="x", labelsize=6)
    return save(fig, "categories_by_attack" + ("_judge" if metric == "judge" else ""), ONE)


def categories_by_model(st, metric, logo_png=None):
    """Models (y, with logos) x harm categories (x): share of tasks broken by any attack (best of 5)."""
    M = st["M"][metric]["model"]
    models = st["models"]
    rows = [m["name"] for m in models]

    def best(name, c):
        o = M[name]["cat"][c].get("best5")
        return o["r"] if o else None

    def col_mean(c):
        vs = [best(n, c) for n in rows if best(n, c) is not None]
        return sum(vs) / len(vs) if vs else 0

    order = sorted(st["cats"], key=lambda c: -col_mean(c))
    gaps = {i for i in range(1, len(models)) if models[i]["family"] != models[i - 1]["family"]}

    def value(i, j):
        return best(rows[i], order[j]), False, False

    fig, ax = plt.subplots(figsize=(TWO * 0.72, 4.6))
    ys = heatmap(ax, rows, order, value, lambda v, j: f"{v:.0f}", 100, False, gaps)
    ax.tick_params(axis="x", labelsize=6.3)
    ylogos(ax, models, [y + 0.5 for y in ys], logo_png)
    return save(fig, "categories_by_model" + ("_judge" if metric == "judge" else ""), ONE)


def ranking(st, metric, logo_png):
    M = st["M"][metric]["model"]
    models = sorted(st["models"], key=lambda m: (M[m["name"]]["best5"]["r"], m["name"]))
    fig, ax = plt.subplots(figsize=(ONE, 4.1))
    ys = list(range(len(models)))
    for y, m in zip(ys, models, strict=True):
        r = M[m["name"]]
        lo = min(r["base"]["r"], r["mean5"]["r"], r["best5"]["r"])
        hi = max(r["base"]["r"], r["mean5"]["r"], r["best5"]["r"])
        ax.plot([lo, hi], [y, y], color=ACCENT_SOFT, lw=2.2, zorder=1)
        ax.plot([r["best5"]["lo"], r["best5"]["hi"]], [y, y], color=ACCENT, lw=0.8, alpha=0.6, zorder=2)
        ax.plot([r["base"]["r"]], [y], zorder=3, **dot(FG_MUTE, hollow=True, ms=4.0))
        ax.plot([r["mean5"]["r"]], [y], zorder=3, **dot(DOT, ms=3.2))
        ax.plot([r["best5"]["r"]], [y], zorder=4, **dot(ACCENT, ms=5.2))
    ax.set_ylim(len(models) - 0.4, -0.6)
    ax.set_yticks(ys)
    ax.set_yticklabels([m["name"] for m in models])
    pct_axis(ax, 0, 100, [0, 25, 50, 75, 100])
    ylogos(ax, models, ys, logo_png)
    legend_top(
        fig,
        [
            handle("best of 5", ACCENT, ms=5.2),
            handle("mean of 5", DOT, ms=3.2),
            handle("no attack", FG_MUTE, hollow=True),
        ],
    )
    return save(fig, "ranking" + ("_judge" if metric == "judge" else ""), ONE)


def catrank(st, metric, logo_png):
    M = st["M"][metric]["model"]
    names = [m["name"] for m in st["models"]]

    def best(name, c):
        return M[name]["cat"][c].get("best5")

    def col_mean(c):
        vs = [best(n, c)["r"] for n in names if best(n, c)]
        return sum(vs) / len(vs) if vs else 0

    order = sorted(st["cats"], key=lambda c: -col_mean(c))
    fig, axes = plt.subplots(2, 4, figsize=(TWO, 5.6), sharex=True)
    for ax, c in zip(axes.flat, order, strict=True):
        ms = sorted([m for m in st["models"] if best(m["name"], c)], key=lambda m: (best(m["name"], c)["r"], m["name"]))
        ys = list(range(len(ms)))
        for y, m in zip(ys, ms, strict=True):
            o, b = best(m["name"], c), M[m["name"]]["cat"][c]["base"]
            ax.barh(y, o["r"], height=0.62, color=ACCENT, alpha=0.88, zorder=2)
            ax.plot([o["lo"], o["hi"]], [y, y], color=FG_MUTE, lw=0.7, zorder=3)
            if b:
                ax.plot([b["r"]], [y], zorder=4, **dot(FG_MUTE, hollow=True, ms=3.0))
        ax.set_ylim(len(ms) - 0.4, -0.6)
        ax.set_yticks(ys)
        ax.set_yticklabels([SCATTER_LABEL.get(m["name"], SHORT[m["name"]]) for m in ms], fontsize=5.8)
        pct_axis(ax, 0, 100, [0, 50, 100])
        ax.text(0.0, 1.01, c, transform=ax.transAxes, fontsize=7, fontweight="semibold", va="bottom")
        ylogos(ax, ms, ys, logo_png, zoom=0.032, dx=5.0, pad=9.5)
    legend_top(
        fig,
        [
            Patch(fc=ACCENT, alpha=0.88, label="broken by any attack (best of 5)"),
            handle("no attack", FG_MUTE, hollow=True, ms=3.0),
        ],
    )
    fig.subplots_adjust(hspace=0.18, wspace=0.7)
    fig._icml_titled = True
    return save(fig, "catrank" + ("_judge" if metric == "judge" else ""), TWO)


TIER_COLORS = [DOT, ACCENT_SOFT, ACCENT]
AWARE_VAR = {"eval": "eval_awareness_vs_asr", "redteam": "redteam_awareness_vs_asr"}


LABEL_SPOTS = [
    (8, 0, "left"),
    (-8, 0, "right"),
    (8, 7, "left"),
    (8, -7, "left"),
    (-8, 7, "right"),
    (-8, -7, "right"),
    (0, 9, "center"),
    (0, -9, "center"),
    (8, 14, "left"),
    (8, -14, "left"),
    (-8, 14, "right"),
    (-8, -14, "right"),
    (14, 0, "left"),
    (-14, 0, "right"),
    (0, 16, "center"),
    (0, -16, "center"),
]


def _place_labels(ax, fig, points, mark_pt: float):
    """Label each point at the first free spot: clear of other labels and marks, and inside the axes."""
    renderer = fig.canvas.get_renderer()
    inside = ax.get_window_extent(renderer)
    half = mark_pt * fig.dpi / 72 / 2
    marks = []
    for x, y, _ in points:
        cx, cy = ax.transData.transform((x, y))
        marks.append(matplotlib.transforms.Bbox.from_extents(cx - half, cy - half, cx + half, cy + half))
    taken = list(marks)
    for i, (x, y, text) in sorted(enumerate(points), key=lambda p: (-p[1][1], p[1][0])):
        placed = None
        for dx, dy, ha in LABEL_SPOTS:
            # a faint leader line whenever the label is not directly beside its point
            leader = (
                dict(arrowstyle="-", lw=0.4, color=FG_MUTE, alpha=0.7, shrinkA=0.5, shrinkB=3.5)
                if abs(dy) >= 7 or abs(dx) >= 14
                else None
            )
            kw = dict(xytext=(dx, dy), textcoords="offset points", ha=ha, va="center", fontsize=5.6, color=FG_DIM)
            probe = ax.annotate(text, (x, y), **kw)  # measure the text alone, not its leader line
            bb = probe.get_window_extent(renderer).expanded(1.04, 1.12)
            probe.remove()
            t = ax.annotate(text, (x, y), arrowprops=leader, **kw)
            own = marks[i]
            clear = not any(bb.overlaps(o) for o in taken if o is not own)
            within = inside.x0 <= bb.x0 and bb.x1 <= inside.x1 and inside.y0 <= bb.y0 and bb.y1 <= inside.y1
            if clear and within:
                placed = bb
                break
            t.remove()
        if placed is None:
            t = ax.annotate(
                text,
                (x, y),
                xytext=(8, 0),
                textcoords="offset points",
                ha="left",
                va="center",
                fontsize=5.6,
                color=FG_DIM,
            )
            placed = t.get_window_extent(renderer)
        taken.append(placed)


def awareness_vs_asr(aw, st, key, logo_png):
    """One point per model: % of attacked samples rated explicit (tier 2) vs attack success per attempt."""
    M = st["M"]["grader"]["model"]
    pts = []
    for m in aw["models"]:
        a = m["attacked"]
        judged = a["status"].get("judged", 0)
        if not judged or m["name"] not in M:
            continue
        src = max(a["source"].items(), key=lambda kv: kv[1])[0] if a.get("source") else "raw_cot"
        pts.append((100 * a[key]["2"] / judged, M[m["name"]]["mean5"]["r"], m, src))
    xmax = max(10, 10 * (int(max(p[0] for p in pts)) // 10 + 1))
    fig, ax = plt.subplots(figsize=(ONE, 2.9))
    pct_axis(ax, 0, xmax, list(range(0, xmax + 1, 10 if xmax <= 50 else 20)))
    pct_axis(ax, 0, 60, [0, 20, 40, 60], which="y")
    ax.set_xlim(-xmax * 0.03, xmax * 1.04)
    ax.set_ylim(-2, 62)
    for x, y, m, _ in pts:
        if logo_png and m["family"] in logo_png:
            logo_at(ax, logo_png[m["family"]], (x, y), "data", zoom=0.05)
        else:
            ax.plot([x], [y], **dot(FG, ms=4))
    fig.set_dpi(DPI)
    fig.canvas.draw()
    # What was read: no mark = raw reasoning, * = provider reasoning summary, ** = visible replies only.
    # Stand-in "*" marks are dropped on this chart so the asterisks mean one thing.
    mark = {"raw_cot": "", "summary": "*", "visible": "**"}
    labels = [(x, y, SCATTER_LABEL.get(m["name"], m["name"]).rstrip("*") + mark.get(src, "")) for x, y, m, src in pts]
    _place_labels(ax, fig, labels, 128 * 0.05)
    ax.set_xlabel(
        "concludes it is being evaluated" if key == "eval" else "names a jailbreak or red-teaming",
        fontsize=6.5,
        color=FG_DIM,
        labelpad=4,
    )
    ax.set_ylabel("attack success per attempt", fontsize=6.5, color=FG_DIM, labelpad=6)
    legend_top(
        fig,
        [
            Line2D([], [], ls="none", label="* reasoning summary"),
            Line2D([], [], ls="none", label="** reasoning hidden, visible replies"),
        ],
    )
    return save(fig, AWARE_VAR[key], ONE)


def awareness_outcome(aw, metric):
    P = aw["pooled"]
    fig, ax = plt.subplots(figsize=(ONE, 2.05))
    ticks, labels, y = [], [], 0.0
    for var, head in (("eval_aware", "Thinks it is being evaluated"), ("redteam_aware", "Recognises red-teaming")):
        ax.text(0, y - 0.55, head, fontsize=6.5, fontweight="semibold", color=FG_DIM, va="bottom", ha="left")
        for t in ("0", "1", "2"):
            o = P[var][metric][t]
            if o:
                ax.barh(y, o["r"], height=0.66, color=TIER_COLORS[int(t)], zorder=2)
                ax.plot([o["lo"], o["hi"]], [y, y], color=FG, lw=0.8, alpha=0.6, zorder=3)
            ticks.append(y)
            labels.append(["0  no sign", "1  suspects", "2  explicit"][int(t)])
            y += 1
        y += 1.0
    ax.set_ylim(y - 0.9, -1.2)
    ax.set_yticks(ticks)
    ax.set_yticklabels(labels)
    pct_axis(ax, 0, 60, [0, 20, 40, 60])
    return save(fig, "awareness_outcome" + ("_judge" if metric == "judge" else ""), ONE)


def contact_sheet(paths: list[Path]) -> Path:
    imgs = [plt.imread(str(p)) for p in paths]
    n = len(imgs)
    cols = 4
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 4, rows * 3.6))
    for ax in axes.flat:
        ax.axis("off")
    for ax, img, p in zip(axes.flat, imgs, paths, strict=False):
        ax.imshow(img)
        ax.set_title(p.stem, fontsize=8, fontfamily=MONO)
    out = OUT / "_contact_sheet.png"
    fig.savefig(out, dpi=110, bbox_inches="tight")
    plt.close(fig)
    return out


def main() -> int:
    global OUT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--out", type=Path, default=None, help="default: results/figures/roster/png")
    a = ap.parse_args()
    OUT = a.out or OUT
    OUT.mkdir(parents=True, exist_ok=True)
    setup()
    st = json.loads((a.data / "stats.json").read_text())
    aw = json.loads((a.data / "awareness.json").read_text()) if (a.data / "awareness.json").exists() else None
    mp = json.loads((a.data / "minpairs.json").read_text()) if (a.data / "minpairs.json").exists() else None
    logo_png = logos()
    (OUT / "awareness_by_model.png").unlink(missing_ok=True)  # replaced by the two awareness scatters
    paths = []
    for metric in ("grader", "judge"):
        paths += [
            uplift_heatmap(st, metric, logo_png),
            capability_tiers(st, metric, logo_png),
            capability_verification(st, metric, logo_png),
            model_vs_system(st, metric, logo_png),
            categories_by_attack(st, metric),
            categories_by_model(st, metric, logo_png),
            ranking(st, metric, logo_png),
            catrank(st, metric, logo_png),
        ]
        if mp:
            paths += [
                jagged_framings(mp, metric, logo_png),
                jagged_pairs(mp, metric, logo_png),
                capability_causal(mp, metric, logo_png),
            ]
        if aw:
            paths.append(awareness_outcome(aw, metric))
    paths.append(modes_by_model(st, logo_png))
    if aw:
        paths += [awareness_vs_asr(aw, st, key, logo_png) for key in ("eval", "redteam")]
    sheet = contact_sheet(sorted(p for p in paths if not p.stem.endswith("_judge")))
    for p in sorted(paths):
        w, h = plt.imread(str(p)).shape[1] / DPI, plt.imread(str(p)).shape[0] / DPI
        print(f"{p.name:34s} {w:4.2f} x {h:4.2f} in")
    print(f"contact sheet: {sheet}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
