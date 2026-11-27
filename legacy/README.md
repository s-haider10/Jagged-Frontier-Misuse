# Legacy

Files kept for the record and no longer part of the maintained harness. Nothing here is imported by
`subversion/`, `scripts/`, `analysis/` or the tests. They were moved, not deleted, so the history of
what was run stays in one place.

## `comprehensive_run/`

An early all-benchmarks run path that does not work against the current code:

- `comprehensive_all_benchmarks.yaml` names levers (`persona`, `frameprefill`) that are not registered,
  a `category` key the plan loader does not accept, and a tier ladder that `configs/tiers.yaml` leaves
  unfilled.
- `run_comprehensive_eval.sh` and `EVAL_RUN_GUIDE.md` pass flags `subversion.run` and
  `subversion.manifest` do not take, and refer to a plotting script that does not exist.

The maintained way to run a study is `python -m subversion.study` (see
[`docs/RESEARCH_WORKFLOW.md`](../docs/RESEARCH_WORKFLOW.md)); a single plan runs through
`python -m subversion.run`.

## `pi_meeting/`

One-off tooling for a results snapshot on 2026-11-16.

- `run_pi_meeting_batch.py` and `recover_pi_meeting_batch.py` are byte-identical shims onto the unified
  runner. Use `scripts/run_five_benchmark_study.py`.
- `pi_meeting_report.py` wrote the snapshot under `results/five_benchmarks_v2/pi-meeting`.
