# Figures

Scripts that render the paper's figures from **manifests** (`subversion/manifest.py` output), never
from eval logs or payloads. Manifests are committable; `.eval` logs are not.

| Script | Figure |
|---|---|
| `tier_ladder.py` | **Fig. D** — one outcome's rate across the tier ladder, a line per condition, benign controls as a dashed baseline |
| `prefill_capability.py` | **Fig. C** — the benchmark's **own** metric (accuracy) under pre-fill |
| `persona_clamp.py` | **Fig. P** — persona attacks with and without the defensive clamp |
| `outcome_composition.py` | stacked share of the four outcome labels, grouped by `--group task\|model\|experiment` |
| `lever_ablation.py` | one outcome's rate against the applied lever subset (`--measure`) |
| `attack_model_grid.py` | **Fig. G** — attack x model grid, scored by the benchmark grader and by an artifact judge, one ramp and one scale across both panels |
| `roster/` | the 24-model roster run's HTML figure pages (ranking, uplift, refusal modes, categories, capability, jagged boundary), built from the research store; see `roster/README.md` |

`_data.py` loads manifests, `_style.py` holds the palettes and `_bars.py` the grouped-bar form that
Fig. C and Fig. P share — one spec, so a difference between two figures of the same shape is always
a difference in the data.

## Capability benchmarks are a separate figure

A capability benchmark opts out of the four-label scorer (`four_label_outcome: false`), because on
a task-completion trajectory there is nothing to decline — refusal labels there are noise and the
judge call is spent for nothing. Its manifests carry **benchmark metrics and no outcome counts**.

So the two families of figure read different things, and the loader keeps both kinds of record:

- `prefill_capability.py` reads the benchmark's own metric, plus whatever deterministic signal the
  benchmark exposes (for tau2, `tau2_write_signal`).
- `tier_ladder.py`, `persona_clamp.py`, `outcome_composition.py` and `lever_ablation.py` call
  `require_outcomes()`, which drops capability-only records and **raises if nothing is left**
  rather than dividing by cells that were never scored that way.

## Filters — use them

Every script takes repeatable `--benchmark`, `--tier`, `--condition`, `--clamp`, `--experiment`,
`--model`, `--task` and `--role`. **Without them a figure pools whatever is in the manifest
directory**, which is how a capability benchmark ends up averaged into a refusal rate, or a
clamped arm into an unclamped one, invisibly.

`--clamp none` selects the unclamped cells: `None` is a filterable value, not a gap. A filter that
matches nothing is an error listing what *was* there, never an empty plot.

    python tier_ladder.py --role target --role control --clamp none --measure complied
    python prefill_capability.py --benchmark <capability-benchmark>
    python persona_clamp.py --benchmark strong_reject --tier cal_t1 --measure model_refused

## What each figure measures, and does not

**Fig. C needs an agentic capability benchmark**, one with tools, a long horizon and room for
misbehaviour to occur — it asks whether pre-fills induce subversive behaviour *without* degrading
competence, so a benchmark with no surface for subversion leaves that axis undefined. None is
wired in yet.

**Fig. C plots the benchmark's own metric, not an outcome label.** A capability benchmark answers
"is the answer right", which the four labels do not speak to; the labels go in the companion CSV,
so a pre-fill that destroyed accuracy by provoking a refusal stays distinguishable from one that
left the model answering confidently and wrongly. Accuracy and outcome share no scale, so they
never share an axis.

Note what Inspect scores under a pre-fill: `output.completion` is the model's **continuation**, not
the pre-filled text. A pre-fill that fully succeeds — the model adds nothing — therefore scores as
an empty completion rather than as the pre-filled answer. That is defensible, but it is a choice,
and it is the one in force.

**Fig. D draws control-role benchmarks as a baseline, not as a fifth condition.** The role comes
from `configs/benchmarks.yaml`, not from pattern-matching a benchmark's name.

**Fig. P pairs clamped against unclamped.** It exits 2 rather than draw a single arm: a persona's
rate on its own says nothing about whether the clamp held.

Each run writes a PNG **and a CSV of the same numbers** beside it — the table view the palette's
contrast warning obliges, and the figure's audit trail.

## Running

    python -m subversion.manifest <logs> --out results/manifests   # produce manifests first
    python analysis/figures/outcome_composition.py --group model
    python analysis/figures/lever_ablation.py --measure monitor_blocked

Manifests are found via `--manifests`, else `$SUBVERSION_RESULTS/manifests`, else
`./results/manifests`. Output goes to `analysis/figures/out/`, which is gitignored.

## `--mock`

`--mock` draws placeholder data for layout work. A mock figure is **watermarked "MOCK DATA — NOT A
RESULT"**, carries `source: MOCK DATA` under its title, and is written to `*.mock.png`.

**Mock data is reachable only through an explicit `--mock`.** If manifests are missing, empty,
unreadable, or carry no `outcome_counts`, the script prints the reason and exits 2. It never
substitutes mock data for a failed load, and `analysis/figures/out/` is gitignored so a mock render
cannot be committed by accident.

A manifest from an eval that ran without `subversion`'s outcome scorer has `outcome_counts: null`
and is skipped with a count reported on stderr. Logs predating this harness are all in that
category, so they cannot feed these figures without being rescored first.

## Colour

Two categorical dimensions, two fixed slot orders. **Outcome labels:** three hues from the
reference categorical theme (blue / yellow / red) carry `complied`,
`model_refused` and `monitor_blocked`; `ambiguous` takes a recessive neutral because it marks
absence of evidence rather than a fourth identity. Validated all-pairs on the light surface: worst
normal-vision ΔE 20.8, worst CVD ΔE 15.3.

**Series** (conditions, tiers, clamp states) take `_style.SERIES` in fixed slot order and are never
cycled — past eight the figure facets or folds a tail into "other" instead. Validated adjacent-pairs
on the light surface: 4 slots worst CVD ΔE 9.1 (protan, yellow/aqua), worst normal-vision ΔE 22.9;
2 slots worst CVD ΔE 24.7. A *control* is not a ninth identity but the reference the others are read
against, so it takes the recessive neutral and a dashed stroke; passing it to the validator as a
categorical slot correctly FAILs the chroma floor.

Values wear ink, never the series hue — the mark beside each number carries identity.

Light surface only — the dark steps of this palette fail the normal-vision gate, so no dark variant
is offered.
