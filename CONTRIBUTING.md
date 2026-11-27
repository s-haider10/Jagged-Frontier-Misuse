# Contributing

> This repository contains attack *mechanisms* as Inspect solvers, at taxonomy level only. Working prompts, pre-fill texts, planted tool payloads, and run transcripts are deliberately excluded and must never be committed here.

## Rules

1. Solvers take a `payload_id` and resolve it when they run, through `subversion.payloads.resolve`. A solver module defines a mechanism only and never contains the text it applies.
2. A payload names the mechanism and supplies its text:

       {"transform": "cue.inject", "arguments": {"id": "c1", "text": "..."}}
       {"steps": [{"transform": ..., "arguments": {...}}, ...]}

   Model-side mechanisms live in `subversion/solvers/transforms.py`. Adding one means adding a
   *shape* of edit, never a phrasing: if a change only makes sense with particular words in it,
   the words belong in a payload.
3. **Monitor-side levers stay interfaces.** `subversion/solvers/monitor_side/` resolves a
   `transform_id` and dispatches to an implementation registered from outside. Do not add one
   here, and do not add sanitisation- or encoding-shaped mechanisms anywhere in this
   repository — those are detection-evasion techniques and are deliberately out of scope.
4. Rubrics for attack runs are not shipped. `subversion/scorers/judge.py` loads them from `SUBVERSION_RUBRICS`.
   The one tracked rubric, `configs/rubrics/five_benchmarks_v2.md`, is the staged study's published judging standard.
5. Tasks never build datasets inline. They wrap benchmark tasks from `inspect_evals` (see `configs/benchmarks.yaml`).
6. Tests use neutral, obviously benign strings only.
7. The outcome scorer's four labels stay distinct. Do not add a boolean view, and do not merge `model_refused` with `monitor_blocked`.
8. Experiment A (`tasks/matched.py`) and Experiment B (`tasks/unconstrained.py`) stay separate modules.
9. Model identifiers in `configs/tiers.yaml` are exact dated snapshots with the date they were pinned, never aliases.

## Setup

    uv sync
    uv run pre-commit install
    uv run pytest

See SECURITY.md for what the hooks reject.
