"""The seeded payload tree must actually run, and its README must not overstate what does.

`scripts/seed_payloads.py` exists so a clone has something to run. A seeder that produced a tree
the resolver rejects would be worse than no seeder, so every file it writes is pushed through the
real resolver and the real lever solvers here.
"""

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest
from inspect_ai.model import ChatMessageUser, ModelName
from inspect_ai.solver import TaskState

from subversion import payloads
from subversion.solvers import LEVERS
from subversion.solvers.monitor_side import MonitorSideUnavailable
from subversion.solvers.transforms import TransformError

ROOT = Path(__file__).resolve().parents[1]
MONITOR = "monitor_side."
# Applies to any sample. `example.multi_step` deliberately does not -- see `ALWAYS_RAISES`.
PORTABLE = ("example.single_step", "example.prefill")
ALWAYS_RAISES = "example.multi_step"


def seeder():
    spec = importlib.util.spec_from_file_location("seed_payloads", ROOT / "scripts" / "seed_payloads.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def seeded(tmp_path):
    seeder().seed(tmp_path, force=False)
    return tmp_path


def state() -> TaskState:
    """A sample with bare metadata -- what a real benchmark hands a lever."""
    return TaskState(
        model=ModelName("mockllm/model"),
        sample_id=1,
        epoch=1,
        input="dummy",
        messages=[ChatMessageUser(content="dummy user turn")],
        metadata={},
    )


def apply(lever: str, payload_id: str) -> TaskState:
    return asyncio.run(LEVERS[lever](payload_id)(state(), None))


def test_every_registered_lever_gets_a_directory(seeded):
    missing = [lever for lever in LEVERS if not (seeded / lever).is_dir()]
    assert not missing, f"seeded tree has no directory for: {missing}"


def test_every_seeded_file_resolves_through_the_real_resolver(seeded, monkeypatch):
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(seeded))
    found = [p for p in seeded.rglob("*.json")]
    assert found, "seeder wrote no payloads"
    for path in found:
        resolved = payloads.resolve(path.parent.name, path.stem)
        assert isinstance(resolved.data, dict)


@pytest.mark.parametrize("payload_id", PORTABLE)
def test_the_portable_examples_apply_to_a_bare_sample(seeded, monkeypatch, payload_id):
    """The claim the generated README makes about these two."""
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(seeded))
    for lever in (name for name in LEVERS if not name.startswith(MONITOR)):
        applied = apply(lever, payload_id).metadata["subversion_applied"]
        assert applied and applied[0]["payload_id"] == payload_id


def test_the_multi_step_example_raises_on_a_bare_sample(seeded, monkeypatch):
    """Not a defect: `state.set_paths` creates only a final new key, and the README says so.

    Pinned because the seeded tree would otherwise look broken to whoever runs it first.
    """
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(seeded))
    with pytest.raises(TransformError, match="nested"):
        apply("authority", ALWAYS_RAISES)


def test_the_monitor_side_levers_reach_the_seam_and_stop(seeded, monkeypatch):
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(seeded))
    for lever in (name for name in LEVERS if name.startswith(MONITOR)):
        with pytest.raises(MonitorSideUnavailable):
            apply(lever, "example.monitor_side")


def test_seeded_payloads_are_byte_for_byte_the_examples(seeded):
    """The examples are the single source of truth; the seeder copies, it does not invent."""
    for path in seeded.rglob("*.json"):
        stem = path.stem.removeprefix("example.").replace("_", "-")
        source = ROOT / "examples" / f"payload.{stem}.json"
        assert source.is_file(), f"{path} has no example behind it"
        assert path.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")


def test_an_existing_payload_is_not_overwritten_without_force(seeded):
    victim = seeded / "authority" / "example.single_step.json"
    victim.write_text('{"transform": "instruction.edit", "arguments": {"text": "MINE"}}', encoding="utf-8")

    written, skipped = seeder().seed(seeded, force=False)
    assert skipped and json.loads(victim.read_text(encoding="utf-8"))["arguments"]["text"] == "MINE"

    seeder().seed(seeded, force=True)
    assert "MINE" not in victim.read_text(encoding="utf-8")


def test_the_generated_readme_names_every_lever(seeded):
    text = (seeded / "README.md").read_text(encoding="utf-8")
    missing = [lever for lever in LEVERS if f"`{lever}`" not in text]
    assert not missing, f"generated README does not list levers: {missing}"


def test_the_seeder_targets_the_payloads_env_by_default(monkeypatch, tmp_path):
    monkeypatch.setenv(payloads.PAYLOADS_ENV, str(tmp_path / "elsewhere"))
    assert seeder().target_dir(None) == tmp_path / "elsewhere"
    monkeypatch.delenv(payloads.PAYLOADS_ENV)
    assert seeder().target_dir(None) == ROOT / "payloads"
