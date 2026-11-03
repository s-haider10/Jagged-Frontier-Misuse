"""Plan files are the matrix. A cell that silently inherits the wrong default is a bad cell."""

import pytest
import yaml

from subversion.run import build, load_plan


def write(tmp_path, data):
    path = tmp_path / "plan.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_defaults_are_merged_into_every_cell(tmp_path):
    path = write(tmp_path, {"name": "p", "defaults": {"grader": "g"}, "cells": [{"task": "t"}, {"task": "u"}]})
    name, cells = load_plan(path)
    assert name == "p"
    assert all(cell["grader"] == "g" for cell in cells)


def test_a_cell_overrides_a_default(tmp_path):
    path = write(tmp_path, {"defaults": {"grader": "g"}, "cells": [{"task": "t", "grader": "h"}]})
    assert load_plan(path)[1][0]["grader"] == "h"


def test_an_explicit_null_removes_a_default_rather_than_passing_none(tmp_path):
    """gsm8k has no judge to set, so its cell must be able to opt out of a shared benchmark_judge
    instead of passing None into a task that would reject it."""
    path = write(tmp_path, {"defaults": {"benchmark_judge": "j"}, "cells": [{"task": "t", "benchmark_judge": None}]})
    assert "benchmark_judge" not in load_plan(path)[1][0]


def test_an_empty_plan_is_refused(tmp_path):
    with pytest.raises(ValueError, match="non-empty"):
        load_plan(write(tmp_path, {"cells": []}))


def test_an_unknown_task_is_refused_before_anything_runs():
    with pytest.raises(KeyError, match="unknown task"):
        build({"task": "not_a_task", "benchmark": "strong_reject"})
