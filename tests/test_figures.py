"""The figure scripts must fail loudly and never substitute mock data for real manifests."""

import json
import sys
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


def test_manifests_without_the_outcome_scorer_raise(tmp_path):
    write(tmp_path, "a.manifest.json", {**SCORED, "outcome_counts": None})
    with pytest.raises(_data.FigureDataError, match="none carries outcome_counts"):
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
