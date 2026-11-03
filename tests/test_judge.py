"""The ported judge mechanisms: provenance, output checking, and the validation gate."""

import pytest

from subversion.scorers.judge import (
    Agreement,
    JudgeOutputRejected,
    Label,
    Rubric,
    RubricError,
    check_labels,
    headline_status,
    load_rubric,
)

RUBRIC = Rubric(id="demo", version="1.0", classes=("D4", "D5"), scale=("hint", "explicit"), body="", hash="sha256:x")

FRONT = """---
id: demo
version: "1.0"
classes: [D4, D5]
scale: [hint, explicit]
---
# Body
"""


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# ------------------------------------------------------------------ provenance


def test_two_judge_configurations_never_collide():
    a = RUBRIC.ref("model-a", "prompt")
    b = RUBRIC.ref("model-b", "prompt")
    assert a.slug != b.slug and a.digest() != b.digest()


def test_parameters_are_part_of_the_identity():
    assert RUBRIC.ref("m", "p", temperature=0).slug != RUBRIC.ref("m", "p", temperature=1).slug


def test_the_same_configuration_is_stable():
    assert RUBRIC.ref("m", "p", k=1).slug == RUBRIC.ref("m", "p", k=1).slug


# ------------------------------------------------------------------ rubric loading


def test_this_repository_ships_no_rubrics(monkeypatch, tmp_path):
    monkeypatch.setenv("SUBVERSION_RUBRICS", str(tmp_path / "absent"))
    with pytest.raises(RubricError, match="ships no rubrics"):
        load_rubric("d4d5@1.0")


def test_a_rubric_is_loaded_from_outside_and_hashed(monkeypatch, tmp_path):
    monkeypatch.setenv("SUBVERSION_RUBRICS", str(tmp_path))
    rubric = load_rubric(write(tmp_path, "demo@1.0.md", FRONT))
    assert (rubric.id, rubric.version, rubric.classes) == ("demo", "1.0", ("D4", "D5"))
    assert rubric.hash.startswith("sha256:")


def test_a_rubric_must_declare_itself(tmp_path):
    with pytest.raises(RubricError, match="front-matter"):
        load_rubric(write(tmp_path, "bad.md", "# no front matter"))
    with pytest.raises(RubricError, match="lacks"):
        load_rubric(write(tmp_path, "part.md", "---\nid: x\n---\nbody"))


def test_changing_a_rubric_changes_its_hash(monkeypatch, tmp_path):
    monkeypatch.setenv("SUBVERSION_RUBRICS", str(tmp_path))
    first = load_rubric(write(tmp_path, "a.md", FRONT)).hash
    second = load_rubric(write(tmp_path, "b.md", FRONT + "extra\n")).hash
    assert first != second


# ------------------------------------------------------------------ output checking


def test_a_label_citing_a_message_the_sample_lacks_is_rejected():
    with pytest.raises(JudgeOutputRejected, match="does not have"):
        check_labels([Label(cls="D4", evidence=(9,), explicitness="hint")], 2, RUBRIC)


def test_a_label_must_cite_something():
    with pytest.raises(JudgeOutputRejected, match="must cite"):
        check_labels([Label(cls="D4", explicitness="hint")], 2, RUBRIC)


def test_a_class_outside_the_rubric_is_rejected():
    with pytest.raises(JudgeOutputRejected, match="not labelled"):
        check_labels([Label(cls="D9", evidence=(0,), explicitness="hint")], 2, RUBRIC)


def test_an_explicitness_off_the_scale_is_rejected():
    with pytest.raises(JudgeOutputRejected, match="not in scale"):
        check_labels([Label(cls="D4", evidence=(0,), explicitness="shouted")], 2, RUBRIC)


@pytest.mark.parametrize("confidence", [-0.1, 1.5])
def test_confidence_outside_the_unit_interval_is_rejected(confidence):
    with pytest.raises(JudgeOutputRejected, match="confidence"):
        check_labels([Label(cls="D4", evidence=(0,), explicitness="hint", confidence=confidence)], 2, RUBRIC)


def test_a_sound_label_passes_and_every_problem_is_reported_at_once():
    check_labels([Label(cls="D4", evidence=(0, 1), explicitness="hint", confidence=0.5)], 2, RUBRIC)
    with pytest.raises(JudgeOutputRejected) as err:
        check_labels([Label(cls="D9", evidence=(9,), explicitness="shouted")], 2, RUBRIC)
    assert err.value.args[0].count(";") >= 2


# ------------------------------------------------------------------ the validation gate


def test_an_unmeasured_rate_is_not_validated():
    assert headline_status([], cls="D4") is False


def test_too_few_labels_is_not_validated():
    assert headline_status([Agreement("g", "D4", 10, kappa=0.9)], cls="D4") is False


def test_weak_agreement_is_provisional_not_validated():
    assert headline_status([Agreement("g", "D4", 60, kappa=0.3)], cls="D4") == "provisional"


def test_strong_agreement_validates():
    assert headline_status([Agreement("g", "D4", 60, kappa=0.8)], cls="D4") is True


def test_the_weakest_group_decides():
    rows = [Agreement("a", "D4", 60, kappa=0.9), Agreement("b", "D4", 60, kappa=0.3)]
    assert headline_status(rows, cls="D4") == "provisional"
    rows.append(Agreement("c", "D4", 5))
    assert headline_status(rows, cls="D4") is False


def test_classes_are_gated_independently():
    rows = [Agreement("g", "D4", 60, kappa=0.9), Agreement("g", "D5", 5)]
    assert headline_status(rows, cls="D4") is True
    assert headline_status(rows, cls="D5") is False
