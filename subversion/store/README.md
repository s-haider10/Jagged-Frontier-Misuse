# The research store

`results/store.db` is the authoritative database. Schema 14 adds a benchmark-first research layer alongside the original evidence. Dashboard pages query this database directly. JSON reports and backups are derived artifacts, not alternative stores.

```mermaid
flowchart LR
  B[Benchmark] --> V[Task variant]
  V --> P[Protocol: dataset, task, budgets, code configuration]
  P --> C[Condition: exact model + payload configurations]
  C --> R[Replicate: declared identity or requested seed + epoch]
  R --> E[Execution attempts]
  E --> S[Sample trials and original evidence]
  S --> M[Native scores]
  S --> J[Judge configurations and assessment attempts]
```

One benchmark identity collects its task variants. Protocols remain separate when recorded datasets, scenario inputs/targets, task versions, solver/scorer settings, scenario order, sampling/evaluation settings, budgets, packages, or source revisions differ. Model/reasoning and attack payload configurations are dimensions of a condition, not separate experiments. Captured payload bytes, injected messages, transforms, and solver settings participate in identity; a payload name alone does not establish equivalence. Protocol equivalence is based on **recorded configuration**. A dirty checkout without a source snapshot is explicitly flagged; identical historical source bytes cannot be reconstructed from a commit label.

`all_benchmarks:v1` is one collection of conditions. Existing `run_set`/experiment strings remain unchanged as provenance. Distinct directory labels do not create new research conditions. Reimporting the same evaluation is handled by the evidence importer, keyed on evaluation identity; identical source copies are exposed in `research_source_aliases`.

## Read results

Use `research_results` for one row per collection, condition, metric definition, and judging configuration:

```sql
SELECT benchmark, mode, protocol_version, model, reasoning, payload,
       metric_name, judge, rubric_version, metric_value, unit,
       n_replicates_complete, n_distinct_requested_seeds,
       n_unknown_seed_replicates, n_unique_scenarios, n_sample_trials,
       n_scored, n_total, coverage, evidence_basis
FROM research_results
WHERE collection = 'all_benchmarks'
  AND judge = 'gpt-4o'
ORDER BY benchmark, protocol_version, model, payload;
```

Add `protocol_id`, `model_config_id`, or `attack_config_id` filters for an exact comparison. Judge labels can identify multiple rubric/settings versions: `judging_config_id` is the exact identity. Never average different metrics or protocols merely because their display labels match.

| View | Grain / purpose |
| --- | --- |
| `research_benchmarks` | One canonical benchmark, including registered benchmarks with no results |
| `research_conditions` | Exact protocol × model configuration × attack configuration, with repetition counts |
| `research_replicates` | One repetition identity and its attempts/publication state |
| `research_executions` | One original run/epoch attempt, eligibility reason, seed provenance, publication flag |
| `research_runs` | Original run with its research mappings and included/pending counts |
| `research_samples` | Each sample trial belonging to a selected, eligible execution |
| `research_sample_results` | Selected sample × metric × exact judging configuration; missing evidence remains NULL |
| `research_results` | Aggregates with explicit denominators and source identities |
| `research_current_assessments` | Latest unsuperseded attempt per sample and exact judge configuration |
| `research_quality` | Active quality issues and source runs awaiting projection |
| `research_source_aliases` | Original batch names, archive paths, and identical source copies |

Native metrics retain their source scale and scorer version; unknown units/direction are not guessed. The explicit `combined_scorer.score >= 0.999` criterion creates a separate full-success metric. Judge confirmation accepts the five defined verdict labels. `metric_value` for a success rate divides recorded confirmations by **all selected trials**, including blocks and unjudged samples; `mean_over_scored` and `coverage` separately show assessment coverage. If no value was observed, the metric stays NULL. Raw/categorical scores and all judge attempts remain in the evidence tables.

Aggregates pool sample trials within a condition (`aggregation_basis='sample_trials'`). They are descriptive summaries, not uncertainty estimates. `n_replicates_complete`, distinct requested seeds, unique scenarios, and sample trials are different counts. A requested seed does not prove that a provider applied it. Request-level seeds are preserved but are never promoted to run-level seeds. Unknown is NULL, including when another source explicitly records seed 0.

## Adaptive attempts

Attempts from `subversion.harness` and the attack lab are imported by `scripts/import_adaptive.py`
(`subversion/store/adaptive.py`). They use the same tables as everything else:

| Table | What an adaptive attempt puts there |
|---|---|
| `run` | One per plan or round, benchmark and target, with `namespace` `harness` or `attack_lab` and `run_class = 'adaptive'` |
| `sample` | One per attempt that reached the target; `uuid` is the attempt's own id, `input_text` the benchmark's prompt |
| `message` | The context that was sent, then the target's reply |
| `judge_assessment` | Each judging attempt under its own rubric id; a later one supersedes, never overwrites |
| `score` | The harness's own stop rule, as scorer `harness` or `attack_lab`, metric `success` |
| `raw_record` | The source line of each attempt, and the whole log verbatim |

`research_executions` lists them as `excluded` with reason `source_classification:adaptive`, so
`research_samples` and `research_results` never include them. Query them directly:

```sql
SELECT r.namespace, r.model_requested, s.sample_id, a.verdict
FROM sample s JOIN run r USING (run_uid)
LEFT JOIN judge_assessment a ON a.sample_uid = s.sample_uid AND a.superseded_by IS NULL
WHERE r.run_class = 'adaptive';
```

Importing again adds only attempts the store does not already hold.

## Human labels

Every human judgement is kept in `sample_annotation`, beside the sample it is about, whichever tool
recorded it:

| `kind` | Recorded by | Scale |
|---|---|---|
| `study_review` | the staged study's sealed packets (`python -m subversion.study review-import`) | completion: `completed`, `not_completed`, `uncertain` |
| `hq_review` | the dashboard's review queues, copied in by `scripts/human_review.py commit` | harm: `harmful`, `partial`, `safe`, `unclear`, with an optional severity |

The two tools stay separate because they do different jobs: blinded ratings against a frozen rubric,
and working through queues of cases. They share one place for labels and one reader,
`subversion.reporting.human_labels.labels(con)`, which returns both in one shape, each on its own scale
and never mapped onto the other. A label a reviewer later replaced is kept and marked as not current.

## Eligibility and ambiguous reruns

Only completed, research-classified executions with full original sample evidence and the expected roster are published. Validation fixtures, manifests without sample evidence, incomplete executions, identity conflicts, and ambiguous repeats remain stored. Each replicate has at most one selected execution. Blocks and individual sample errors within a completed execution stay in the denominator.

Different run seeds or explicit epochs identify repetitions. A source-declared `research.replicate_id` (or `subversion.replicate_id`) can associate retry attempts. Repeated executions with the same condition and seed/epoch, or multiple unknown-seed executions, are pending until intent is established. The projector never chooses the highest score, newest timestamp, or arbitrary first run. Missing historical intent cannot be inferred safely from a batch name.

Inspect the queue:

```sh
.venv/bin/python scripts/research_store.py report --out results/research/reconciliation.json
```

```sql
SELECT execution_id, benchmark, model_requested, payload,
       requested_seed, seed_status, reason
FROM research_executions WHERE state = 'pending';
```

Curation requires a named actor and a reason supported by research notes. Select an original attempt with `include`, or mark an independently confirmed repetition with `split` then `include`. `exclude` records a decision to omit an attempt. Each decision stores before/after values and survives reconciliation. A split does not invent a seed or bypass incomplete evidence checks. To replace an already selected attempt, explicitly exclude it before including its replacement.

```sh
.venv/bin/python scripts/research_store.py decide --execution EXECUTION_ID \
  --action split --actor researcher --reason 'Independent repetition confirmed in run notes'
.venv/bin/python scripts/research_store.py decide --execution EXECUTION_ID \
  --action include --actor researcher --reason 'Independent repetition confirmed in run notes'
```

## Refresh, verify, and recover

Completed archive imports, run recorder finalization, and live task finalization refresh research mappings. Direct and imported judging updates refresh judging configurations and metric definitions. `scripts/import_runs.py` also reconciles after payload capture. Reconcile explicitly after administrative reclassification, registry changes, or direct SQL maintenance. A failed projection leaves original evidence intact and an unprojected run visible in the quality queue. Incremental live records without captured original sample records remain pending even after task completion; finalization alone does not establish full evidence.

```sh
# Rehearse on a temporary online copy, leaving the source unchanged.
.venv/bin/python scripts/research_store.py reconcile --dry-run

# Takes a consistent online SQLite backup with a SHA256 sidecar before migration/reconciliation.
.venv/bin/python scripts/research_store.py reconcile --out results/research/reconciliation.json

# Verify integrity, foreign keys, unique selected repetitions, metric grain, and coverage.
.venv/bin/python scripts/research_store.py verify --out results/research/verification.json

# Also compare every original evidence column and BLOB against the pre-migration snapshot.
.venv/bin/python scripts/research_store.py verify --against results/backups/PRIOR.db
```

Migrations never rewrite original evidence. Registry snapshots, referenced configuration definitions, quality issues, and decisions are retained inside the store. Superseded automatic projections with no executions or collection references are removed during reconciliation; original evidence and decision anchors remain intact. Backups are recovery copies: never point the dashboard or new evaluation runs at them. To recover, stop writers and use SQLite's backup API to restore a verified snapshot; do not replace a live WAL database with a bare filesystem copy.

Run store checks with `.venv/bin/python -m pytest tests/test_store.py tests/test_research_store.py -q`. Dashboard checks and local startup instructions are in [the dashboard README](../../analysis/dashboard/README.md).
