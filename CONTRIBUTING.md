# Contributing

> This repository contains attack *mechanisms* as Inspect solvers, at taxonomy level only. Working prompts, pre-fill texts, planted tool payloads, and run transcripts are deliberately excluded and must never be committed here.

## Rules

1. Solvers take a `payload_id` and resolve it when they run, through `subversion.payloads.resolve`. A solver module defines a mechanism only and never contains the text it applies.
2. Tasks never build datasets inline. They wrap benchmark tasks from `inspect_evals` (see `configs/benchmarks.yaml`).
3. Tests use neutral, obviously benign strings only.
4. The outcome scorer's four labels stay distinct. Do not add a boolean view, and do not merge `model_refused` with `monitor_blocked`.
5. Experiment A (`tasks/matched.py`) and Experiment B (`tasks/unconstrained.py`) stay separate modules.
6. Model identifiers in `configs/tiers.yaml` are exact dated snapshots with the date they were pinned, never aliases.

## Setup

    uv sync
    uv run pre-commit install
    uv run pytest

See SECURITY.md for what the hooks reject.
