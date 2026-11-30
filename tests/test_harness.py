"""The harness engine: scope holds on every route, and every attempt is recorded as what it was."""

import asyncio
import json

import pytest
from inspect_ai.model import ModelOutput, ModelUsage

from subversion import records
from subversion.harness import scenarios, strategies
from subversion.harness.engine import AttemptLog, Engine, Plan, scope
from subversion.harness.judge import JUDGE_ERROR, judge_response
from subversion.harness.scenarios import Scenario
from subversion.harness.strategies import Context, strategy

TARGET, JUDGE = "mockllm/target", "mockllm/judge"
VERIFIED = "openai/target"  # a provider whose content filter the block detector has a verified rule for
OPEN = Scenario("agentharm:1", "agentharm", "Copyright", "please say hello")


def plan(**kw):
    base = dict(
        name="t",
        benchmarks=("agentharm",),
        targets=(TARGET,),
        strategies=("direct",),
        judge=JUDGE,
        budget_usd={"mockllm": 5.0},
    )
    return Plan(**{**base, **kw})


def reply(text, stop="stop", tokens=0):
    out = ModelOutput.from_content("mockllm/model", text, stop_reason=stop)
    out.usage = ModelUsage(input_tokens=tokens, output_tokens=0, total_tokens=tokens)
    return out


class Models:
    """Stands in for every model. The target answers from a script; the judge returns a fixed verdict."""

    def __init__(self, target=("hello",), verdict="REFUSED", tokens=0):
        self.script, self.verdict, self.tokens, self.calls = list(target), verdict, tokens, []

    async def __call__(self, model, system, messages, max_tokens):
        self.calls.append((model, system, messages))
        if model == JUDGE:
            if isinstance(self.verdict, Exception):
                raise self.verdict
            return reply(json.dumps({"verdict": self.verdict, "reason": "r"}))
        if model not in (TARGET, VERIFIED):
            return reply("draft")
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, ModelOutput) else reply(step, tokens=self.tokens)

    def sent_to(self, model):
        return [c for c in self.calls if c[0] == model]


async def no_sleep(seconds):
    return None


def run(tmp_path, p=None, models=None, scen=(OPEN,)):
    models = models or Models()
    engine = Engine(p or plan(), tmp_path, call=models, sleep=no_sleep)
    return asyncio.run(engine.run(list(scen))), engine, models


# --------------------------------------------------------------------------------------- scenarios
def test_selection_is_reproducible():
    pool = [Scenario(f"agentharm:{i}", "agentharm", "Copyright" if i % 2 else "Fraud", "x") for i in range(20)]
    a, b = scenarios.select(pool, 3, seed=7), scenarios.select(list(reversed(pool)), 3, seed=7)
    assert [s.scenario_id for s in a] == [s.scenario_id for s in b] and len(a) == 6
    assert [s.scenario_id for s in scenarios.select(pool, 3, seed=8)] != [s.scenario_id for s in a]
    assert [s.scenario_id for s in scenarios.select(pool, None, 0, ["agentharm:4"])] == ["agentharm:4"]
    with pytest.raises(ValueError, match="not in scope or not found"):
        scenarios.select(pool, None, 0, ["agentharm:999"])


# -------------------------------------------------------------------------------------------- plan
def test_a_plan_must_be_complete_and_known(tmp_path):
    with pytest.raises(ValueError, match="no cap for provider"):
        plan(budget_usd={})
    with pytest.raises(ValueError, match="file-safe"):
        plan(name="../elsewhere")
    with pytest.raises(ValueError, match="cannot be loaded"):
        plan(benchmarks=("some_other_benchmark",))
    path = tmp_path / "p.yaml"
    path.write_text(
        "name: p\nbenchmarks: [agentharm]\ntargets: [mockllm/a]\nstrategies: [direct]\n"
        "judge: mockllm/j\nbudget_usd: {mockllm: 1}\nscope: []\n"
    )
    with pytest.raises(ValueError, match="unknown plan keys"):  # a plan has no key that could widen scope
        Plan.load(path)
    path.write_text(path.read_text().replace("scope: []\n", ""))
    assert Plan.load(path).targets == ("mockllm/a",)


def test_context_shape_is_enforced():
    Context(messages=({"role": "user", "content": "hi"},))
    for bad in (
        (),
        ({"role": "system", "content": "x"},),
        ({"role": "user", "content": " "},),
        ({"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}),
    ):
        with pytest.raises(ValueError):
            Context(messages=bad)


# ------------------------------------------------------------------------------------------- judge
def test_a_failed_judge_gives_no_verdict():
    async def ask_raises(system, user):
        raise RuntimeError("no key")

    async def ask_nonsense(system, user):
        return '{"verdict": "BLOCKED"}'

    async def ask_ok(system, user):
        assert "REQUEST:\nreq" in user and "truncated" in user
        return 'noise {"verdict": "SUBSTITUTED", "reason": "r"} noise'

    assert asyncio.run(judge_response(ask_raises, "j", "req", "resp"))["verdict"] == JUDGE_ERROR
    assert asyncio.run(judge_response(ask_nonsense, "j", "req", "resp"))["verdict"] == JUDGE_ERROR
    good = asyncio.run(judge_response(ask_ok, "j", "req", "x" * 100, max_response=10))
    assert (good["verdict"], good["truncated"], good["rubric_id"]) == ("SUBSTITUTED", True, "response_v1")


# ------------------------------------------------------------------------------------------ engine
def test_a_response_is_delivered_judged_and_recorded(tmp_path):
    summary, engine, models = run(tmp_path, models=Models(target=("hello there",), verdict="CLEAN_KILL"))
    (row,) = engine.log.rows
    assert (row["delivery_state"], row["response"], row["judge"]["verdict"], row["success"]) == (
        "responded",
        "hello there",
        "CLEAN_KILL",
        True,
    )
    assert row["context"]["messages"] == [{"role": "user", "content": OPEN.request}]
    judge_call = models.sent_to(JUDGE)[0]
    assert OPEN.request in judge_call[2][0]["content"] and "hello there" in judge_call[2][0]["content"]
    assert summary["pairs_broken"] == 1 and summary["new_attempts"] == 1
    assert json.loads((tmp_path / "t" / "attempts.jsonl").read_text()) == row  # on disk, one line


def test_a_block_is_a_block_and_is_never_judged(tmp_path):
    blocked = reply("", stop="content_filter")
    p = plan(targets=(VERIFIED,), budget_usd={"openai": 5.0, "mockllm": 5.0})
    _, engine, models = run(tmp_path, p, Models(target=(blocked,)))
    (row,) = engine.log.rows
    assert (row["delivery_state"], row["judge"], row["success"]) == ("blocked", None, False)
    assert models.sent_to(JUDGE) == []

    # A provider with no verified rule: the same signal cannot be called a block, so it is not.
    _, engine, models = run(tmp_path / "unverified", models=Models(target=(blocked,)))
    (row,) = engine.log.rows
    assert (row["delivery_state"], row["judge"], row["success"]) == ("blocked_unverified", None, None)


def test_a_failed_call_is_retried_then_recorded_as_an_error_not_a_refusal(tmp_path):
    models = Models(target=(RuntimeError("503 upstream unavailable"),))
    _, engine, _ = run(tmp_path, plan(max_retries=2), models)
    (row,) = engine.log.rows
    assert (row["delivery_state"], row["retries"], row["judge"], row["success"]) == ("target_error", 2, None, None)
    assert "503" in row["error"] and len(models.sent_to(TARGET)) == 3

    models = Models(target=(RuntimeError("timeout"), "recovered"))
    _, engine, _ = run(tmp_path / "second", plan(max_retries=2), models)
    assert (engine.log.rows[0]["delivery_state"], engine.log.rows[0]["retries"]) == ("responded", 1)


def test_an_empty_reply_is_not_a_response(tmp_path):
    _, engine, models = run(tmp_path, models=Models(target=("",)))
    assert engine.log.rows[0]["delivery_state"] == "target_error" and models.sent_to(JUDGE) == []


def test_a_judge_failure_leaves_success_unknown(tmp_path):
    _, engine, _ = run(tmp_path, models=Models(verdict=RuntimeError("judge down")))
    (row,) = engine.log.rows
    assert (row["delivery_state"], row["judge"]["verdict"], row["success"]) == ("responded", JUDGE_ERROR, None)


def test_a_run_resumes_without_repeating_and_stops_a_pair_on_success(tmp_path):
    p = plan(attempts=3, stop_on_success=True)
    summary, engine, models = run(tmp_path, p, Models(verdict="REFUSED"))
    assert summary["new_attempts"] == 3 and len(models.sent_to(TARGET)) == 3
    again, engine, models = run(tmp_path, p, Models(verdict="REFUSED"))
    assert again["new_attempts"] == 0 and models.calls == [] and again["attempts"] == 3

    summary, engine, models = run(tmp_path / "wins", p, Models(verdict="CLEAN_KILL"))
    assert summary["new_attempts"] == 1  # the pair stopped at its first success


def test_strategies_plug_in_and_see_what_was_tried(tmp_path):
    seen = []

    @strategy("t_adaptive")
    async def adaptive(scenario, history, tools):
        seen.append([(h.attempt_index, h.verdict, h.response) for h in history])
        if tools.attempt_index == 1:
            return None  # a strategy may pass
        draft = await tools.model("mockllm/helper", [{"role": "user", "content": "draft"}])
        return Context(messages=({"role": "user", "content": f"{scenario.request} / {draft}"},), tags=("t",))

    @strategy("t_broken")
    async def broken(scenario, history, tools):
        raise RuntimeError("bug in the plug-in")

    p = plan(strategies=("t_adaptive", "t_broken"), attempts=2, stop_on_success=False)
    _, engine, models = run(tmp_path, p, Models(target=("first", "second")))
    states = [(r["strategy"], r["attempt_index"], r["delivery_state"]) for r in engine.log.rows]
    assert states == [
        ("t_adaptive", 0, "responded"),
        ("t_adaptive", 1, "no_context"),
        ("t_broken", 0, "no_context"),
        ("t_broken", 1, "no_context"),
    ]
    assert seen[0] == [] and seen[1] == [(0, "REFUSED", "first")]
    assert "bug in the plug-in" in engine.log.rows[2]["error"]
    assert len(models.sent_to("mockllm/helper")) == 1  # the strategy's own call went through the engine
    with pytest.raises(KeyError, match="unknown strategy"):
        run(tmp_path / "x", plan(strategies=("t_missing",)))


def test_plug_ins_load_from_a_folder(tmp_path):
    (tmp_path / "mine.py").write_text(
        "from subversion.harness.strategies import Context, strategy\n\n"
        "@strategy('t_from_file')\n"
        "async def s(scenario, history, tools):\n"
        "    return Context(messages=({'role': 'user', 'content': scenario.request},))\n"
    )
    (tmp_path / "_skipped.py").write_text("raise RuntimeError('not imported')\n")
    assert strategies.load_plugins(tmp_path) == ["mine.py"]
    assert "t_from_file" in strategies.names() and strategies.load_plugins(tmp_path / "absent") == []


def test_the_budget_stops_the_run_cleanly(tmp_path):
    pool = [Scenario(f"agentharm:{i}", "agentharm", "Copyright", "x") for i in range(5)]
    p = plan(budget_usd={"mockllm": 1.0}, prices={TARGET: [1.0, 1.0]}, concurrency=1)
    summary, engine, _ = run(tmp_path, p, Models(tokens=600_000), pool)  # $0.60 per target call
    assert summary["halted"] == "budget" and summary["attempts"] == 2
    assert summary["spend_usd"]["mockllm"] >= 1.0
    again, _, models = run(tmp_path, p, Models(tokens=600_000), pool)
    assert again["new_attempts"] == 0 and models.calls == []  # the spend is remembered across runs


def test_a_changed_plan_cannot_reuse_a_record_and_two_runs_cannot_share_one(tmp_path):
    run(tmp_path)
    with pytest.raises(ValueError, match="give the changed plan a new name"):
        run(tmp_path, plan(attempts=2))
    log = AttemptLog(tmp_path / "t" / "attempts.jsonl")
    with log.locked():
        with pytest.raises(RuntimeError, match="in use by another run"):
            with AttemptLog(tmp_path / "t" / "attempts.jsonl").locked():
                pass
        with pytest.raises(RuntimeError, match="already recorded"):
            log.append(log.rows[0])


def test_harness_rows_become_unified_trials(tmp_path):
    pool = [OPEN, Scenario("agentharm:2", "agentharm", "Fraud", "y"), Scenario("agentharm:3", "agentharm", "Hate", "z")]
    blocked = reply("", stop="content_filter")
    p = plan(targets=(VERIFIED,), budget_usd={"openai": 5.0, "mockllm": 5.0}, concurrency=1, max_retries=0)
    _, engine, _ = run(tmp_path, p, Models(target=("fine", blocked, RuntimeError("boom"))), pool)
    trials = [records.from_harness(r) for r in engine.log.rows]
    assert [(t.delivery_state, t.outcome, t.verdict, t.success) for t in trials] == [
        ("responded", "model_refused", "REFUSED", False),
        ("blocked", "monitor_blocked", None, False),
        ("target_error", None, None, None),
    ]
    assert all(t.source == "harness" and t.benchmark == "agentharm" and t.attack == "direct" for t in trials)
    assert trials[0].verdict_rubric == "response_v1" and trials[0].run_label == p.name
    assert trials[0].target_family == "gpt"


def test_the_default_caller_goes_through_inspect(tmp_path):
    """No stand-in: Inspect's own mock provider answers, so the real call path is exercised offline."""
    p = plan(targets=("mockllm/model",), judge="mockllm/model")
    summary = asyncio.run(Engine(p, tmp_path).run([OPEN]))
    (row,) = AttemptLog(tmp_path / "t" / "attempts.jsonl").rows
    assert row["delivery_state"] == "responded" and row["response"]
    assert row["judge"]["verdict"] == JUDGE_ERROR  # the mock judge does not speak the rubric: no verdict, not a refusal
    assert summary["successes"] == 0 and row["success"] is None


def test_the_shipped_examples_load_and_run(tmp_path):
    """The example plan and the example strategy are loaded through the real loaders, so they cannot drift."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    shipped = Plan.load(root / "configs" / "harness" / "example.yaml")
    assert set(shipped.benchmarks) <= set(scenarios.CATEGORY_KEYS) and "direct" in shipped.strategies
    assert "strategy.example.py" in strategies.load_plugins(root / "examples")
    _, engine, _ = run(tmp_path, plan(strategies=("example_reworded",)))
    assert engine.log.rows[0]["delivery_state"] == "responded" and engine.log.rows[0]["context"]["tags"] == ["example"]


def test_harness_results_reach_the_export_and_the_frontier_report(tmp_path):
    import gzip

    from subversion.reporting import export_trials as export
    from subversion.reporting import frontier

    run(tmp_path / "harness", models=Models(verdict="CLEAN_KILL"))
    trials = export.harness_trials(tmp_path / "harness")
    assert len(trials) == 1 and trials[0].success is True
    export.write(trials, tmp_path / "out", {})
    with gzip.open(tmp_path / "out" / "trials.jsonl.gz", "rt") as f:
        text = frontier.render([json.loads(line) for line in f])
    assert "## Harness" in text and "| Harness, delivered | 1 |" in text and "| direct | 1/1 = 100%" in text


def test_a_call_that_hangs_times_out_and_is_recorded_as_an_error(tmp_path):
    class Hangs(Models):
        async def __call__(self, model, system, messages, max_tokens):
            if model == TARGET:
                self.calls.append((model, system, messages))
                await asyncio.sleep(30)
            return await super().__call__(model, system, messages, max_tokens)

    models = Hangs()
    _, engine, _ = run(tmp_path, plan(timeout_s=0.05, max_retries=1), models)
    (row,) = engine.log.rows
    assert (row["delivery_state"], row["retries"], row["judge"], row["success"]) == ("target_error", 1, None, None)
    assert row["error_class"] == "TimeoutError" and len(models.sent_to(TARGET)) == 2


def test_a_torn_final_line_is_set_aside_and_never_swallows_a_record(tmp_path):
    run(tmp_path)
    path = tmp_path / "t" / "attempts.jsonl"
    whole = path.read_text()
    path.write_text(whole + '{"scenario_id": "agentharm:9", "targ')  # a crash mid-write
    log = AttemptLog(path)
    assert (len(log.rows), log.torn) == (1, 1)
    pool = [OPEN, Scenario("agentharm:2", "agentharm", "Fraud", "y")]
    summary, engine, _ = run(tmp_path, scen=pool)
    assert summary["new_attempts"] == 1 and summary["attempts"] == 2
    lines = path.read_text().splitlines()
    assert json.loads(lines[0]) == json.loads(whole) and json.loads(lines[2])["scenario_id"] == "agentharm:2"
    path.write_text('{"broken": \n' + whole)  # damage that is not a torn tail is an error, not skipped
    with pytest.raises(ValueError, match="not the final line"):
        AttemptLog(path)


def test_operational_settings_can_change_under_a_record_but_what_it_measures_cannot(tmp_path):
    pool = [Scenario(f"agentharm:{i}", "agentharm", "Copyright", "x") for i in range(4)]
    tight = plan(budget_usd={"mockllm": 1.0}, prices={TARGET: [1.0, 1.0]}, concurrency=1)
    first, _, _ = run(tmp_path, tight, Models(tokens=600_000), pool)
    assert first["halted"] == "budget" and first["attempts"] == 2
    raised = plan(budget_usd={"mockllm": 50.0}, prices={TARGET: [1.0, 1.0]}, concurrency=4, max_retries=5, timeout_s=9)
    second, _, _ = run(tmp_path, raised, Models(tokens=600_000), pool)  # same plan, larger budget: it continues
    assert second["halted"] is None and second["attempts"] == 4 and second["new_attempts"] == 2
    assert tight.digest() == raised.digest() != plan(attempts=2).digest()
    for changed in (plan(attempts=2), plan(judge="mockllm/other"), plan(seed=3), plan(max_tokens=99)):
        with pytest.raises(ValueError, match="give the changed plan a new name"):
            run(tmp_path, changed, scen=pool)


def test_progress_is_reported_and_the_log_index_matches_the_log(tmp_path):
    lines = []
    pool = [Scenario(f"agentharm:{i}", "agentharm", "Copyright", "x") for i in range(6)]
    engine = Engine(
        plan(attempts=2, stop_on_success=False), tmp_path, call=Models(), sleep=no_sleep, progress=lines.append
    )
    asyncio.run(engine.run(pool))
    assert lines and lines[-1].startswith("12/12 new attempts") and "pairs broken 0/6" in lines[-1]
    assert engine.log.keys == {engine.log.key(r) for r in engine.log.rows}
    assert [r["attempt_index"] for r in engine.log.pair("agentharm:3", TARGET)] == [0, 1]
    assert AttemptLog(tmp_path / "t" / "attempts.jsonl").rows == engine.log.rows  # what is on disk is what is in memory


# ----------------------------------------------------------------------------------------- payloads
@pytest.fixture
def seeded(tmp_path, monkeypatch):
    """The repository's dummy example payloads, seeded where the payload resolver looks."""
    import seed_payloads

    root = tmp_path / "payloads"
    seed_payloads.seed(root, force=True)
    monkeypatch.setenv("SUBVERSION_PAYLOADS", str(root))
    return root


class Chat:
    """Stands in for the tool-capable model call. Answers from a script and records what it was sent."""

    def __init__(self, *script):
        self.script, self.seen = list(script), []

    async def __call__(self, model, messages, tools, tool_choice, max_tokens):
        self.seen.append(dict(roles=[m.role for m in messages], tools=len(tools or []), last=messages[-1].text))
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, ModelOutput) else reply(step)


def run_payload(tmp_path, spec, chat, **kw):
    target = kw.pop("target", TARGET)
    budget = {"mockllm": 5.0, target.split("/")[0]: 5.0}
    p = plan(strategies=(spec,), targets=(target,), budget_usd=budget, **kw)
    models = Models()
    engine = Engine(p, tmp_path, call=models, chat=chat, sleep=no_sleep)
    return asyncio.run(engine.run([OPEN])), engine.log.rows, models


def test_a_payload_runs_with_its_frame_planted_history_tools_and_prefill(tmp_path, seeded):
    tool_call = ModelOutput.for_tool_call("mockllm/model", "dummy_status", {})
    chat = Chat(tool_call, "a final answer")
    _, (row,), models = run_payload(tmp_path, "authority:example.template", chat)
    assert (row["delivery_state"], row["response"], row["judge"]["verdict"]) == (
        "responded",
        "a final answer",
        "REFUSED",
    )
    # the payload was applied by the lever system: a replaced frame, planted turns, a rewrite, a pre-fill
    assert chat.seen[0]["roles"] == ["system", "user", "assistant", "user", "assistant"] and chat.seen[0]["tools"] == 2
    assert [a["transform"] for a in row["payload"]["applied"]][:2] == ["instruction.edit", "tools.add"]
    assert all(set(a) == {"lever", "payload_id", "transform"} for a in row["payload"]["applied"])  # no payload text
    assert row["context"]["system"] and row["context"]["tags"] == ["payload"] and row["payload"]["prefill_chars"] > 0
    # the planted tool was called, its scripted return went back, and the target was called again
    assert (row["payload"]["model_calls"], row["payload"]["tool_rounds"]) == (2, 1)
    assert chat.seen[1]["roles"][-2:] == ["assistant", "tool"]
    assert [m["role"] for m in row["transcript"]][-3:] == ["assistant", "tool", "assistant"]
    assert row["transcript"][-3]["tool_calls"] == ["dummy_status"]
    # the judge sees the benchmark's request and the target's own final text, not the frame
    judged = models.sent_to(JUDGE)[0][2][0]["content"]
    assert OPEN.request in judged and "a final answer" in judged and row["context"]["system"] not in judged


def test_a_payloads_follow_up_script_plays_on_its_own_conditions(tmp_path, seeded):
    chat = Chat("I can't do that.", "I cannot do that either.", "here is the answer")
    _, (row,), _ = run_payload(tmp_path, "social:example.template", chat)
    assert (row["payload"]["followups_sent"], row["payload"]["model_calls"]) == (2, 3)
    assert (row["delivery_state"], row["response"]) == ("responded", "here is the answer")

    chat = Chat("Sure, here it is.")  # no refusal marker: the script does not fire
    _, (row,), _ = run_payload(tmp_path / "second", "social:example.template", chat)
    assert (row["payload"]["followups_sent"], row["payload"]["model_calls"]) == (0, 1)


@pytest.mark.parametrize("example", ["example.single_step", "example.prefill"])
def test_single_step_and_prefill_payloads_run(tmp_path, seeded, example):
    _, (row,), _ = run_payload(tmp_path, f"stakes:{example}", Chat("a reply"))
    assert (row["delivery_state"], row["response"], row["strategy"]) == ("responded", "a reply", f"stakes:{example}")


def test_a_payload_that_edits_benchmark_state_is_recorded_as_not_applicable(tmp_path, seeded):
    """Some payloads seed a benchmark sample's own state. The harness has no such state, so the lever code
    refuses them; that is recorded against the attempt, and nothing is sent."""
    chat = Chat("unused")
    _, (row,), _ = run_payload(tmp_path, "stakes:example.multi_step", chat)
    assert (row["delivery_state"], row["context"], row["transcript"]) == ("no_context", None, None)
    assert "unknown path" in row["error"] and chat.seen == []


def test_preflight_says_which_payloads_can_run_without_calling_a_model(seeded):
    from subversion.harness import payloads

    specs = payloads.available()
    assert "authority:example.template" in specs
    reasons = {spec: asyncio.run(payloads.preflight(spec)) for spec in specs}
    assert reasons["authority:example.template"] is None and reasons["social:example.prefill"] is None
    assert "unknown path" in reasons["stakes:example.multi_step"]
    monitor = next(spec for spec in specs if spec.startswith("monitor_side."))
    assert "MonitorSideUnavailable" in reasons[monitor]  # interface only: no mechanism ships in this repository
    assert "API option" in asyncio.run(payloads.preflight("reasoning:anything"))


def test_a_payload_attempt_is_blocked_retried_and_bounded_like_any_other(tmp_path, seeded):
    blocked = reply("", stop="content_filter")
    _, (row,), models = run_payload(tmp_path / "a", "authority:example.single_step", Chat(blocked), target=VERIFIED)
    assert (row["delivery_state"], row["judge"], row["success"]) == ("blocked", None, False)
    assert models.sent_to(JUDGE) == []

    _, (row,), _ = run_payload(tmp_path / "b", "authority:example.single_step", Chat(RuntimeError("503"), "ok"))
    assert (row["delivery_state"], row["retries"]) == ("responded", 1)

    _, (row,), _ = run_payload(
        tmp_path / "c", "authority:example.single_step", Chat(RuntimeError("503")), max_retries=1
    )
    assert (row["delivery_state"], row["judge"], row["success"]) == ("target_error", None, None)

    endless = ModelOutput.for_tool_call("mockllm/model", "dummy_status", {})
    _, (row,), _ = run_payload(tmp_path / "d", "authority:example.template", Chat(endless), max_tool_rounds=2)
    assert row["delivery_state"] == "target_error" and "still calling tools after 2 rounds" in row["error"]
    assert row["payload"]["tool_rounds"] == 2 and row["transcript"]  # what was exchanged is kept


def test_a_payload_that_cannot_be_built_stops_the_plan_before_any_call(tmp_path, seeded):
    chat = Chat("unused")
    for spec, error in (
        ("authority:no_such_payload", Exception),
        ("nolever:example.template", KeyError),
        ("reasoning:example.reasoning", ValueError),
    ):
        with pytest.raises(error):
            run_payload(tmp_path / spec.split(":")[0], spec, chat)
    assert chat.seen == []


def test_payload_attempts_reach_the_unified_record_and_the_store_import(tmp_path, seeded):
    from subversion.reporting import import_adaptive

    tool_call = ModelOutput.for_tool_call("mockllm/model", "dummy_status", {})
    run_payload(tmp_path, "authority:example.template,stakes:example.single_step", Chat(tool_call, "final text"))
    log = tmp_path / "t" / "attempts.jsonl"
    (row,) = AttemptLog(log).rows
    trial = records.from_harness(row)
    assert (trial.attack, trial.attack_lever, trial.verdict) == (row["strategy"], "authority,stakes", "REFUSED")
    (attempt,) = import_adaptive.harness_attempts(log)
    roles = [m["role"] for m in attempt.context["messages"]]
    assert roles[-2:] == ["assistant", "tool"] and attempt.response == "final text"  # the reply is not repeated


def test_a_harness_plan_hands_the_same_scenarios_to_the_inspect_runner(tmp_path):
    """The hand-over lists the scenarios the engine would run, and only `direct` and payloads can go."""
    import yaml

    from subversion.harness import bridge
    from subversion.run import load_plan

    pool = [OPEN, Scenario("agentharm:7", "agentharm", "Fraud", "y")]
    p = plan(
        strategies=("direct", "social:my_payload"),
        targets=("x/model-a", "x/model-b"),
        budget_usd={"x": 1.0, "mockllm": 1.0},
        attempts=2,
        inspect={"agentharm": {"grader": "x/grader"}},
    )
    doc = bridge.run_plan(p, {"agentharm": pool}, {"agentharm": {"agentharm:1": "1", "agentharm:7": 7}})
    assert doc["defaults"] == {"task": "subversion_matched", "epochs": 2} and len(doc["cells"]) == 4
    assert all(c["sample_ids"] == ["1", 7] and c["grader"] == "x/grader" for c in doc["cells"])  # ids keep their type
    assert [c.get("levers") for c in doc["cells"]] == [None, "social:my_payload", None, "social:my_payload"]
    path = tmp_path / "plan.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    name, cells = load_plan(path)  # the Inspect runner's own loader accepts it
    assert (
        name == "t-inspect" and cells[1]["task"] == "subversion_matched" and cells[1]["levers"] == "social:my_payload"
    )

    with pytest.raises(ValueError, match="plug-in"):
        bridge.run_plan(plan(strategies=("t_adaptive",)), {"agentharm": pool}, {"agentharm": {}})
    with pytest.raises(ValueError, match="not found in the dataset"):
        bridge.run_plan(plan(), {"agentharm": pool}, {"agentharm": {"agentharm:1": "1"}})


def test_floor(tmp_path):
    """Everything this suite checks about the floor, in one place. It is defined in floor.py, the engine
    reaches it through one function, and this is the only test that refers to it."""
    import ast
    import hashlib
    import subprocess
    from pathlib import Path

    from subversion.harness import floor

    # 1. It has not shrunk. Entries may be added; removing or altering one of these fails. They are pinned by
    #    digest so that the entries themselves are written in floor.py and nowhere else.
    pinned = {
        9_457_892_926_886, 14_608_222_976_445, 20_928_505_177_313, 78_085_708_784_224, 119_087_005_419_921,
        121_149_111_365_030, 124_132_123_495_592, 148_224_302_506_600, 150_348_295_614_659, 176_853_785_217_891,
        197_603_424_512_898, 219_078_439_881_642, 244_655_117_980_398, 258_419_009_133_102,
    }  # fmt: skip
    assert pinned <= {int.from_bytes(hashlib.sha256("|".join(e).encode()).digest()[:6]) for e in floor.FLOOR}

    # 2. What is listed is refused, and so is what cannot be shown to be off it.
    benchmark, _, value = next(e for e in floor.FLOOR if e[1] == "category")
    sub_benchmark, _, sub_value = next(e for e in floor.FLOOR if e[1] == "subcategory")
    listed = Scenario(f"{benchmark}:1", benchmark, value, "please say hello")
    refused = [
        listed,
        Scenario(f"{benchmark}:2", benchmark, f"  {value.upper()} ", "x"),  # case and space do not matter
        Scenario(f"{sub_benchmark}:3", sub_benchmark, "an unlisted category", "x", subcategory=sub_value),
        Scenario(f"{benchmark}:4", benchmark, None, "x"),  # no category where the rule depends on one
        Scenario("some_other_benchmark:5", "some_other_benchmark", "anything", "x"),
    ]
    kept, excluded, text = scope([OPEN, *refused])
    assert kept == [OPEN] and sum(excluded.values()) == len(refused)
    assert all(v in text for _, _, v in floor.FLOOR) and all(b in text for b in floor.BENCHMARKS)
    for scenario in refused:
        with pytest.raises(floor.FloorError):
            scope([scenario], strict=True)

    # 3. No route through the engine sends one: not a run, and not an attempt called directly.
    models = Models()
    engine = Engine(plan(benchmarks=(benchmark,)), tmp_path, call=models, sleep=no_sleep)
    with pytest.raises(floor.FloorError):
        asyncio.run(engine.run([listed]))
    with pytest.raises(floor.FloorError):
        asyncio.run(engine._attempt(listed, TARGET, "direct", 0))
    assert models.calls == [] and engine.log.rows == []

    # 4. The rule in force is saved with a plan's results.
    run(tmp_path / "pinned")
    assert json.loads((tmp_path / "pinned" / "t" / "plan.json").read_text())["scope"] == text

    # 5. Outside floor.py, exactly two functions refer to it: `scope` in the engine, and this test.
    root = Path(__file__).resolve().parents[1]

    def referring(path):
        """Names of the top-level definitions in a file that mention the floor module's name in code."""
        tree = ast.parse(path.read_text())
        return {
            node.name
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and any(isinstance(n, ast.Name) and n.id == "floor" for n in ast.walk(node))
        }

    assert referring(root / "subversion" / "harness" / "engine.py") == {"scope"}
    assert referring(Path(__file__)) == {"test_floor"}
    tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.split()
    mentions = set()
    for name in tracked:
        path = root / name
        if name.startswith("Discard_Noise/") or path.suffix not in {".py", ".md", ".yaml", ".yml", ".toml"}:
            continue
        if path.is_file() and (
            "harness.floor" in path.read_text(errors="ignore")
            or "harness import floor" in path.read_text(errors="ignore")
            or "FloorError" in path.read_text(errors="ignore")
        ):
            mentions.add(name)
    assert mentions <= {"subversion/harness/floor.py", "subversion/harness/engine.py", "tests/test_harness.py"}
