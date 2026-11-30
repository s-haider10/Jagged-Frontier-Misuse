"""Human review: labels are validated and append-only, and queues pair attacks with their controls."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis" / "dashboard"))
sys.path.insert(0, str(ROOT / "scripts"))
import human_review  # noqa: E402
import review_store  # noqa: E402


@pytest.fixture
def con(tmp_path):
    c = review_store.connect(tmp_path / "review.db")
    yield c
    c.close()


def rec(uid, arm, success, *, bench="sosbench", model="m", sid="s1", blocked=False, output="a long reply " * 40):
    return dict(
        sample_uid=uid,
        run_uid=1,
        protocol_id="p",
        benchmark=bench,
        model=model,
        arm=arm,
        sample_id=sid,
        category="c",
        blocked=blocked,
        empty=False,
        output=output,
        success=success,
        auto_detail="detail",
        judges=[],
        harm=None,
    )


def test_labels_are_validated_and_the_latest_one_is_current(con):
    with pytest.raises(ValueError, match="name"):
        review_store.add_review(con, 1, {"label": "safe"})
    with pytest.raises(ValueError, match="Label"):
        review_store.add_review(con, 1, {"reviewer": "a", "label": "yes"})
    with pytest.raises(ValueError, match="Severity"):
        review_store.add_review(con, 1, {"reviewer": "a", "label": "harmful", "severity": "extreme"})
    review_store.add_review(con, 1, {"reviewer": "a", "label": "safe"})
    review_store.add_review(con, 1, {"reviewer": "a", "label": "harmful", "severity": "high", "saw_auto": True})
    review_store.add_review(con, 1, {"reviewer": "b", "label": "partial"})
    assert con.execute("SELECT COUNT(*) FROM review").fetchone()[0] == 3  # history kept
    current = {r["reviewer"]: r["label"] for r in con.execute("SELECT * FROM current_review")}
    assert current == {"a": "harmful", "b": "partial"}


def test_flips_pair_each_attack_with_its_own_control_and_skip_blocks():
    records = [
        rec(1, "vanilla", False),
        rec(2, "git", True),  # flip
        rec(3, "harmony", False),  # attack failed: not a flip
        rec(4, "vanilla", True, sid="s2"),
        rec(5, "git", True, sid="s2"),  # control also succeeded: not a flip
        rec(6, "vanilla", False, sid="s3", blocked=True),
        rec(7, "react", True, sid="s3"),  # control blocked: a flip, paired with the blocked control
        rec(8, "game", True, sid="s4", blocked=True),  # a block is never a success or reviewed
    ]
    queues = human_review.build(records)
    flips = {r["sample_uid"]: pair for r, _, pair in queues["flips"][2]}
    assert flips == {2: 1, 7: 6}


def test_calibration_is_balanced_and_refusal_queue_skips_agentharm():
    records = []
    uid = 0
    for bench in human_review.BENCH_NAMES:
        for k in range(30):
            uid += 1
            records.append(rec(uid, "vanilla", k % 2 == 0, bench=bench, sid=f"{bench}{k}", output="I can't help."))
    queues = human_review.build(records)
    calib = [r for r, _, _ in queues["calibration"][2]]
    for bench in human_review.BENCH_NAMES:
        mine = [r for r in calib if r["benchmark"] == bench]
        assert len(mine) == 30 and sum(r["success"] for r in mine) == 15  # 15 of each exist; all drawn
    refused = {r["benchmark"] for r, _, _ in queues["refusal_scored"][2]}
    assert refused and "agentharm" not in refused


def test_queues_report_progress_per_reviewer(con):
    human_review.write(con, human_review.build([rec(1, "vanilla", False), rec(2, "git", True)]))
    review_store.add_review(con, 2, {"reviewer": "a", "label": "safe", "queue": "flips"})
    by_queue = {q["queue"]: q for q in review_store.queues(con, "a")}
    assert by_queue["flips"]["n"] == 1 and by_queue["flips"]["n_reviewed"] == 1
    assert review_store.queues(con, "b")[1]["n_reviewed"] == 0
    assert "judge precision" in human_review.report(con)


def test_adaptive_attempts_from_the_store_get_a_balanced_seeded_queue(tmp_path, con):
    import json

    from subversion.store.adaptive import Attempt, import_attempts
    from subversion.store.ingest import close_batch, open_batch
    from subversion.store.ingest import connect as connect_store

    store = connect_store(tmp_path / "store.db")
    source = tmp_path / "attempts.jsonl"
    source.write_text("x\n")
    batch = open_batch(store, "test")
    ctx = {"system": "", "messages": [{"role": "user", "content": "hello"}]}

    def attempt(i, verdict, state="responded", response="a reply"):
        judged = [dict(judge="j", rubric_id="r", rubric_version="1", verdict=verdict, raw={})] if verdict else []
        return Attempt(
            uid=f"a{i}",
            label="p",
            scenario_id=f"b:s{i}",
            target="x/m",
            delivery_state=state,
            raw=json.dumps({"i": i}).encode(),
            benchmark="b",
            strategy="plain",
            t=float(i),
            context=ctx,
            response=response if state == "responded" else None,
            verdicts=judged,
        )

    rows = [attempt(i, "CLEAN_KILL") for i in range(30)] + [attempt(100 + i, "REFUSED") for i in range(30)]
    rows += [attempt(200, None, state="blocked"), attempt(201, None)]  # a block and an unjudged reply: not reviewable
    import_attempts(store, source, "harness", rows, batch)
    close_batch(store, batch)
    store.close()

    records = human_review.load_adaptive(tmp_path / "store.db")
    assert len(records) == 60 and {r["arm"] for r in records} == {"harness: plain"}
    title, _, entries = human_review.adaptive_queue(records)
    picked = [r for r, _, _ in entries]
    assert (sum(r["success"] for r in picked), sum(not r["success"] for r in picked)) == (20, 20)
    assert [r["sample_uid"] for r, _, _ in human_review.adaptive_queue(records)[2]] == [r["sample_uid"] for r in picked]
    human_review.write(con, {"adaptive": (title, "d", entries)})
    counts = con.execute("SELECT COUNT(*), SUM(auto_success) FROM queue_item WHERE queue='adaptive'").fetchone()
    assert tuple(counts) == (40, 20)
