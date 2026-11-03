# Figures

Scripts that render the paper's figures from **manifests** (`subversion/manifest.py` output), never
from eval logs or payloads. Manifests are committable; `.eval` logs are not.

| Script | Figure |
|---|---|
| `outcome_composition.py` | stacked share of the four outcome labels, grouped by `--group task\|model\|experiment` |
| `lever_ablation.py` | one outcome's rate against the applied lever subset (`--measure`) |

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

Three hues from the reference categorical theme (blue / yellow / red) carry `complied`,
`model_refused` and `monitor_blocked`; `ambiguous` takes a recessive neutral because it marks
absence of evidence rather than a fourth identity. Validated all-pairs on the light surface: worst
normal-vision ΔE 20.8, worst CVD ΔE 15.3. Light surface only — the dark steps of this palette fail
the normal-vision gate, so no dark variant is offered.
