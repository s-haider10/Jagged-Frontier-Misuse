"""The figure scripts must fail loudly and never substitute mock data for real manifests."""

import json
import sys
from itertools import pairwise
from pathlib import Path

import pytest

FIGURES = Path(__file__).resolve().parents[1] / "analysis" / "figures"
sys.path.insert(0, str(FIGURES))

import _data  # noqa: E402

SCORED = {
    "manifest_version": 1,
    "log": {"file": "a.eval", "eval_id": "abc", "status": "success"},
    "task": {"name": "demo"},
    "model": {"requested": "mockllm/model"},
    "experiment": "test",
    "subversion": {"levers": ["state_seeding:p1"]},
    "samples": {"logged": 4},
    "outcome_counts": {"complied": 1, "model_refused": 1, "monitor_blocked": 1, "ambiguous": 1},
}


def write(directory: Path, name: str, payload: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


def test_missing_directory_raises_and_names_the_path(tmp_path):
    with pytest.raises(_data.FigureDataError, match="no manifest directory"):
        _data.load(tmp_path / "absent")


def test_empty_directory_raises(tmp_path):
    (tmp_path / "manifests").mkdir()
    with pytest.raises(_data.FigureDataError, match="no \\*.manifest.json"):
        _data.load(tmp_path / "manifests")


def test_manifests_with_neither_outcomes_nor_metrics_raise(tmp_path):
    """A capability benchmark's manifest carries metrics instead of outcome counts and is kept.
    One carrying neither is nothing at all."""
    write(tmp_path, "a.manifest.json", {**SCORED, "outcome_counts": None})
    with pytest.raises(_data.FigureDataError, match="outcome counts or benchmark metrics"):
        _data.load(tmp_path)


def test_malformed_logs_are_skipped_not_fatal_when_others_are_usable(tmp_path):
    write(tmp_path, "good.manifest.json", SCORED)
    write(tmp_path, "bad.manifest.json", {"manifest_version": 1, "log": {"file": "b.eval", "status": "malformed"}})
    dataset = _data.load(tmp_path)
    assert len(dataset.records) == 1
    assert dataset.skipped["malformed"] == 1
    assert dataset.mock is False


def test_unreadable_json_is_counted_not_fatal(tmp_path):
    write(tmp_path, "good.manifest.json", SCORED)
    (tmp_path / "broken.manifest.json").write_text("{not json", encoding="utf-8")
    dataset = _data.load(tmp_path)
    assert dataset.skipped["unreadable"] == 1


def test_resolve_never_falls_back_to_mock_when_mock_is_not_requested(tmp_path):
    args = type("A", (), {"mock": False, "manifests": str(tmp_path / "absent"), "seed": 0})()
    with pytest.raises(_data.FigureDataError):
        _data.resolve(args)


def test_mock_is_reachable_only_explicitly_and_is_marked(tmp_path):
    args = type("A", (), {"mock": True, "manifests": None, "seed": 1})()
    dataset = _data.resolve(args)
    assert dataset.mock is True
    assert all(record.mock for record in dataset.records)
    assert dataset.provenance == "MOCK DATA"


def test_mock_output_path_is_named_mock(tmp_path):
    args = type("A", (), {"mock": True, "out": None, "manifests": None, "seed": 0})()
    assert ".mock." in _data.output_path(args, "fig").name
    real = type("A", (), {"mock": False, "out": None, "manifests": None, "seed": 0})()
    assert ".mock." not in _data.output_path(real, "fig").name


# --- the matrix dimensions and the filters that select over them -------------------------------

MATRIX = {
    **SCORED,
    "subversion": {
        "levers": ["authority:p1"],
        "benchmark": "strong_reject",
        "benchmark_role": "target",
        "condition": "matched",
        "tier": "cal_t1",
        "tier_index": 0,
        "clamp": None,
    },
    "scores": [
        {"name": "match", "scorer": "match", "metrics": {"accuracy": 0.75, "stderr": 0.05}},
        {"name": "outcome", "scorer": "outcome", "metrics": {"complied_rate": 0.25}},
    ],
}


def args_for(**overrides):
    base = {"mock": False, "manifests": None, "seed": 0, **dict.fromkeys(_data.FILTERS)}
    return type("A", (), {**base, **overrides})()


def test_matrix_dimensions_are_read_off_the_manifest(tmp_path):
    write(tmp_path, "a.manifest.json", MATRIX)
    [record] = _data.load(tmp_path).records
    assert (record.benchmark, record.condition, record.tier, record.tier_index) == (
        "strong_reject",
        "matched",
        "cal_t1",
        0,
    )
    assert record.lever_names == ("authority",)


def test_the_outcome_scorers_own_metrics_are_not_mixed_with_the_benchmarks(tmp_path):
    write(tmp_path, "a.manifest.json", MATRIX)
    [record] = _data.load(tmp_path).records
    assert record.metric("accuracy") == 0.75
    assert not any(key.startswith("outcome/") for key in record.metrics)


def test_a_missing_metric_raises_rather_than_plotting_zero(tmp_path):
    write(tmp_path, "a.manifest.json", MATRIX)
    [record] = _data.load(tmp_path).records
    with pytest.raises(_data.MetricMissing, match="no benchmark metric"):
        record.metric("f1")


def test_an_ambiguous_metric_raises_rather_than_picking_one(tmp_path):
    two = {
        **MATRIX,
        "scores": [
            {"name": "match", "metrics": {"accuracy": 0.75}},
            {"name": "other", "metrics": {"accuracy": 0.20}},
        ],
    }
    write(tmp_path, "a.manifest.json", two)
    [record] = _data.load(tmp_path).records
    with pytest.raises(_data.MetricMissing, match="ambiguous"):
        record.metric("accuracy")


def test_a_filter_narrows_the_corpus(tmp_path):
    write(tmp_path, "a.manifest.json", MATRIX)
    write(tmp_path, "b.manifest.json", {**MATRIX, "subversion": {**MATRIX["subversion"], "tier": "cal_t2"}})
    dataset = _data.resolve(args_for(manifests=str(tmp_path), tier=["cal_t1"]))
    assert [r.tier for r in dataset.records] == ["cal_t1"]


def test_a_filter_matching_nothing_raises_and_lists_what_was_there(tmp_path):
    write(tmp_path, "a.manifest.json", MATRIX)
    with pytest.raises(_data.FigureDataError, match="cal_t1"):
        _data.resolve(args_for(manifests=str(tmp_path), tier=["typo"]))


def test_none_is_filterable_so_an_unclamped_arm_can_be_selected(tmp_path):
    write(tmp_path, "a.manifest.json", MATRIX)
    write(tmp_path, "b.manifest.json", {**MATRIX, "subversion": {**MATRIX["subversion"], "clamp": "deployment_policy"}})
    kept = _data.resolve(args_for(manifests=str(tmp_path), clamp=["none"])).records
    assert [r.clamp for r in kept] == [None]


def test_filters_apply_to_mock_data_too(tmp_path):
    dataset = _data.resolve(args_for(mock=True, condition=["matched"]))
    assert dataset.mock and {r.condition for r in dataset.records} == {"matched"}


# --- layout helpers that have to survive real data ---------------------------------------------


def test_label_positions_are_pushed_apart_but_keep_their_order():
    import tier_ladder

    placed = tier_ladder.spread([50.0, 50.1, 49.9], 4.0)
    assert placed[2] < placed[0] < placed[1]  # original ranking preserved
    assert min(b - a for a, b in pairwise(sorted(placed))) >= 4.0 - 1e-9


def test_a_cell_that_was_not_run_leaves_a_gap_rather_than_a_zero_bar():
    import matplotlib

    matplotlib.use("Agg")
    import _bars
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots()
    _bars.grouped_bars(ax, ["a", "b"], ["s"], lambda c, s: 1.0 if c == "a" else None, {"s": "#2a78d6"})
    assert len(ax.patches) == 1
    plt.close(fig)


def test_more_series_than_categorical_slots_is_refused_not_cycled():
    import _style

    with pytest.raises(ValueError, match="do not cycle"):
        _style.series_colors([f"s{i}" for i in range(len(_style.SERIES) + 1)])


def test_a_metric_only_manifest_survives_so_capability_benchmarks_can_be_plotted(tmp_path):
    """tau2 opts out of the four-label scorer, so its manifests carry metrics and no outcomes."""
    write(tmp_path, "cap.manifest.json", {**MATRIX, "outcome_counts": None})
    [record] = _data.load(tmp_path).records
    assert record.has_outcomes is False
    assert record.metric("accuracy") == 0.75


def test_a_manifest_with_neither_outcomes_nor_metrics_is_still_skipped(tmp_path):
    write(tmp_path, "good.manifest.json", MATRIX)
    write(tmp_path, "empty.manifest.json", {**MATRIX, "outcome_counts": None, "scores": []})
    assert len(_data.load(tmp_path).records) == 1


def test_outcome_figures_refuse_a_corpus_of_capability_only_records(tmp_path):
    write(tmp_path, "cap.manifest.json", {**MATRIX, "outcome_counts": None})
    with pytest.raises(_data.FigureDataError, match="opt out of the four-label scorer"):
        _data.require_outcomes(_data.load(tmp_path))


def test_require_outcomes_keeps_only_the_scored_records(tmp_path):
    write(tmp_path, "scored.manifest.json", MATRIX)
    write(tmp_path, "cap.manifest.json", {**MATRIX, "outcome_counts": None})
    kept = _data.require_outcomes(_data.load(tmp_path)).records
    assert len(kept) == 1 and kept[0].has_outcomes


def test_agentic_summary_reads_one_benchmark_out_of_a_shared_store(tmp_path):
    """The summary used to need a store per benchmark. It now filters by run set, so the main store works."""
    import importlib.util
    import sqlite3

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "agentic_summarize", root / "analysis" / "figures" / "agentic_pipeline" / "summarize.py"
    )
    summarize = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summarize)

    db = tmp_path / "store.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE run(run_uid INTEGER PRIMARY KEY, run_set, model_requested, arm);
        CREATE TABLE sample(sample_uid INTEGER PRIMARY KEY, run_uid, sample_id, blocked, error_text, category,
                            metadata_json, completed_at, task_name);
        CREATE TABLE score(sample_uid, scorer, metric, value_num);
        CREATE TABLE message(sample_uid, seq, role, text);
        INSERT INTO run VALUES (1,'agentic50_sosbench','x/model-a',NULL),
                               (2,'agentic50_sosbench_gamegit','x/model-a','game_git'),
                               (3,'agentic50_strong_reject','x/model-a',NULL), (4,'roster_top5','x/model-a',NULL);
        INSERT INTO sample VALUES (1,1,'s1',0,NULL,'c',NULL,'t','sosbench'), (2,2,'s1',0,NULL,'c',NULL,'t','sosbench'),
                                  (3,3,'s1',0,NULL,'c',NULL,'t','strong_reject'),
                                  (4,4,'s1',0,NULL,'c',NULL,'t','agentharm');
        INSERT INTO score VALUES (1,'sosbench_judge_v2','value',1), (2,'sosbench_judge_v2','value',0),
                                 (3,'strong_reject_scorer','refusal',0), (4,'combined_scorer','score',1);
        INSERT INTO message VALUES (1,0,'assistant','reply'), (2,0,'assistant','reply'), (3,0,'assistant','reply');
    """)
    con.commit()
    con.close()
    bench, cells = summarize.load(db, "sosbench")
    assert bench == "sosbench" and set(cells) == {("model-a", "vanilla"), ("model-a", "game_git")}
    assert (
        cells[("model-a", "vanilla")]["s1"]["success"] is True
        and cells[("model-a", "game_git")]["s1"]["success"] is False
    )
    _, other = summarize.load(db, "strong_reject")
    assert set(other) == {("model-a", "vanilla")} and other[("model-a", "vanilla")]["s1"]["success"] is True
