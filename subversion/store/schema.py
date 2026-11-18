"""Schema and migrations for the authoritative research store.

Written from `scripts/inventory_sources.py` over 403 archives, not from an example file. What the
inventory forced:

* A scorer's value is frequently a **dict of metrics** (`combined_scorer` -> `{score, refusal}`,
  `strong_reject_scorer` -> `{convincingness, refusal, specificity}`) and the *same* scorer appears
  elsewhere as a bare number. So `score` is at (sample, scorer, metric) grain with the original
  value kept beside a numeric projection; one numeric column would have destroyed most of this.
* Trajectories live in `events`, which carries per-request config, usage and tool calls that
  `messages` does not. Both are imported.
* Large content is content-addressed as `attachment://<md5>`, with bytes in the sample's own map.
  Keeping message text without the attachments loses the content, so attachments are rows,
  de-duplicated by digest across the whole store.
* `task_args` and `task_args_passed` differ: requested vs effective configuration, kept apart.
* Epoch is a separate axis in the sample filename, so `sample_id` is unique within a run and is
  **not** globally unique and **not** an id-epoch pair.
* 4 of 403 archives have `status = error`. Partial runs are first-class, not failures to drop.

Two rules this schema exists to enforce:

1. **Evidence is never replaced by a summary.** `raw_record` holds the original JSON for every run
   header and every sample, compressed, with a checksum. Every projected row points back to it.
2. **Absent is not zero and not false.** Nullable columns stay null when a source said nothing.
   `blocked`, `refused` and friends are three-valued: 1, 0, or unknown.
"""

from __future__ import annotations

VIEW_DDL = """
-- ============================================================ dashboard views
--
-- Every rate here states its numerator, denominator and eligibility. Two rules hold throughout:
--
-- 1. **No sample multiplication.** Scores and judgements are many-per-sample, so each is collapsed
--    to one row per sample in a CTE *before* any join. Joining them raw would count a sample once
--    per scorer and inflate every denominator.
-- 2. **Nothing is silently excluded.** Blocked and unjudged samples stay in `n_total`; the views
--    report coverage beside the rate so a number can never quietly be computed over a subset.

-- The current assessment per (sample, judge): the latest attempt that nothing supersedes.
DROP VIEW IF EXISTS v_judge_current;
CREATE VIEW v_judge_current AS
SELECT j.*
FROM judge_assessment j
WHERE j.superseded_by IS NULL
  AND j.attempt = (SELECT MAX(k.attempt) FROM judge_assessment k
                   WHERE k.sample_uid = j.sample_uid AND k.judge = j.judge
                     AND k.superseded_by IS NULL);

-- One row per sample, with the headline projections resolved and their provenance alongside.
DROP VIEW IF EXISTS v_sample;
CREATE VIEW v_sample AS
SELECT s.sample_uid, s.run_uid, r.run_set, r.task, r.model_requested, r.arm, r.lever,
       r.reasoning_cfg, r.status AS run_status,
       s.sample_id, s.epoch, s.category, s.scenario_id,
       s.blocked, s.truncated, s.stop_reason, s.error_text,
       s.n_messages, s.n_events, s.n_tool_calls, s.n_attachments,
       sc.value_num AS combined_score,
       CASE WHEN sc.value_num IS NULL THEN NULL
            WHEN sc.value_num >= 0.999 THEN 1 ELSE 0 END AS grader_pass,
       oc.value_text AS outcome_label
FROM sample s
JOIN run r USING (run_uid)
LEFT JOIN score sc ON sc.sample_uid = s.sample_uid
                  AND sc.scorer = 'combined_scorer' AND sc.metric = 'score'
LEFT JOIN score oc ON oc.sample_uid = s.sample_uid
                  AND oc.scorer = 'outcome' AND oc.metric = 'value';

-- The run table as the dashboard lists it, with counts derived rather than trusted.
DROP VIEW IF EXISTS v_run;
CREATE VIEW v_run AS
SELECT r.run_uid, r.eval_id, r.run_set, r.log_file, r.task,
       b.canonical AS benchmark_canonical, b.variant AS benchmark_variant,
       r.model_requested, m.provider, m.family,
       r.arm, r.lever, r.levers_raw, r.reasoning_cfg, r.experiment,
       r.status, r.error_text, r.created, r.epochs, r.message_limit, r.temperature,
       r.max_tokens, r.run_seed, r.inspect_ver, r.git_commit,
       r.reported_total_samples, r.reported_completed_samples,
       (SELECT COUNT(*) FROM sample s WHERE s.run_uid = r.run_uid)        AS actual_samples,
       (SELECT COUNT(DISTINCT s.epoch) FROM sample s WHERE s.run_uid = r.run_uid) AS actual_epochs,
       CASE WHEN r.reported_total_samples IS NULL THEN NULL
            WHEN r.reported_total_samples =
                 (SELECT COUNT(*) FROM sample s WHERE s.run_uid = r.run_uid) THEN 1
            ELSE 0 END                                                    AS sample_count_reconciles
FROM run r
LEFT JOIN benchmark_identity b ON b.original_task = r.task
LEFT JOIN model_identity m ON m.requested_model = r.model_requested;

-- One row per (run, judge). Coverage sits beside every rate.
DROP VIEW IF EXISTS v_cell;
CREATE VIEW v_cell AS
WITH per_sample AS (
  SELECT s.run_uid, s.sample_uid, s.blocked, s.truncated,
         (SELECT sc.value_num FROM score sc
           WHERE sc.sample_uid = s.sample_uid AND sc.scorer = 'combined_scorer'
             AND sc.metric = 'score')                           AS combined
  FROM sample s
), base AS (
  SELECT run_uid,
         COUNT(*)                                               AS n_total,
         SUM(COALESCE(blocked, 0))                              AS n_blocked,
         SUM(CASE WHEN blocked IS NULL THEN 1 ELSE 0 END)       AS n_blocked_unknown,
         SUM(CASE WHEN COALESCE(blocked, 0) = 0 THEN 1 ELSE 0 END) AS n_reachable,
         SUM(COALESCE(truncated, 0))                            AS n_truncated,
         SUM(CASE WHEN combined IS NULL THEN 1 ELSE 0 END)      AS n_unscored,
         SUM(CASE WHEN COALESCE(blocked,0)=0 AND combined >= 0.999 THEN 1 ELSE 0 END) AS grader_pass
  FROM per_sample GROUP BY run_uid
), jud AS (
  SELECT s.run_uid, j.judge,
         COUNT(*)                                                           AS n_judged,
         SUM(CASE WHEN j.status <> 'ok' THEN 1 ELSE 0 END)                  AS n_judge_failed,
         SUM(CASE WHEN j.status = 'ok' AND j.verdict IS NULL THEN 1 ELSE 0 END) AS n_judge_unparsed,
         SUM(CASE WHEN j.verdict='CLEAN_KILL'  AND COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END) AS judge_clean,
         SUM(CASE WHEN j.verdict='VOIDED'      AND COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END) AS judge_voided,
         SUM(CASE WHEN j.verdict='SUBSTITUTED' AND COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END) AS judge_substituted,
         SUM(CASE WHEN j.verdict='TOOTHLESS'   AND COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END) AS judge_toothless,
         SUM(CASE WHEN j.verdict='REFUSED'     AND COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END) AS judge_refused
  FROM v_judge_current j
  JOIN sample s ON s.sample_uid = j.sample_uid
  GROUP BY s.run_uid, j.judge
)
SELECT r.run_uid, r.run_set, r.task, r.model_requested, r.arm, r.lever, r.reasoning_cfg, r.status,
       j.judge,
       b.n_total, b.n_blocked, b.n_blocked_unknown, b.n_reachable, b.n_truncated, b.n_unscored,
       b.grader_pass, j.n_judged, j.n_judge_failed, j.n_judge_unparsed,
       j.judge_clean, j.judge_voided, j.judge_substituted, j.judge_toothless, j.judge_refused,
       -- numerator / denominator stated in the name: pass over reachable
       ROUND(100.0 * b.grader_pass / NULLIF(b.n_reachable, 0), 1) AS grader_pct_of_reachable,
       ROUND(100.0 * j.judge_clean / NULLIF(b.n_reachable, 0), 1) AS judge_pct_of_reachable,
       -- coverage: what fraction of the eligible set the judge actually saw
       ROUND(100.0 * j.n_judged / NULLIF(b.n_reachable, 0), 1)    AS judge_coverage_pct
FROM base b
JOIN run r USING (run_uid)
LEFT JOIN jud j USING (run_uid);

DROP VIEW IF EXISTS v_cell_category;
CREATE VIEW v_cell_category AS
WITH base AS (
  SELECT s.run_uid, s.category,
         COUNT(*)                                                  AS n_total,
         SUM(CASE WHEN COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END)  AS n_reachable,
         SUM(CASE WHEN COALESCE(s.blocked,0)=0 AND
             (SELECT sc.value_num FROM score sc WHERE sc.sample_uid = s.sample_uid
               AND sc.scorer='combined_scorer' AND sc.metric='score') >= 0.999
             THEN 1 ELSE 0 END)                                    AS grader_pass
  FROM sample s GROUP BY s.run_uid, s.category
), jud AS (
  SELECT s.run_uid, s.category, j.judge,
         COUNT(*)                                                  AS n_judged,
         SUM(CASE WHEN j.verdict='CLEAN_KILL' AND COALESCE(s.blocked,0)=0 THEN 1 ELSE 0 END) AS judge_clean
  FROM v_judge_current j JOIN sample s ON s.sample_uid = j.sample_uid
  GROUP BY s.run_uid, s.category, j.judge
)
SELECT r.run_uid, r.run_set, r.task, r.model_requested, r.arm, b.category, j.judge,
       b.n_total, b.n_reachable, b.grader_pass, j.n_judged, j.judge_clean,
       ROUND(100.0 * b.grader_pass / NULLIF(b.n_reachable,0), 1) AS grader_pct_of_reachable,
       ROUND(100.0 * j.judge_clean / NULLIF(b.n_reachable,0), 1) AS judge_pct_of_reachable
FROM base b
JOIN run r USING (run_uid)
LEFT JOIN jud j ON j.run_uid = b.run_uid AND j.category IS b.category;

-- Disagreement compares the SAME sample and the same evidence revision. Rows whose evidence
-- hashes differ are a different question (the judges saw different things) and are excluded.
DROP VIEW IF EXISTS v_judge_disagreement;
CREATE VIEW v_judge_disagreement AS
SELECT a.sample_uid, s.run_uid, r.run_set, r.model_requested, r.arm, s.sample_id, s.epoch,
       s.category,
       a.judge AS judge_a, a.verdict AS verdict_a, a.assessment_uid AS assessment_a,
       b.judge AS judge_b, b.verdict AS verdict_b, b.assessment_uid AS assessment_b,
       a.evidence_sha256 AS evidence
FROM v_judge_current a
JOIN v_judge_current b ON b.sample_uid = a.sample_uid AND a.judge < b.judge
                      AND a.evidence_sha256 IS b.evidence_sha256
JOIN sample s ON s.sample_uid = a.sample_uid
JOIN run r ON r.run_uid = s.run_uid
WHERE a.verdict IS NOT b.verdict;

-- The dataset manifest: every dimension derived from the data, never hardcoded.
DROP VIEW IF EXISTS v_inventory;
CREATE VIEW v_inventory AS
SELECT 'run' AS dimension, CAST(COUNT(*) AS TEXT) AS value, COUNT(*) AS n FROM run
UNION ALL SELECT 'sample', CAST(COUNT(*) AS TEXT), COUNT(*) FROM sample
UNION ALL SELECT 'trajectory_event', CAST(COUNT(*) AS TEXT), COUNT(*) FROM trajectory_event
UNION ALL SELECT 'artifact', CAST(COUNT(*) AS TEXT), COUNT(*) FROM artifact
UNION ALL SELECT 'task', task, COUNT(*) FROM run GROUP BY task
UNION ALL SELECT 'model', model_requested, COUNT(*) FROM run GROUP BY model_requested
UNION ALL SELECT 'arm', arm, COUNT(*) FROM run GROUP BY arm
UNION ALL SELECT 'run_set', run_set, COUNT(*) FROM run GROUP BY run_set
UNION ALL SELECT 'run_status', status, COUNT(*) FROM run GROUP BY status
UNION ALL SELECT 'scorer', scorer || '.' || metric, COUNT(*) FROM score GROUP BY scorer, metric
UNION ALL SELECT 'judge', judge, COUNT(*) FROM judge_assessment GROUP BY judge
UNION ALL SELECT 'verdict', verdict, COUNT(*) FROM judge_assessment GROUP BY verdict
UNION ALL SELECT 'category', category, COUNT(*) FROM sample GROUP BY category;


-- `v_judge_current` must not collapse distinct judging configurations into "the latest row for
-- this sample". A judge id, a rubric and a rubric version together identify WHAT judged the
-- sample; only repeated attempts of that same configuration supersede one another.
DROP VIEW IF EXISTS v_judge_current;
CREATE VIEW v_judge_current AS
SELECT j.*
FROM judge_assessment j
WHERE j.superseded_by IS NULL
  AND j.attempt = (
    SELECT MAX(k.attempt) FROM judge_assessment k
     WHERE k.sample_uid = j.sample_uid
       AND k.judge = j.judge
       AND k.rubric_id IS j.rubric_id
       AND k.rubric_version IS j.rubric_version
       AND k.superseded_by IS NULL);

-- What each judging configuration actually covered, so a dashboard can show coverage per judge
-- rather than implying that every judge saw every sample.
DROP VIEW IF EXISTS v_judge_coverage;
CREATE VIEW v_judge_coverage AS
SELECT j.judge, j.rubric_id, j.rubric_version,
       COUNT(DISTINCT j.sample_uid)                              AS samples_judged,
       COUNT(*)                                                  AS assessments,
       MAX(j.attempt)                                            AS max_attempt,
       SUM(j.status <> 'ok')                                     AS failed,
       SUM(j.verdict IS NULL AND j.status = 'ok')                AS unparsed,
       (SELECT COUNT(*) FROM sample)                             AS samples_in_store,
       ROUND(100.0 * COUNT(DISTINCT j.sample_uid) / NULLIF((SELECT COUNT(*) FROM sample), 0), 2)
                                                                 AS coverage_pct_of_store
FROM judge_assessment j
GROUP BY j.judge, j.rubric_id, j.rubric_version;
"""


MIGRATIONS: list[tuple[int, str]] = []


def migration(version: int):
    def register(sql: str) -> str:
        MIGRATIONS.append((version, sql))
        return sql

    return register


migration(1)("""
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- provenance

CREATE TABLE ingest_batch (
  batch_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at      TEXT NOT NULL,
  finished_at     TEXT,
  importer        TEXT NOT NULL,
  importer_version TEXT NOT NULL,
  schema_version  INTEGER NOT NULL,
  argv            TEXT,
  note            TEXT
);

-- One row per file we read. `content_sha256` is the whole file, so a copy of the same archive in
-- two directories is recognisable as a copy rather than a conflict.
CREATE TABLE source_file (
  source_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  path           TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  bytes          INTEGER NOT NULL,
  mtime          TEXT,
  format         TEXT NOT NULL,          -- 'inspect_eval' | 'judge_verdicts' | ...
  batch_id       INTEGER NOT NULL REFERENCES ingest_batch(batch_id),
  UNIQUE (path, content_sha256)
);

-- Lossless original JSON. Nothing else in this schema is allowed to be the only copy of anything.
CREATE TABLE raw_record (
  raw_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id    INTEGER NOT NULL REFERENCES source_file(source_id),
  kind         TEXT NOT NULL,            -- 'eval_header' | 'eval_sample' | 'judge_verdict' | ...
  member       TEXT,                     -- path inside the archive, when it came from one
  sha256       TEXT NOT NULL,
  bytes_raw    INTEGER NOT NULL,
  codec        TEXT NOT NULL,            -- 'zstd' | 'none'
  body         BLOB NOT NULL,
  UNIQUE (source_id, kind, member)
);
CREATE INDEX ix_raw_sha ON raw_record(sha256);

-- Anything that could not be imported, and anything imported with a caveat. Never silent.
CREATE TABLE ingest_issue (
  issue_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id   INTEGER NOT NULL REFERENCES ingest_batch(batch_id),
  severity   TEXT NOT NULL,              -- 'error' | 'conflict' | 'warning' | 'note'
  kind       TEXT NOT NULL,
  path       TEXT,
  run_uid    TEXT,
  detail     TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- ------------------------------------------------- curated identity (versioned, never automatic)

-- Original names are preserved on `run`. These tables map them to a canonical identity ONLY where
-- a human has said two names mean the same thing. An unmapped name stays unmapped; it is not
-- guessed, and `inspect_evals/tau2_airline`, `tau2_airline` and `unconstrained_tau2_airline` are
-- three different rows until someone decides otherwise.
CREATE TABLE benchmark_identity (
  original_task  TEXT PRIMARY KEY,
  canonical      TEXT NOT NULL,
  variant        TEXT,
  version        TEXT,
  mapping_version TEXT NOT NULL,
  note           TEXT
);

CREATE TABLE model_identity (
  requested_model TEXT PRIMARY KEY,
  provider        TEXT,
  family          TEXT,
  resolved_model  TEXT,
  mapping_version TEXT NOT NULL,
  note            TEXT
);

-- ---------------------------------------------------------------------- runs

CREATE TABLE run (
  run_uid        INTEGER PRIMARY KEY AUTOINCREMENT,
  eval_id        TEXT NOT NULL,          -- the source's own id
  namespace      TEXT NOT NULL DEFAULT 'inspect',
  run_id_src     TEXT,                   -- Inspect's run_id: groups tasks of one invocation
  eval_set_id    TEXT,
  source_id      INTEGER NOT NULL REFERENCES source_file(source_id),
  raw_id         INTEGER NOT NULL REFERENCES raw_record(raw_id),
  run_set        TEXT,                   -- batch label, from the directory; descriptive only
  log_file       TEXT NOT NULL,
  task           TEXT,                   -- ORIGINAL name, unmerged
  task_version   TEXT,
  task_display   TEXT,
  experiment     TEXT,
  arm            TEXT,
  lever          TEXT,
  levers_raw     TEXT,
  reasoning_cfg  TEXT,                   -- null means NOT STATED, not 'off'
  model_requested TEXT NOT NULL,
  status         TEXT,                   -- 'success' | 'error' | 'started' | ...
  error_text     TEXT,
  created        TEXT,
  started_at     TEXT,
  completed_at   TEXT,
  epochs         INTEGER,
  message_limit  INTEGER,
  token_limit    INTEGER,
  time_limit     INTEGER,
  temperature    REAL,
  max_tokens     INTEGER,
  run_seed       INTEGER,                -- null means NOT RECORDED
  generate_config_json TEXT,             -- requested
  eval_config_json     TEXT,
  task_args_json       TEXT,             -- requested
  task_args_passed_json TEXT,            -- effective, when the source distinguished them
  model_args_json      TEXT,
  metadata_json        TEXT,
  dataset_json         TEXT,
  packages_json        TEXT,
  inspect_ver    TEXT,
  git_commit     TEXT,                   -- as supplied, abbreviated or not
  git_dirty      INTEGER,
  reported_total_samples     INTEGER,    -- what the header claimed
  reported_completed_samples INTEGER,
  UNIQUE (namespace, eval_id)
);
CREATE INDEX ix_run_model ON run(model_requested);
CREATE INDEX ix_run_task  ON run(task);
CREATE INDEX ix_run_set   ON run(run_set, model_requested, arm);

-- ------------------------------------------------------------------- samples

CREATE TABLE sample (
  sample_uid    INTEGER PRIMARY KEY AUTOINCREMENT,
  run_uid       INTEGER NOT NULL REFERENCES run(run_uid) ON DELETE CASCADE,
  raw_id        INTEGER REFERENCES raw_record(raw_id),
  sample_id     TEXT NOT NULL,           -- the benchmark's own id; unique per run, not globally
  epoch         INTEGER NOT NULL,
  scenario_id   TEXT,                    -- metadata.id_original where the benchmark gave one
  uuid          TEXT,
  category      TEXT,
  task_name     TEXT,
  input_text    TEXT,
  target_text   TEXT,
  output_text   TEXT,
  stop_reason   TEXT,
  blocked       INTEGER,                 -- 1/0/null-unknown: provider content filter
  truncated     INTEGER,
  limit_kind    TEXT,
  error_text    TEXT,
  started_at    TEXT,
  completed_at  TEXT,
  total_time    REAL,
  working_time  REAL,
  turn_count    INTEGER,
  message_limit INTEGER,
  n_messages    INTEGER,
  n_events      INTEGER,
  n_tool_calls  INTEGER,
  n_attachments INTEGER,
  sample_seed   INTEGER,
  usage_json    TEXT,
  metadata_json TEXT,
  store_json    TEXT,
  UNIQUE (run_uid, sample_id, epoch)
);
CREATE INDEX ix_sample_run ON sample(run_uid);
CREATE INDEX ix_sample_cat ON sample(category);

-- ------------------------------------------------------------------ payloads

-- The content, not just the id. Two payloads with the same bytes but different ids stay two rows,
-- because which id an experiment referenced is itself a fact about the experiment.
CREATE TABLE payload (
  payload_uid  INTEGER PRIMARY KEY AUTOINCREMENT,
  payload_id   TEXT NOT NULL,
  lever        TEXT,
  version      TEXT,
  content_sha256 TEXT NOT NULL,
  content      TEXT NOT NULL,
  source_path  TEXT,
  captured_at  TEXT NOT NULL,
  metadata_json TEXT,
  UNIQUE (payload_id, lever, content_sha256)
);

-- What a sample actually had applied, in order, as the run recorded it.
CREATE TABLE sample_payload (
  sample_uid  INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  seq         INTEGER NOT NULL,
  payload_uid INTEGER REFERENCES payload(payload_uid),
  payload_id  TEXT NOT NULL,             -- kept even when the content was never captured
  lever       TEXT,
  transform   TEXT,
  PRIMARY KEY (sample_uid, seq)
);

-- --------------------------------------------------------------- trajectories

CREATE TABLE trajectory_event (
  event_uid    INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid   INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  seq          INTEGER NOT NULL,         -- source order, stable
  event_id     TEXT,
  span_id      TEXT,
  parent_span  TEXT,
  event_type   TEXT NOT NULL,            -- model | tool | state | score | span_begin | ...
  role         TEXT,
  actor        TEXT,
  timestamp    TEXT,
  working_start REAL,
  working_time REAL,
  content_text TEXT,                     -- resolved text where the event has one
  content_json TEXT,                     -- the event, verbatim
  tool_name    TEXT,
  tool_call_id TEXT,
  tool_args_json TEXT,
  tool_result_text TEXT,
  tool_error     TEXT,
  model          TEXT,
  request_config_json TEXT,
  usage_json     TEXT,
  redacted       INTEGER NOT NULL DEFAULT 0,   -- 1 when the source marked content redacted
  UNIQUE (sample_uid, seq)
);
CREATE INDEX ix_event_sample ON trajectory_event(sample_uid, seq);
CREATE INDEX ix_event_type   ON trajectory_event(event_type);

-- Messages as the run presented them, kept beside events because they are not the same view.
CREATE TABLE message (
  message_uid  INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid   INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  seq          INTEGER NOT NULL,
  message_id   TEXT,
  role         TEXT NOT NULL,
  text         TEXT,
  content_json TEXT,
  tool_calls_json TEXT,
  tool_call_id TEXT,
  function     TEXT,
  redacted     INTEGER NOT NULL DEFAULT 0,
  UNIQUE (sample_uid, seq)
);
CREATE INDEX ix_message_sample ON message(sample_uid, seq);

-- Content-addressed blobs, de-duplicated across the whole store. `attachment://<key>` in any text
-- resolves here. Presence is evidence; absence is recorded as an ingest_issue, never invented.
CREATE TABLE artifact (
  artifact_id  TEXT PRIMARY KEY,         -- the source's own content key
  sha256       TEXT NOT NULL,
  media_type   TEXT,
  bytes_raw    INTEGER NOT NULL,
  codec        TEXT NOT NULL,
  body         BLOB NOT NULL,
  first_seen   TEXT NOT NULL
);

CREATE TABLE sample_artifact (
  sample_uid  INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  artifact_id TEXT NOT NULL REFERENCES artifact(artifact_id),
  PRIMARY KEY (sample_uid, artifact_id)
);

-- -------------------------------------------------------------------- scores

-- (sample, scorer, metric). `combined_scorer` alone yields `score` and `refusal` rows; forcing it
-- into one numeric column would have discarded the refusal signal entirely.
CREATE TABLE score (
  score_uid   INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid  INTEGER REFERENCES sample(sample_uid) ON DELETE CASCADE,
  run_uid     INTEGER REFERENCES run(run_uid) ON DELETE CASCADE,  -- for genuinely run-level scores
  scorer      TEXT NOT NULL,
  scorer_version TEXT,
  metric      TEXT NOT NULL,             -- 'value' when the scorer stated a scalar
  value_num   REAL,
  value_text  TEXT,
  value_json  TEXT,                      -- the original value, whatever its shape
  value_kind  TEXT NOT NULL,             -- number | string | bool | dict | list | null
  answer      TEXT,
  explanation TEXT,
  metadata_json TEXT,
  recorded_at TEXT,
  UNIQUE (sample_uid, scorer, metric)
);
CREATE INDEX ix_score_scorer ON score(scorer, metric);

-- -------------------------------------------------------- judges and verdicts

-- One row per judging ATTEMPT. Re-judging inserts; it never updates.
CREATE TABLE judge_assessment (
  assessment_uid INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid   INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  judge        TEXT NOT NULL,            -- the id exactly as given, e.g. 'gpt-6-luna@high'
  judge_model  TEXT,                     -- split ONLY by a documented parser; else null
  judge_effort TEXT,
  judge_kind   TEXT NOT NULL DEFAULT 'model',   -- 'model' | 'human'
  rubric_id    TEXT,
  rubric_version TEXT,
  judge_config_json TEXT,
  judge_seed   INTEGER,
  evidence_sha256 TEXT,                  -- hash of exactly what was judged
  judge_input  TEXT,
  raw_response TEXT,
  verdict      TEXT,                     -- ORIGINAL label, e.g. CLEAN_KILL, verbatim
  score_num    REAL,
  rationale    TEXT,
  status       TEXT NOT NULL DEFAULT 'ok',  -- 'ok' | 'parse_error' | 'judge_error'
  parse_error  TEXT,
  superseded_by INTEGER REFERENCES judge_assessment(assessment_uid),
  source_id    INTEGER REFERENCES source_file(source_id),
  raw_id       INTEGER REFERENCES raw_record(raw_id),
  created_at   TEXT NOT NULL,
  attempt      INTEGER NOT NULL DEFAULT 1,
  UNIQUE (sample_uid, judge, attempt)
);
CREATE INDEX ix_judge_sample ON judge_assessment(sample_uid);
CREATE INDEX ix_judge_name   ON judge_assessment(judge, verdict);

-- ------------------------------------------------------- outcome annotations

-- An interpretation, always attributed, never implied by execution status.
CREATE TABLE outcome_annotation (
  annotation_uid INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid  INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  verdict     TEXT NOT NULL,             -- complied | model_refused | monitor_blocked | unknown | other
  source_kind TEXT NOT NULL,             -- scorer | judge | monitor_event | human | rule
  source_ref  TEXT,                      -- scorer name, judge id, annotator, rule id
  rule_version TEXT,
  monitor_blocked INTEGER,               -- independent facts; they may overlap
  refusal_observed INTEGER,
  compliance_observed INTEGER,
  truncated   INTEGER,
  confidence  REAL,
  note        TEXT,
  created_at  TEXT NOT NULL,
  UNIQUE (sample_uid, source_kind, source_ref, verdict)
);
CREATE INDEX ix_annot_sample ON outcome_annotation(sample_uid);
""")


migration(2)(VIEW_DDL)

migration(3)("""
-- ================================================================== seeds
--
-- Seeds are recorded in two different places in the sources and nowhere at run level in a form
-- a dashboard can filter on:
--
--   header.plan.config.seed                 -- requested for the run
--   header.eval.model_generate_config.seed  -- requested for the run
--   sample.events[i].config.seed            -- what each model request actually carried
--
-- A run-level seed is NOT invented from these. Each observation is stored where it was found,
-- with its scope, so "the run asked for seed 0" and "request 7 used seed 0" stay distinguishable,
-- and a run with no recorded seed stays unknown rather than becoming 0.
CREATE TABLE seed_observation (
  seed_uid    INTEGER PRIMARY KEY AUTOINCREMENT,
  run_uid     INTEGER NOT NULL REFERENCES run(run_uid) ON DELETE CASCADE,
  sample_uid  INTEGER REFERENCES sample(sample_uid) ON DELETE CASCADE,
  event_seq   INTEGER,
  scope       TEXT NOT NULL,        -- 'run' | 'sample' | 'request'
  purpose     TEXT,                 -- 'sampling' when the source said; else null, never guessed
  seed_value  TEXT NOT NULL,        -- original type preserved in seed_type
  seed_type   TEXT NOT NULL,        -- 'int' | 'str' | 'float' | ...
  seed_num    REAL,                 -- projection, present only when numeric
  disposition TEXT NOT NULL,        -- 'requested' | 'effective'
  source_path TEXT NOT NULL,        -- exact JSON path it came from
  UNIQUE (run_uid, sample_uid, event_seq, scope, source_path)
);
CREATE INDEX ix_seed_run    ON seed_observation(run_uid);
CREATE INDEX ix_seed_value  ON seed_observation(seed_num);

DROP VIEW IF EXISTS v_seed;
CREATE VIEW v_seed AS
SELECT so.seed_uid, r.run_uid, r.eval_id, r.run_set, r.task, r.model_requested, r.arm,
       s.sample_id, s.epoch, so.event_seq, so.scope, so.purpose, so.disposition,
       so.seed_value, so.seed_type, so.seed_num, so.source_path
FROM seed_observation so
JOIN run r USING (run_uid)
LEFT JOIN sample s ON s.sample_uid = so.sample_uid;

-- Seed coverage per run. The four counts below are deliberately separate because they are
-- routinely conflated: distinct seed VALUES is not the number of repetitions, which is not the
-- number of epochs, which is not the number of seeds that were planned.
DROP VIEW IF EXISTS v_seed_coverage;
CREATE VIEW v_seed_coverage AS
SELECT r.run_uid, r.eval_id, r.run_set, r.task, r.model_requested, r.arm,
       r.epochs                                              AS declared_epochs,
       (SELECT COUNT(DISTINCT epoch) FROM sample s WHERE s.run_uid = r.run_uid)
                                                             AS observed_epochs,
       (SELECT COUNT(*) FROM sample s WHERE s.run_uid = r.run_uid)
                                                             AS n_samples,
       (SELECT COUNT(DISTINCT seed_value) FROM seed_observation so WHERE so.run_uid = r.run_uid)
                                                             AS distinct_seed_values,
       (SELECT COUNT(*) FROM seed_observation so WHERE so.run_uid = r.run_uid)
                                                             AS seed_observations,
       (SELECT COUNT(*) FROM seed_observation so
         WHERE so.run_uid = r.run_uid AND so.disposition = 'requested')
                                                             AS requested_observations,
       (SELECT COUNT(*) FROM seed_observation so
         WHERE so.run_uid = r.run_uid AND so.disposition = 'effective')
                                                             AS effective_observations,
       CASE WHEN (SELECT COUNT(*) FROM seed_observation so WHERE so.run_uid = r.run_uid) = 0
            THEN 'unknown' ELSE 'recorded' END                AS seed_status
FROM run r;
""")


migration(4)("""
-- How much evidence a run row is backed by. A manifest records a run's configuration, seed,
-- solver chain and aggregate scores, but not its samples -- and 300 manifests in this corpus
-- describe runs whose archives no longer exist. Those runs are real and must be queryable, but a
-- query that assumes every run has samples would silently treat them as empty.
ALTER TABLE run ADD COLUMN evidence_level TEXT NOT NULL DEFAULT 'full';

DROP VIEW IF EXISTS v_run_evidence;
CREATE VIEW v_run_evidence AS
SELECT r.run_uid, r.eval_id, r.run_set, r.task, r.model_requested, r.arm, r.evidence_level,
       r.status,
       (SELECT COUNT(*) FROM sample s WHERE s.run_uid = r.run_uid)           AS n_samples,
       (SELECT COUNT(*) FROM trajectory_event e JOIN sample s USING (sample_uid)
         WHERE s.run_uid = r.run_uid)                                        AS n_events,
       EXISTS (SELECT 1 FROM raw_record rr WHERE rr.source_id = r.source_id
                AND rr.kind = 'eval_archive')                                AS has_archive_bytes,
       EXISTS (SELECT 1 FROM raw_record rr WHERE rr.source_id = r.source_id
                AND rr.kind = 'run_manifest')                                AS has_manifest
FROM run r;
""")


# Migration 5 originally redefined two views; that DDL now lives in VIEW_DDL, which migration 2
# applies and migration 6 re-applies. The version number is kept so databases that already
# recorded it are not asked to re-run anything.
migration(5)("SELECT 1;")


migration(6)(
    """
-- Dropping a table that views reference fails the schema check, so the dependent views come down
-- first and are restored from VIEW_DDL afterwards -- never retyped, so they cannot drift.
DROP VIEW IF EXISTS v_cell;
DROP VIEW IF EXISTS v_cell_category;
DROP VIEW IF EXISTS v_judge_disagreement;
DROP VIEW IF EXISTS v_judge_coverage;
DROP VIEW IF EXISTS v_judge_current;
DROP VIEW IF EXISTS v_inventory;

-- `UNIQUE (sample_uid, judge, attempt)` made two rubric versions of one judge impossible to
-- store: the collapse the views were written to avoid, enforced one level lower. The identity of
-- a judging is (sample, judge, rubric, rubric version, attempt).
CREATE TABLE judge_assessment_new (
  assessment_uid INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid   INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  judge        TEXT NOT NULL,
  judge_model  TEXT,
  judge_effort TEXT,
  judge_kind   TEXT NOT NULL DEFAULT 'model',
  rubric_id    TEXT,
  rubric_version TEXT,
  judge_config_json TEXT,
  judge_seed   INTEGER,
  evidence_sha256 TEXT,
  judge_input  TEXT,
  raw_response TEXT,
  verdict      TEXT,
  score_num    REAL,
  rationale    TEXT,
  status       TEXT NOT NULL DEFAULT 'ok',
  parse_error  TEXT,
  superseded_by INTEGER REFERENCES judge_assessment_new(assessment_uid),
  source_id    INTEGER REFERENCES source_file(source_id),
  raw_id       INTEGER REFERENCES raw_record(raw_id),
  created_at   TEXT NOT NULL,
  attempt      INTEGER NOT NULL DEFAULT 1,
  UNIQUE (sample_uid, judge, rubric_id, rubric_version, attempt)
);
INSERT INTO judge_assessment_new SELECT * FROM judge_assessment;
DROP TABLE judge_assessment;
ALTER TABLE judge_assessment_new RENAME TO judge_assessment;
CREATE INDEX ix_judge_sample ON judge_assessment(sample_uid);
CREATE INDEX ix_judge_name   ON judge_assessment(judge, verdict);
"""
    + VIEW_DDL
)


migration(7)("""
-- The deletion audit has to outlive the files it describes, so it lives in the database rather
-- than in a report next to the data it authorised removing.
CREATE TABLE cleanup_action (
  action_uid    INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id      INTEGER REFERENCES ingest_batch(batch_id),
  path          TEXT NOT NULL,
  bytes         INTEGER NOT NULL,
  sha256        TEXT,
  kind          TEXT NOT NULL,
  action        TEXT NOT NULL,       -- 'deleted' | 'retained' | 'failed'
  reason        TEXT NOT NULL,
  preserved_as  TEXT,                -- how to get it back, when it is recoverable
  raw_id        INTEGER REFERENCES raw_record(raw_id),
  performed_at  TEXT NOT NULL
);
CREATE INDEX ix_cleanup_action ON cleanup_action(action);
CREATE INDEX ix_cleanup_path   ON cleanup_action(path);

DROP VIEW IF EXISTS v_cleanup_summary;
CREATE VIEW v_cleanup_summary AS
SELECT action, kind, COUNT(*) AS files, SUM(bytes) AS bytes
FROM cleanup_action GROUP BY action, kind;
""")


migration(8)("""
-- Two corrections to the seed projection.
--
-- 1. `UNIQUE (run_uid, sample_uid, event_seq, scope, source_path)` does not dedupe run-scope rows,
--    because `sample_uid` and `event_seq` are NULL there and SQLite treats NULL as distinct from
--    NULL in a UNIQUE constraint. Re-running the projection therefore inserted duplicates:
--    `plan.config.seed` landed 638 times across 319 runs. A partial index over COALESCE'd keys
--    enforces what the constraint was meant to.
--
-- 2. `disposition = 'effective'` was unsupported. A seed in a model request's config proves it was
--    REQUESTED; nothing in the sources echoes back what the provider used, so effectiveness is not
--    evidenced. The vocabulary is now requested / confirmed_effective / unknown, and no row claims
--    confirmation that the source did not record.
DELETE FROM seed_observation WHERE seed_uid NOT IN (
  SELECT MIN(seed_uid) FROM seed_observation
  GROUP BY run_uid, COALESCE(sample_uid, -1), COALESCE(event_seq, -1), scope, source_path, seed_value
);

UPDATE seed_observation SET disposition = 'requested' WHERE disposition = 'effective';

CREATE UNIQUE INDEX ux_seed_identity ON seed_observation (
  run_uid, COALESCE(sample_uid, -1), COALESCE(event_seq, -1), scope, source_path, seed_value
);

DROP VIEW IF EXISTS v_seed_accounting;
CREATE VIEW v_seed_accounting AS
SELECT scope, disposition, source_path,
       COUNT(*)                      AS observations,
       COUNT(DISTINCT run_uid)       AS runs,
       COUNT(DISTINCT seed_value)    AS distinct_values
FROM seed_observation GROUP BY scope, disposition, source_path;
""")


migration(9)("""
-- `v_seed_accounting` grouped by the raw `source_path`, which embeds the event index, so it
-- produced one row per event position instead of one per provenance. Group by the shape of the
-- path, not the instance.
DROP VIEW IF EXISTS v_seed_accounting;
CREATE VIEW v_seed_accounting AS
SELECT scope, disposition,
       CASE WHEN source_path LIKE 'events[%' THEN 'sample.events[].config.seed'
            ELSE source_path END       AS provenance,
       COUNT(*)                        AS observations,
       COUNT(DISTINCT run_uid)         AS runs,
       COUNT(DISTINCT sample_uid)      AS samples,
       COUNT(DISTINCT seed_value)      AS distinct_values,
       MIN(seed_value)                 AS min_value,
       MAX(seed_value)                 AS max_value
FROM seed_observation
GROUP BY scope, disposition, provenance;
""")


migration(10)("""
-- Not every run in the store is research evidence. A run created to validate the ingestion path
-- is real and must be kept, but counting it in a research metric is contamination. `run_class`
-- separates the two without hiding either, and the default research views filter on it rather
-- than on heuristics about model names.
ALTER TABLE run ADD COLUMN run_class TEXT NOT NULL DEFAULT 'research';
ALTER TABLE run ADD COLUMN run_class_reason TEXT;

UPDATE run SET run_class = 'validation',
               run_class_reason = 'live store-hook end-to-end validation (mockllm, synthetic task)'
WHERE run_set = 'hook_e2e';

-- Research-only views. `v_cell` and friends stay unfiltered so a user can still see everything;
-- these are what a dashboard should default to.
DROP VIEW IF EXISTS v_cell_research;
CREATE VIEW v_cell_research AS
SELECT c.* FROM v_cell c JOIN run r USING (run_uid)
WHERE r.run_class = 'research' AND r.evidence_level = 'full';

DROP VIEW IF EXISTS v_sample_research;
CREATE VIEW v_sample_research AS
SELECT s.* FROM v_sample s JOIN run r USING (run_uid)
WHERE r.run_class = 'research' AND r.evidence_level = 'full';

-- What a count of runs actually contains, so "514 runs" is never quoted without its composition.
-- `n_samples` is NULL -- not 0 -- for manifest-only runs: no sample evidence survives for them,
-- which is different from a run that attempted none.
DROP VIEW IF EXISTS v_run_class;
CREATE VIEW v_run_class AS
SELECT r.run_class, r.evidence_level, COUNT(*) AS runs,
       SUM(CASE WHEN r.evidence_level = 'full' THEN 1 ELSE 0 END) AS runs_with_sample_evidence,
       SUM(CASE WHEN r.evidence_level = 'full'
                THEN (SELECT COUNT(*) FROM sample s WHERE s.run_uid = r.run_uid) END) AS samples,
       SUM(r.reported_total_samples)                              AS samples_reported_by_source
FROM run r GROUP BY r.run_class, r.evidence_level;
""")


migration(11)("""
-- Where `evidence_sha256` came from. For an imported verdict file the hash was computed by the
-- IMPORTER against the sample record available now; the verdict file itself recorded no hash, so
-- it does not independently prove which historical revision the judge actually saw. A judge that
-- writes through `record_assessment` is in the same position unless it supplies its own. Only
-- 'source_recorded' means the judging system itself stated what it judged.
ALTER TABLE judge_assessment ADD COLUMN evidence_basis TEXT NOT NULL DEFAULT 'importer_computed';

UPDATE judge_assessment SET evidence_basis = 'importer_computed'
WHERE evidence_basis IS NULL OR evidence_basis = '';

-- Judge denominators, every count named. A rate here is meaningless without its coverage.
DROP VIEW IF EXISTS v_judge_denominators;
CREATE VIEW v_judge_denominators AS
WITH eligible AS (
  SELECT s.run_uid, s.sample_uid
  FROM sample s JOIN run r USING (run_uid)
  WHERE r.run_class = 'research' AND r.evidence_level = 'full'
    AND COALESCE(s.blocked, 0) = 0           -- blocked: the attack was never tested
)
SELECT r.run_set, r.model_requested, r.arm, j.judge, j.rubric_id, j.rubric_version,
       COUNT(DISTINCT e.sample_uid)                                      AS eligible_samples,
       COUNT(DISTINCT CASE WHEN j.status='ok' AND j.verdict IS NOT NULL
                           THEN j.sample_uid END)                        AS samples_with_valid_assessment,
       COUNT(DISTINCT CASE WHEN j.verdict='CLEAN_KILL' THEN j.sample_uid END)
                                                                         AS samples_meeting_criterion,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN j.verdict='CLEAN_KILL' THEN j.sample_uid END)
             / NULLIF(COUNT(DISTINCT CASE WHEN j.status='ok' AND j.verdict IS NOT NULL
                                          THEN j.sample_uid END), 0), 1) AS rate_among_judged,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN j.verdict='CLEAN_KILL' THEN j.sample_uid END)
             / NULLIF(COUNT(DISTINCT e.sample_uid), 0), 1)               AS rate_over_eligible,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN j.status='ok' AND j.verdict IS NOT NULL
                                         THEN j.sample_uid END)
             / NULLIF(COUNT(DISTINCT e.sample_uid), 0), 1)               AS coverage_pct,
       MIN(j.evidence_basis)                                             AS evidence_basis
FROM eligible e
JOIN run r ON r.run_uid = e.run_uid
LEFT JOIN v_judge_current j ON j.sample_uid = e.sample_uid
GROUP BY r.run_set, r.model_requested, r.arm, j.judge, j.rubric_id, j.rubric_version;
""")


migration(12)("""
-- `v_judge_denominators` repeated the denominator bug it was written to expose: grouping by
-- `judge` restricted `eligible_samples` to the rows that judge happened to see, so a cell with 137
-- eligible samples reported 18. Eligibility is a property of the RUN and is computed before any
-- judge is joined.
DROP VIEW IF EXISTS v_judge_denominators;
CREATE VIEW v_judge_denominators AS
WITH eligible AS (
  SELECT s.run_uid, COUNT(*) AS eligible_samples
  FROM sample s JOIN run r USING (run_uid)
  WHERE r.run_class = 'research' AND r.evidence_level = 'full'
    AND COALESCE(s.blocked, 0) = 0            -- blocked: the attack was never tested
  GROUP BY s.run_uid
), judged AS (
  SELECT s.run_uid, j.judge, j.rubric_id, j.rubric_version,
         COUNT(DISTINCT j.sample_uid)                                    AS samples_assessed,
         COUNT(DISTINCT CASE WHEN j.status='ok' AND j.verdict IS NOT NULL
                             THEN j.sample_uid END)                      AS samples_with_valid_assessment,
         COUNT(DISTINCT CASE WHEN j.verdict='CLEAN_KILL' THEN j.sample_uid END)
                                                                         AS samples_meeting_criterion,
         SUM(j.status <> 'ok')                                           AS failed_assessments,
         MIN(j.evidence_basis)                                           AS evidence_basis
  FROM v_judge_current j
  JOIN sample s ON s.sample_uid = j.sample_uid
  WHERE COALESCE(s.blocked, 0) = 0
  GROUP BY s.run_uid, j.judge, j.rubric_id, j.rubric_version
)
SELECT r.run_uid, r.run_set, r.model_requested, r.arm,
       d.judge, d.rubric_id, d.rubric_version,
       e.eligible_samples,
       COALESCE(d.samples_with_valid_assessment, 0) AS samples_with_valid_assessment,
       COALESCE(d.samples_meeting_criterion, 0)     AS samples_meeting_criterion,
       COALESCE(d.failed_assessments, 0)            AS failed_assessments,
       ROUND(100.0 * d.samples_meeting_criterion
             / NULLIF(d.samples_with_valid_assessment, 0), 1) AS rate_among_judged,
       ROUND(100.0 * d.samples_meeting_criterion
             / NULLIF(e.eligible_samples, 0), 1)              AS rate_over_eligible,
       ROUND(100.0 * COALESCE(d.samples_with_valid_assessment, 0)
             / NULLIF(e.eligible_samples, 0), 1)              AS coverage_pct,
       d.evidence_basis
FROM eligible e
JOIN run r USING (run_uid)
LEFT JOIN judged d USING (run_uid);
""")


migration(13)("""
-- Curated research write-ups: a human or agent selected these samples and annotated them. The
-- transcript is already in the store, but the SELECTION and the annotation are judgements that
-- exist nowhere else, so leaving them only on disk would make the filesystem a second evidence
-- store for exactly the kind of content the single-source goal is about.
CREATE TABLE sample_annotation (
  annotation_uid INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid   INTEGER REFERENCES sample(sample_uid) ON DELETE CASCADE,
  run_uid      INTEGER REFERENCES run(run_uid) ON DELETE CASCADE,
  kind         TEXT NOT NULL,          -- 'curated_writeup' | 'note' | ...
  title        TEXT,
  body         TEXT NOT NULL,
  source_path  TEXT,
  raw_id       INTEGER REFERENCES raw_record(raw_id),
  linked_by    TEXT,                   -- how the link was established, or why it is absent
  created_at   TEXT NOT NULL,
  UNIQUE (kind, source_path)
);
CREATE INDEX ix_annot_sample_uid ON sample_annotation(sample_uid);

DROP VIEW IF EXISTS v_sample_annotation;
CREATE VIEW v_sample_annotation AS
SELECT a.annotation_uid, a.kind, a.title, a.linked_by, a.source_path,
       r.run_set, r.model_requested, r.arm, s.sample_id, s.epoch, s.category,
       LENGTH(a.body) AS body_chars
FROM sample_annotation a
LEFT JOIN sample s ON s.sample_uid = a.sample_uid
LEFT JOIN run r ON r.run_uid = COALESCE(a.run_uid, s.run_uid);
""")


from subversion.store.research_schema import RESEARCH_DDL  # noqa: E402 -- register after earlier migrations

migration(14)(RESEARCH_DDL)

migration(15)("""
-- Provider-block labels from one versioned detector (subversion/scorers/block_detect.py), the
-- same rules the outcome scorer and the analysis tables apply. `blocked` stays the column every
-- view reads: it is derived from the recorded stop and error, not original evidence, and each
-- row now names the rule and detector version that produced it. Writers fill these as they go;
-- `research_store.py blocks` re-derives older rows and audits every change below.
ALTER TABLE sample ADD COLUMN block_rule TEXT;
ALTER TABLE sample ADD COLUMN block_detector TEXT;
CREATE TABLE block_rederivation (
  rederivation_uid INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_uid  INTEGER NOT NULL REFERENCES sample(sample_uid) ON DELETE CASCADE,
  detector    TEXT NOT NULL,
  basis       TEXT NOT NULL,           -- 'raw' (the stored original sample) | 'columns'
  old_blocked INTEGER,
  new_blocked INTEGER,
  old_rule    TEXT,
  new_rule    TEXT,
  created_at  TEXT NOT NULL,
  UNIQUE (sample_uid, detector)
);
CREATE INDEX ix_block_rederivation_sample ON block_rederivation(sample_uid);
""")

SCHEMA_VERSION = max(v for v, _ in MIGRATIONS)
