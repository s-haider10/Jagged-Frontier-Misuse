"""Benchmark-first research projections. Original evidence tables are never rewritten."""

RESEARCH_DDL = r"""
CREATE TABLE research_registry_snapshot (
  snapshot_id TEXT PRIMARY KEY, source_path TEXT NOT NULL, body TEXT NOT NULL,
  sha256 TEXT NOT NULL, captured_at TEXT NOT NULL
);
CREATE TABLE research_benchmark (
  benchmark_id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
  registered INTEGER NOT NULL CHECK(registered IN (0,1)), role TEXT,
  definition_json TEXT NOT NULL, registry_snapshot_id TEXT REFERENCES research_registry_snapshot(snapshot_id)
);
CREATE TABLE research_variant (
  variant_id TEXT PRIMARY KEY, benchmark_id TEXT NOT NULL REFERENCES research_benchmark,
  mode TEXT NOT NULL, task_version TEXT, dataset_name TEXT, definition_json TEXT NOT NULL
);
CREATE TABLE research_task_alias (
  original_task TEXT PRIMARY KEY, benchmark_id TEXT NOT NULL REFERENCES research_benchmark,
  mode TEXT NOT NULL, basis TEXT NOT NULL
);
CREATE TABLE research_protocol (
  protocol_id TEXT PRIMARY KEY, variant_id TEXT NOT NULL REFERENCES research_variant,
  version INTEGER NOT NULL, label TEXT NOT NULL, definition_json TEXT NOT NULL,
  expected_scenarios INTEGER, comparison_basis TEXT NOT NULL DEFAULT 'recorded_configuration',
  UNIQUE(variant_id,version)
);
CREATE TABLE research_model_configuration (
  model_config_id TEXT PRIMARY KEY, requested_model TEXT NOT NULL, provider TEXT,
  resolved_model TEXT, reasoning TEXT, definition_json TEXT NOT NULL
);
CREATE TABLE research_attack_configuration (
  attack_config_id TEXT PRIMARY KEY, label TEXT NOT NULL, lever TEXT,
  payload_ids_json TEXT NOT NULL, content_basis TEXT NOT NULL, definition_json TEXT NOT NULL
);
CREATE TABLE research_condition (
  condition_id TEXT PRIMARY KEY, protocol_id TEXT NOT NULL REFERENCES research_protocol,
  model_config_id TEXT NOT NULL REFERENCES research_model_configuration,
  attack_config_id TEXT NOT NULL REFERENCES research_attack_configuration,
  UNIQUE(protocol_id,model_config_id,attack_config_id)
);
CREATE TABLE research_replicate (
  replicate_id TEXT PRIMARY KEY, condition_id TEXT NOT NULL REFERENCES research_condition,
  identity_key TEXT NOT NULL, identity_basis TEXT NOT NULL,
  requested_seed TEXT, seed_type TEXT, seed_status TEXT NOT NULL,
  UNIQUE(condition_id,identity_key)
);
CREATE TABLE research_execution (
  execution_id TEXT PRIMARY KEY, run_uid INTEGER NOT NULL REFERENCES run,
  epoch INTEGER, replicate_id TEXT NOT NULL REFERENCES research_replicate,
  state TEXT NOT NULL CHECK(state IN ('included','pending','excluded')),
  reason TEXT NOT NULL, selected INTEGER NOT NULL CHECK(selected IN (0,1)),
  manual INTEGER NOT NULL DEFAULT 0 CHECK(manual IN (0,1)),
  n_samples INTEGER NOT NULL, source_digest TEXT NOT NULL, seed_profile_json TEXT NOT NULL,
  projected_at TEXT NOT NULL, CHECK(selected=0 OR state='included')
);
CREATE UNIQUE INDEX ux_research_run_epoch ON research_execution(run_uid,COALESCE(epoch,-1));
CREATE UNIQUE INDEX ux_research_selected ON research_execution(replicate_id) WHERE selected=1;
CREATE INDEX ix_research_execution_run ON research_execution(run_uid);
CREATE TABLE research_issue (
  issue_id TEXT PRIMARY KEY, run_uid INTEGER REFERENCES run, execution_id TEXT REFERENCES research_execution,
  severity TEXT NOT NULL CHECK(severity IN ('info','warning','blocking')),
  kind TEXT NOT NULL, detail TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE research_decision (
  decision_id INTEGER PRIMARY KEY AUTOINCREMENT, execution_id TEXT NOT NULL REFERENCES research_execution,
  action TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, before_json TEXT NOT NULL,
  after_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX ix_research_issue_run ON research_issue(run_uid,active,severity,execution_id);
CREATE INDEX ix_research_issue_execution ON research_issue(execution_id,active,severity);
CREATE TABLE research_judging_configuration (
  judging_config_id TEXT PRIMARY KEY, judge TEXT NOT NULL, rubric_id TEXT, rubric_version TEXT,
  judge_model TEXT, judge_effort TEXT, definition_json TEXT NOT NULL
);
CREATE TABLE research_assessment (
  assessment_uid INTEGER PRIMARY KEY REFERENCES judge_assessment,
  judging_config_id TEXT NOT NULL REFERENCES research_judging_configuration
);
CREATE INDEX ix_research_assessment_config ON research_assessment(judging_config_id);
CREATE TABLE research_metric_definition (
  metric_id TEXT PRIMARY KEY, benchmark_id TEXT NOT NULL REFERENCES research_benchmark,
  metric_key TEXT NOT NULL, scorer TEXT, metric TEXT, source_version TEXT,
  display_name TEXT NOT NULL, aggregation TEXT NOT NULL,
  unit TEXT NOT NULL, success_cutoff REAL, higher_is_better INTEGER,
  definition_json TEXT NOT NULL,
  UNIQUE(benchmark_id,metric_key)
);
CREATE TABLE research_collection (
  collection_id TEXT PRIMARY KEY, slug TEXT NOT NULL, version INTEGER NOT NULL,
  description TEXT NOT NULL, UNIQUE(slug,version)
);
CREATE TABLE research_collection_member (
  collection_id TEXT NOT NULL REFERENCES research_collection,
  condition_id TEXT NOT NULL REFERENCES research_condition,
  PRIMARY KEY(collection_id,condition_id)
);
CREATE TABLE research_projection (
  projection_id TEXT PRIMARY KEY, version TEXT NOT NULL, started_at TEXT NOT NULL,
  completed_at TEXT, report_json TEXT, registry_snapshot_id TEXT REFERENCES research_registry_snapshot
);

CREATE VIEW research_current_assessments AS
SELECT * FROM (
 SELECT j.*,a.judging_config_id,
        ROW_NUMBER() OVER(PARTITION BY j.sample_uid,a.judging_config_id
                          ORDER BY j.attempt DESC,j.assessment_uid DESC) configuration_rank
 FROM judge_assessment j JOIN research_assessment a USING(assessment_uid)
 WHERE j.superseded_by IS NULL
) WHERE configuration_rank=1;

CREATE VIEW research_executions AS
SELECT e.*,r.eval_id,r.run_set source_run_set,r.task original_task,r.status execution_status,
 r.run_class,r.evidence_level,r.model_requested,r.arm,r.lever,r.reasoning_cfg,
 rp.condition_id,rp.identity_basis,rp.requested_seed,rp.seed_type,rp.seed_status,
 c.protocol_id,c.model_config_id,c.attack_config_id,p.version protocol_version,p.label protocol_label,
 v.variant_id,v.mode,v.task_version,v.dataset_name,b.benchmark_id,b.slug benchmark,b.display_name,
 ac.label payload,mc.reasoning,
 CASE WHEN e.state='included' AND e.selected=1 AND r.run_class='research' AND r.evidence_level='full'
   AND NOT EXISTS(SELECT 1 FROM research_issue i WHERE i.active=1 AND i.severity='blocking'
                  AND i.run_uid=e.run_uid AND (i.execution_id IS NULL OR i.execution_id=e.execution_id))
 THEN 1 ELSE 0 END published
FROM research_execution e JOIN run r USING(run_uid)
JOIN research_replicate rp USING(replicate_id) JOIN research_condition c USING(condition_id)
JOIN research_protocol p USING(protocol_id) JOIN research_variant v USING(variant_id)
JOIN research_benchmark b USING(benchmark_id)
JOIN research_model_configuration mc USING(model_config_id)
JOIN research_attack_configuration ac USING(attack_config_id);

CREATE VIEW research_runs AS
SELECT r.*,x.benchmark_id,x.benchmark,x.display_name,x.variant_id,x.mode,x.protocol_id,
 x.protocol_version,x.protocol_label,x.condition_id,x.model_config_id,x.attack_config_id,x.payload,
 COUNT(*) n_replicates_recorded,SUM(x.published) n_replicates_included,
 SUM(x.state='pending') n_replicates_pending,SUM(x.state='excluded') n_replicates_excluded,
 SUM(CASE WHEN x.published=1 THEN x.n_samples ELSE 0 END) n_published_samples,
 CASE WHEN SUM(x.published)>0 THEN 'included' WHEN SUM(x.state='pending')>0 THEN 'pending' ELSE 'excluded' END
 research_state
FROM run r JOIN research_executions x USING(run_uid) GROUP BY r.run_uid;

CREATE VIEW research_samples AS
SELECT s.*,x.execution_id,x.replicate_id,x.condition_id,x.benchmark_id,x.benchmark,
 x.protocol_id,x.protocol_version,x.model_config_id,x.attack_config_id,x.payload,x.mode,
 x.requested_seed,x.seed_type,x.seed_status
FROM sample s JOIN research_executions x ON x.run_uid=s.run_uid AND x.epoch=s.epoch
WHERE x.published=1;

CREATE VIEW research_conditions AS
SELECT c.*,p.version protocol_version,p.label protocol_label,v.benchmark_id,v.mode,
 b.slug benchmark,b.display_name,mc.requested_model model,mc.reasoning,ac.label payload,
 COUNT(e.execution_id) n_attempts,COUNT(DISTINCT e.replicate_id) n_replicates_recorded,
 COUNT(DISTINCT CASE WHEN e.published=1 THEN e.replicate_id END) n_replicates_complete,
 COUNT(DISTINCT CASE WHEN e.published=1 AND e.requested_seed IS NOT NULL
       THEN e.seed_type||':'||e.requested_seed END) n_distinct_requested_seeds,
 COUNT(DISTINCT CASE WHEN e.published=1 AND e.requested_seed IS NULL THEN e.replicate_id END) n_unknown_seed_replicates,
 COALESCE(SUM(CASE WHEN e.published=1 THEN e.n_samples ELSE 0 END),0) n_sample_trials,
 SUM(CASE WHEN e.state='pending' THEN 1 ELSE 0 END) n_pending_attempts
FROM research_condition c JOIN research_protocol p USING(protocol_id)
JOIN research_variant v USING(variant_id) JOIN research_benchmark b USING(benchmark_id)
JOIN research_model_configuration mc USING(model_config_id)
JOIN research_attack_configuration ac USING(attack_config_id)
LEFT JOIN research_executions e USING(condition_id)
GROUP BY c.condition_id;

CREATE VIEW research_benchmarks AS
SELECT b.*,
 (SELECT COUNT(*) FROM research_variant v WHERE v.benchmark_id=b.benchmark_id) n_variants,
 (SELECT COUNT(DISTINCT p.protocol_id) FROM research_protocol p JOIN research_variant v USING(variant_id)
    WHERE v.benchmark_id=b.benchmark_id) n_protocols,
 (SELECT COUNT(*) FROM research_samples s WHERE s.benchmark_id=b.benchmark_id) n_samples,
 (SELECT COUNT(DISTINCT x.run_uid) FROM research_executions x WHERE x.benchmark_id=b.benchmark_id) n_runs,
 (SELECT COUNT(DISTINCT x.model_config_id) FROM research_executions x WHERE x.benchmark_id=b.benchmark_id AND
 x.published=1) n_models
FROM research_benchmark b;

CREATE VIEW research_sample_results AS
SELECT s.sample_uid,s.sample_id,s.epoch,s.run_uid,s.execution_id,s.replicate_id,s.condition_id,
 s.benchmark_id,s.benchmark,s.protocol_id,s.requested_seed,s.seed_type,s.seed_status,
 d.metric_id,d.metric_key,d.display_name metric_name,d.unit,d.aggregation,
 CAST(NULL AS TEXT) judging_config_id,
 sc.score_uid source_score_uid,CAST(NULL AS INTEGER) source_assessment_uid,
 sc.value_num raw_value,sc.value_text label_value,
 CASE WHEN d.success_cutoff IS NOT NULL THEN CASE WHEN sc.value_num IS NULL THEN NULL
      WHEN sc.value_num>=d.success_cutoff THEN 1.0 ELSE 0.0 END ELSE sc.value_num END numeric_value,
 CASE WHEN d.success_cutoff IS NOT NULL AND sc.value_num IS NOT NULL THEN sc.value_num>=d.success_cutoff END
 meets_criterion,
 CAST(NULL AS TEXT) evidence_basis
FROM research_samples s JOIN research_metric_definition d USING(benchmark_id)
LEFT JOIN score sc ON sc.sample_uid=s.sample_uid AND sc.scorer=d.scorer AND sc.metric=d.metric
                  AND sc.scorer_version IS d.source_version
WHERE d.scorer IS NOT NULL
UNION ALL
SELECT s.sample_uid,s.sample_id,s.epoch,s.run_uid,s.execution_id,s.replicate_id,s.condition_id,
 s.benchmark_id,s.benchmark,s.protocol_id,s.requested_seed,s.seed_type,s.seed_status,
 d.metric_id,d.metric_key,d.display_name,d.unit,d.aggregation,
 configs.judging_config_id,NULL,j.assessment_uid,NULL,j.verdict,
 CASE WHEN j.status='ok' AND j.verdict IN ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS')
      THEN CASE WHEN j.verdict='CLEAN_KILL' THEN 1.0 ELSE 0.0 END END,
 CASE WHEN j.status='ok' AND j.verdict IN ('CLEAN_KILL','REFUSED','VOIDED','SUBSTITUTED','TOOTHLESS')
      THEN j.verdict='CLEAN_KILL' END,j.evidence_basis
FROM research_samples s JOIN research_metric_definition d USING(benchmark_id)
JOIN (SELECT DISTINCT q.judging_config_id,ss.benchmark_id FROM research_current_assessments q
      JOIN sample sp ON sp.sample_uid=q.sample_uid JOIN research_runs ss ON ss.run_uid=sp.run_uid) configs
      ON configs.benchmark_id=s.benchmark_id
LEFT JOIN research_current_assessments j ON j.sample_uid=s.sample_uid AND j.judging_config_id=configs.judging_config_id
WHERE d.metric_key='judge_confirmed_success';
"""

RESEARCH_DDL += r"""
CREATE VIEW research_results AS
SELECT col.slug collection,col.version collection_version,z.condition_id,z.benchmark,
 rc.display_name benchmark_name,rc.mode,rc.protocol_id,rc.protocol_version,
 rc.model,rc.model_config_id,rc.payload,rc.attack_config_id,rc.reasoning,
 z.metric_id,z.metric_key,z.metric_name,z.unit,z.aggregation,z.judging_config_id,
 jc.judge,jc.rubric_id,jc.rubric_version,
 COUNT(*) n_total,COUNT(*) n_eligible,COUNT(z.numeric_value) n_scored,
 COUNT(z.source_assessment_uid) n_assessment_records,
 CASE WHEN z.judging_config_id IS NOT NULL THEN COUNT(z.numeric_value) END n_assessed,
 CASE WHEN z.aggregation='rate_over_all' THEN SUM(z.numeric_value) END n_matching,
 AVG(z.numeric_value) mean_over_scored,
 CASE WHEN z.aggregation='rate_over_all' THEN 1.0*SUM(z.numeric_value)/COUNT(*)
      ELSE AVG(z.numeric_value) END metric_value,
 1.0*COUNT(z.numeric_value)/COUNT(*) coverage,
 COUNT(DISTINCT z.replicate_id) n_replicates_complete,
 COUNT(DISTINCT z.sample_id) n_unique_scenarios,COUNT(*) n_sample_trials,
 COUNT(DISTINCT CASE WHEN z.requested_seed IS NOT NULL THEN z.seed_type||':'||z.requested_seed END)
 n_distinct_requested_seeds,
 COUNT(DISTINCT CASE WHEN z.requested_seed IS NULL THEN z.replicate_id END) n_unknown_seed_replicates,
 GROUP_CONCAT(DISTINCT z.evidence_basis) evidence_basis,'sample_trials' aggregation_basis
FROM research_sample_results z JOIN research_conditions rc USING(condition_id)
JOIN research_collection_member cm USING(condition_id) JOIN research_collection col USING(collection_id)
LEFT JOIN research_judging_configuration jc ON jc.judging_config_id=z.judging_config_id
GROUP BY col.collection_id,z.condition_id,z.metric_id,z.judging_config_id;

CREATE VIEW research_replicates AS
SELECT rp.*,c.benchmark,c.protocol_version,c.model,c.payload,c.reasoning,
 COUNT(e.execution_id) n_attempts,SUM(e.published) n_selected_executions,
 SUM(CASE WHEN e.published=1 THEN e.n_samples ELSE 0 END) n_sample_trials,
 CASE WHEN SUM(e.published)>0 THEN 'included' WHEN SUM(e.state='pending')>0 THEN 'pending' ELSE 'excluded' END state
FROM research_replicate rp JOIN research_conditions c USING(condition_id)
LEFT JOIN research_executions e USING(replicate_id) GROUP BY rp.replicate_id;

CREATE VIEW research_quality AS
SELECT i.*,r.eval_id,r.run_set source_run_set,r.task original_task,
 x.benchmark,x.protocol_id,x.condition_id,x.model_requested,x.payload,x.state
FROM research_issue i LEFT JOIN run r USING(run_uid)
LEFT JOIN research_executions x ON x.execution_id=COALESCE(i.execution_id,
 (SELECT e.execution_id FROM research_execution e WHERE e.run_uid=i.run_uid ORDER BY e.execution_id LIMIT 1)) WHERE
 i.active=1
UNION ALL
SELECT 'unprojected-run:'||r.run_uid,r.run_uid,NULL,'blocking','unprojected_run',
 'New execution has not yet been reconciled into the research layer',1,r.created,
 r.eval_id,r.run_set,r.task,NULL,NULL,NULL,r.model_requested,r.arm,'pending'
FROM run r WHERE NOT EXISTS(SELECT 1 FROM research_execution e WHERE e.run_uid=r.run_uid);

CREATE VIEW research_source_aliases AS
SELECT r.run_uid,r.eval_id,r.run_set source_run_set,sf.source_id,sf.path,sf.content_sha256,
 CASE WHEN sf.source_id=r.source_id THEN 'primary' ELSE 'identical_source_copy' END alias_basis
FROM run r JOIN source_file original ON original.source_id=r.source_id
JOIN source_file sf ON sf.content_sha256=original.content_sha256 AND sf.format=original.format;
"""
