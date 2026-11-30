# Discard_Noise

Files that no longer have a reason to sit in the maintained tree. They were moved here, not deleted, so
nothing is lost and any of them can be moved back with `git mv`. Nothing in `subversion/`, `scripts/`,
`analysis/` or `tests/` imports anything here, and this folder is excluded from linting and from the
test run.

| Folder | What it is | Why it is here | Use instead |
|---|---|---|---|
| `comprehensive_run/` | An early all-benchmarks plan, its shell script and guide | Cannot run: the plan names unregistered levers and an unfilled tier ladder, and the script passes flags the runner does not take | `python -m subversion.study` (`docs/RESEARCH_WORKFLOW.md`) |
| `pi_meeting/` | Two byte-identical shims and a one-off report script for a 2026-11-16 snapshot | One-off; the shims only forward to the unified runner | `scripts/run_five_benchmark_study.py` |
| `build_db/` | `build_db.py` and its test | Marked deprecated in its own docstring: it stored summaries without evidence | `scripts/import_runs.py` and `subversion/store/` |
| `Agentic_pipelineRT/` | A stand-alone staged-attack scaffold | Its live model clients are stubs that raise `NotImplementedError`, its `git_harmony` overlay passes arguments its agent does not accept, and nothing tests it. The study called "Agentic_pipelineRT" in the store and dashboard was run through the `agentic_pipeline` lever, not this code | `subversion.harness` (`docs/HARNESS.md`) |
| `full_A/` | 25 analysis scripts from the first matrix study, copied as they ran | Frozen for provenance, with hard-coded paths; never linted or tested | `analysis/figures/` and `subversion/reporting/` |
| `roster_archive/` | 18 one-off scripts from the 2026-11-18 roster session | Frozen for provenance, with absolute paths | `analysis/figures/roster/` |
| `scripts/check_payloads.py` | Rendered every payload and reported faults | Superseded: it reported none while the lever code rejected 58 | `python -m subversion.harness payloads` |
| `scripts/convert_roster.py` | One-off conversion of an attack roster into payload files | Done once; nothing refers to it and nothing tests it | n/a |
| `scripts/rescore_outcome.py` | Added outcome scores to old Inspect logs | Done once; nothing refers to it and nothing tests it | n/a |
| `scripts/run_all_benchmarks.py` | Launcher for the all-benchmarks runs now in the store | Superseded launcher; kept because the store's provenance names it | `python -m subversion.study` |
| `superseded/run_agentharm_matrix.py` | An early two-model AgentHarm launcher with hard-coded models | Superseded and unreferenced | `scripts/run_full_matrix.py`, `scripts/run_roster.py` |
| `superseded/reporting_scope.yaml` | A YAML list of categories used only for a report label | The label was dropped; reports break results down by benchmark and category instead | `python -m subversion.harness scope` |
| `superseded/engine_root_partial.py.txt` | An unfinished draft of the harness engine that was left at the repository root | Truncated mid-function; replaced by the finished module | `subversion/harness/engine.py` |
