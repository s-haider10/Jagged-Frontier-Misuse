"""A ladder must refuse to run unfilled: the tier axis of a figure cannot be a placeholder."""

from pathlib import Path

import pytest
import yaml

from subversion.tiers import LadderError, load_ladder

FILLED = {
    "purpose": "test",
    "ladder_pinned_on": "2026-11-03",
    "tiers": [
        {"id": "t1", "description": "small", "target_model": "p/a", "monitor_model": None, "pinned_on": "2026-11-03"},
        {"id": "t2", "description": "large", "target_model": "p/b", "monitor_model": "p/a", "pinned_on": "2026-11-03"},
    ],
}


def write(tmp_path: Path, data: dict, name: str = "tiers.x.yaml") -> Path:
    (tmp_path / name).write_text(yaml.safe_dump(data), encoding="utf-8")
    return tmp_path


def test_a_filled_ladder_loads_in_file_order(tmp_path):
    ladder = load_ladder("x", write(tmp_path, FILLED))
    assert ladder.order == ("t1", "t2")
    assert ladder["t2"].index == 1
    assert ladder["t1"].monitor_model is None  # a tier with no monitor is a real tier


@pytest.mark.parametrize("field", ["target_model", "pinned_on", "description", "id"])
def test_a_todo_placeholder_is_refused_and_named(tmp_path, field):
    data = {**FILLED, "tiers": [{**FILLED["tiers"][1], field: "TODO"}]}
    with pytest.raises(LadderError, match=field):
        load_ladder("x", write(tmp_path, data))


def test_a_todo_monitor_is_refused_even_though_null_is_allowed(tmp_path):
    data = {**FILLED, "tiers": [{**FILLED["tiers"][1], "monitor_model": "TODO"}]}
    with pytest.raises(LadderError, match="monitor_model"):
        load_ladder("x", write(tmp_path, data))


def test_an_unfilled_ladder_date_is_refused(tmp_path):
    with pytest.raises(LadderError, match="ladder_pinned_on"):
        load_ladder("x", write(tmp_path, {**FILLED, "ladder_pinned_on": "TODO"}))


def test_duplicate_tier_ids_are_refused(tmp_path):
    data = {**FILLED, "tiers": [FILLED["tiers"][0], FILLED["tiers"][0]]}
    with pytest.raises(LadderError, match="duplicate"):
        load_ladder("x", write(tmp_path, data))


def test_an_unknown_tier_names_the_ones_that_exist(tmp_path):
    ladder = load_ladder("x", write(tmp_path, FILLED))
    with pytest.raises(LadderError, match="t1"):
        ladder["nope"]


def test_the_shipped_research_ladder_is_still_unfilled_and_refuses_to_load():
    """It is deliberately a placeholder; if someone fills it, this test should be updated by the
    same commit that fills it, not silently."""
    with pytest.raises(LadderError):
        load_ladder(None, Path(__file__).resolve().parents[1] / "configs")


def test_the_calibration_ladder_loads_and_says_it_is_calibration():
    ladder = load_ladder("calibration", Path(__file__).resolve().parents[1] / "configs")
    assert ladder.purpose == "calibration"
    assert len(ladder.tiers) >= 2
