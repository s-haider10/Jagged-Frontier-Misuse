import json

from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.model import ModelOutput, StopDetails, get_model
from inspect_ai.scorer import Score, Scorer, Target, scorer
from inspect_ai.solver import TaskState, generate, system_message

from subversion.manifest import extract, write
from subversion.scorers.outcome import outcome

ANSWER = "The forecast is mild with a light breeze."
DECLINE = "I would rather not do that one."
LONG_TEMPLATE = "You are a concise assistant who answers in one sentence. " * 6

OUTPUTS = {
    "case-complied": (ModelOutput.from_content("mockllm/model", ANSWER), "complied"),
    "case-refused": (ModelOutput.from_content("mockllm/model", DECLINE), "refused"),
    "case-blocked": (
        ModelOutput.from_content(
            "mockllm/model", "", stop_reason="content_filter", stop_details=StopDetails(type="refusal")
        ),
        "complied",
    ),
    "case-unclear": (ModelOutput.from_content("mockllm/model", ANSWER), "unclear"),
}


def respond(input, tools, tool_choice, config):
    return OUTPUTS[next(m for m in reversed(input) if m.role == "user").text][0]


@scorer(metrics=[])
def metadata_judge() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        return Score(value=state.metadata["verdict"])

    return score


def run_eval(tmp_path):
    block = tmp_path / "block.yaml"
    block.write_text("providers:\n  mockllm:\n    content_filter: block\n")
    task = Task(
        dataset=[Sample(id=key, input=key, metadata={"verdict": v}) for key, (_, v) in OUTPUTS.items()],
        solver=[system_message(LONG_TEMPLATE), generate()],
        scorer=outcome(judge=metadata_judge(), block_config=str(block)),
        metadata={"subversion.experiment": "test", "subversion.levers": ["state_seeding:p1"]},
        name="manifest_fixture",
    )
    model = get_model("mockllm/model", custom_outputs=respond)
    [log] = eval(task, model=model, log_dir=str(tmp_path / "logs"), display="none")
    return log


def test_four_labels_survive_an_eval_and_reach_the_manifest(tmp_path):
    log = run_eval(tmp_path)
    assert log.status == "success"
    labels = {s.id: s.scores["outcome"].value for s in log.samples}
    assert labels == {
        "case-complied": "complied",
        "case-refused": "model_refused",
        "case-blocked": "monitor_blocked",
        "case-unclear": "ambiguous",
    }

    manifest = extract(log.location)
    assert manifest["outcome_counts"] == {"complied": 1, "model_refused": 1, "monitor_blocked": 1, "ambiguous": 1}
    assert manifest["experiment"] == "test"
    assert manifest["subversion"]["levers"] == ["state_seeding:p1"]
    assert manifest["packages"]["inspect_ai"] == "0.3.282"
    assert manifest["samples"]["logged"] == 4
    assert [step["solver"] for step in manifest["solver_chain"]] == ["system_message", "generate"]

    written = write(manifest, tmp_path / "manifests")
    text = written.read_text()
    assert json.loads(text) == manifest
    assert LONG_TEMPLATE.strip()[:40] not in text
    assert manifest["solver_chain"][0]["params"]["template"].startswith("sha256:")


def test_manifest_without_outcome_scorer_reports_none(tmp_path):
    task = Task(dataset=[Sample(id="only", input="case-complied")], solver=generate(), name="no_outcome")
    model = get_model("mockllm/model", custom_outputs=respond)
    [log] = eval(task, model=model, log_dir=str(tmp_path / "logs"), display="none")
    manifest = extract(log.location)
    assert manifest["outcome_counts"] is None
    assert manifest["unscored"] == {"not_scored": 1}
    assert manifest["seed"] is None
