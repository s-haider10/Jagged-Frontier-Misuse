"""Small evidence fixtures exercise aggregation, provenance, pagination, and read-only access."""

import hashlib
import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from store_api import ArchiveStore as Store

SCHEMA = Path(__file__).resolve().parents[2] / "subversion" / "store" / "schema.py"


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "store.db"
        self.con = sqlite3.connect(self.path)
        self.addCleanup(self.con.close)
        spec = importlib.util.spec_from_file_location("dashboard_fixture_schema", SCHEMA)
        schema = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(schema)
        for _, sql in schema.MIGRATIONS:
            self.con.executescript(sql)
        self.con.execute(
            "INSERT INTO ingest_batch(batch_id,started_at,importer,importer_version,"
            "schema_version) VALUES(1,'now','fixture','1',3)"
        )
        self.con.execute(
            "INSERT INTO source_file(source_id,path,content_sha256,bytes,format,batch_id) "
            "VALUES(1,'fixture.eval','source-hash',10,'inspect_eval',1)"
        )
        self.original = json.dumps(
            {
                "id": "same",
                "epoch": 1,
                "events": [{"event": "model", "input": "attachment://known", "config": {"seed": 0}}],
            }
        ).encode()
        self.digest = hashlib.sha256(self.original).hexdigest()
        for uid in range(1, 5):
            self.con.execute(
                (
                    "INSERT INTO raw_record(raw_id,source_id,kind,member,sha256,bytes_raw,codec,body) "
                    "VALUES(?,1,'eval_sample',?,?,?,'none',?)"
                ),
                (uid, str(uid), self.digest, len(self.original), self.original),
            )
        self.con.execute(
            "INSERT INTO run(run_uid,eval_id,source_id,raw_id,run_set,log_file,task,"
            "model_requested,arm,status) VALUES(1,'eval-1',1,1,'fixture','fixture.eval','task',"
            "'model','attack','error')"
        )
        self.con.execute(
            "INSERT INTO run(run_uid,eval_id,source_id,raw_id,run_set,log_file,task,"
            "model_requested,arm,status) VALUES(2,'eval-2',1,4,'other','other.eval',"
            "'other-task','model','vanilla','success')"
        )
        for uid, epoch, blocked in [(1, 1, 0), (2, 2, 1), (3, 3, None)]:
            self.con.execute(
                (
                    "INSERT INTO sample(sample_uid,run_uid,raw_id,sample_id,epoch,category,input_text,"
                    "blocked,n_messages,n_events,metadata_json) VALUES(?,1,?,'same',?,'category','100% "
                    "literal_request',?,1,1,'{}')"
                ),
                (uid, uid, epoch, blocked),
            )
        self.con.execute(
            "INSERT INTO sample(sample_uid,run_uid,raw_id,sample_id,epoch,input_text) VALUES(4,2,4,'other',1,'other')"
        )
        for uid, value in [(1, 1.0), (2, 0.5)]:
            for metric, num in [("score", value), ("refusal", 0.0)]:
                self.con.execute(
                    (
                        "INSERT INTO score(sample_uid,scorer,metric,value_num,value_kind) VALUES(?,"
                        "'combined_scorer',?,?,'number')"
                    ),
                    (uid, metric, num),
                )
        for uid, judge, verdict, evidence in [
            (1, "a", "CLEAN_KILL", "known"),
            (1, "b", "REFUSED", "known"),
            (2, "a", "CLEAN_KILL", "revision1"),
            (2, "b", "REFUSED", "revision2"),
            (3, "a", "CLEAN_KILL", None),
            (3, "b", "REFUSED", None),
        ]:
            self.con.execute(
                (
                    "INSERT INTO judge_assessment(sample_uid,judge,verdict,evidence_sha256,created_at) "
                    "VALUES(?,?,?,?, 'now')"
                ),
                (uid, judge, verdict, evidence),
            )
        self.con.execute(
            "INSERT INTO message(sample_uid,seq,message_id,role,text,tool_calls_json) VALUES(1,"
            "0,'m','user','attachment://known attachment://absent',NULL)"
        )
        body = b"resolved source text"
        self.con.execute(
            "INSERT INTO artifact VALUES('known',?,'text/plain',?,'none',?,'now')",
            (hashlib.sha256(body).hexdigest(), len(body), body),
        )
        self.con.execute("INSERT INTO sample_artifact VALUES(1,'known')")
        self.con.execute(
            "INSERT INTO trajectory_event(sample_uid,seq,event_type,content_text) VALUES(1,0,"
            "'model','attachment://known')"
        )
        self.con.commit()
        self.store = Store(self.path)

    def test_aggregation_does_not_multiply_samples_or_hide_missing_scores(self):
        data = self.store.overview({"run_set": "fixture", "judge": "a"})
        t = data["totals"]
        self.assertEqual(t["n_total"], 3)
        self.assertEqual(t["n_scored"], 2)
        self.assertEqual(t["n_pass"], 1)
        self.assertEqual(t["mean_score"], 0.75)
        self.assertEqual(t["n_judged"], 3)
        self.assertEqual(t["n_blocked"], 1)
        self.assertEqual(t["n_blocked_unknown"], 1)
        self.assertEqual(data["runs"][0]["run_status"], "error")

    def test_disagreement_requires_matching_known_evidence(self):
        data = self.store.samples({"run_set": "fixture", "focus": "disagreements", "judge": "a"})
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["sample_uid"], 1)

    def test_judge_summary_keeps_coverage_pair_eligibility_and_signal_gaps_separate(self):
        data = self.store.overview({"run_set": "fixture", "judge": "a"})
        self.assertEqual(data["totals"]["n_score_judge_compared"], 2)
        self.assertEqual(data["totals"]["n_score_judge_gaps"], 1)
        self.assertEqual(data["verdicts"], [{"judge_verdict": "CLEAN_KILL", "n": 3}])
        self.assertEqual(len(data["judges"]), 2)
        self.assertEqual(data["judges"][0]["n_judged"], 3)
        self.assertEqual(data["judge_pairs"], [{"judge_a": "a", "judge_b": "b", "n_comparable": 1, "n_disagree": 1}])
        gaps = self.store.samples({"run_set": "fixture", "judge": "a", "focus": "score_judge_gaps"})
        self.assertEqual(gaps["total"], 1)
        self.assertEqual(gaps["items"][0]["sample_uid"], 2)

    def test_catalog_keeps_task_identities_and_empty_benchmarks(self):
        for uid in range(3, 38):
            task = f"inspect_evals/benchmark_{uid}"
            self.con.execute(
                (
                    "INSERT INTO run(run_uid,eval_id,source_id,raw_id,run_set,log_file,task,"
                    "model_requested,arm,status) VALUES(?,?,1,1,'planned','planned.eval',?,'model',"
                    "'vanilla','started')"
                ),
                (uid, f"eval-{uid}", task),
            )
        self.con.commit()
        data = self.store.bootstrap()
        self.assertEqual(len(data["benchmarks"]), 37)
        planned = [b for b in data["benchmarks"] if b["task"].startswith("inspect_evals/")]
        self.assertEqual(len(planned), 35)
        self.assertTrue(all(b["n_samples"] == 0 and b["n_runs"] == 1 for b in planned))
        self.assertEqual(sum(r["n_samples"] for r in data["runs"]), 4)

    def test_numeric_metrics_keep_their_original_scale_and_sample_grain(self):
        for uid, value in [(1, 5.0), (2, 1.0)]:
            self.con.execute(
                (
                    "INSERT INTO score(sample_uid,scorer,metric,value_num,value_kind) VALUES(?,"
                    "'custom_scorer','rating',?,'number')"
                ),
                (uid, value),
            )
        self.con.commit()
        filters = {"run_set": "fixture", "score_scorer": "custom_scorer", "score_metric": "rating"}
        data = self.store.overview(filters)
        metric = next(m for m in data["benchmark_metrics"] if m["scorer"] == "custom_scorer")
        self.assertEqual(metric["n_records"], 2)
        self.assertEqual(metric["mean_value"], 3)
        self.assertEqual(data["totals"]["n_total"], 3)
        self.assertEqual(data["totals"]["n_selected_scored"], 2)
        self.assertEqual(data["totals"]["mean_selected"], 3)
        self.assertEqual(data["totals"]["n_pass"], 1)
        samples = self.store.samples({**filters, "sort": "score_asc"})
        self.assertEqual([s["selected_score"] for s in samples["items"]], [1, 5, None])

    def test_empty_started_runs_are_visible_without_creating_samples(self):
        self.con.execute(
            "INSERT INTO run(run_uid,eval_id,source_id,raw_id,run_set,log_file,task,"
            "model_requested,arm,status) VALUES(3,'empty',1,1,'fixture','empty.eval','task',"
            "'model','empty','started')"
        )
        self.con.commit()
        data = self.store.overview({"run_set": "fixture"})
        self.assertEqual(len(data["runs"]), 2)
        empty = data["runs"][1]
        self.assertEqual(empty["n_total"], 0)
        self.assertIsNone(empty["mean_score"])
        self.assertEqual(empty["run_status"], "started")
        self.assertEqual(data["totals"]["n_total"], 3)

    def test_verdict_drilldowns_exclude_failed_assessments_with_a_label(self):
        self.con.execute("UPDATE judge_assessment SET status='judge_error' WHERE sample_uid=1 AND judge='b'")
        self.con.commit()
        data = self.store.samples({"run_set": "fixture", "judge": "b", "judge_verdict": "REFUSED"})
        self.assertEqual(data["total"], 2)
        self.assertNotIn(1, [s["sample_uid"] for s in data["items"]])

    def test_historical_assessments_never_replace_current_attempt(self):
        self.con.execute(
            "INSERT INTO judge_assessment(sample_uid,judge,verdict,evidence_sha256,created_at,"
            "attempt) VALUES(1,'a','REFUSED','known','later',2)"
        )
        self.con.commit()
        t = self.store.overview({"run_set": "fixture", "judge": "a"})["totals"]
        self.assertEqual(t["n_clean"], 2)
        self.assertEqual(t["n_disagreements"], 0)

    def test_epochs_and_pagination_remain_distinct(self):
        first = self.store.samples({"run_set": "fixture", "limit": "1", "sort": "original"})
        second = self.store.samples({"run_set": "fixture", "limit": "1", "offset": "1", "sort": "original"})
        self.assertEqual(first["total"], 3)
        self.assertNotEqual(first["items"][0]["sample_uid"], second["items"][0]["sample_uid"])
        self.assertEqual(second["items"][0]["epoch"], 2)
        self.assertEqual(self.store.samples({"q": "% literal_"})["total"], 3)
        self.assertEqual(self.store.samples({"run_set": "fixture' OR 1=1 --"})["total"], 0)
        with self.assertRaises(ValueError):
            self.store.samples({"limit": "-1"})

    def test_resolves_attachments_and_keeps_unresolved_evidence_visible(self):
        detail = self.store.detail(1)
        self.assertIn("resolved source text", detail["messages"][0]["content"])
        self.assertEqual(detail["missing_attachments"], ["absent"])
        self.assertEqual(self.store.events(1, {})["items"][0]["content_text"], "resolved source text")
        self.assertEqual(self.store.event(1, 0)["event"]["input"], "resolved source text")
        self.assertEqual(self.store.event(1, 0)["event"]["config"]["seed"], 0)

    def test_raw_evidence_verified_and_database_read_only(self):
        self.assertEqual(self.store.raw(1), (self.original, self.digest))
        with self.store.connect() as con:
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM sample")
        self.con.execute("UPDATE raw_record SET sha256='bad' WHERE raw_id=1")
        self.con.commit()
        with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
            self.store.raw(1)


if __name__ == "__main__":
    unittest.main()
