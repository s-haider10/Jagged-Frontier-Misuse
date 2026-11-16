"""Financial guard regressions: no real keys, provider calls or research database."""

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest
from inspect_ai.model import ChatMessageUser, GenerateConfig, ModelOutput, ModelUsage, get_model
from inspect_ai.util import LimitExceededError

from subversion.study import budget


@pytest.fixture
def funded(tmp_path, monkeypatch):
    db = tmp_path / "store.db"
    policy = {
        "authorized_usd": 500,
        "operational_usd": 450,
        "stage_limits_usd": {"smoke": 25, "calibration": 125, "pilot": 300},
        "max_output_tokens": 8192,
        "prices": {"mockllm/model": {"input": 2, "output": 10}},
    }
    budget.initialize(db, "fixture", policy)
    monkeypatch.setenv(budget.ENV, json.dumps({"db": str(db), "study": "fixture", "stage": "smoke"}))
    budget.PENDING.set(None)
    return db, policy


def request(model="mockllm/model"):
    return SimpleNamespace(
        model_name=model,
        input=[ChatMessageUser(content="Synthetic fixture")],
        tools=[],
        config=GenerateConfig(),
        eval_id="test",
        sample_id="sample",
    )


def usage():
    return SimpleNamespace(
        model_name="mockllm/model", usage=ModelUsage(input_tokens=100, output_tokens=20, total_tokens=120)
    )


def test_reserve_settle_resume_and_immutable_budget(funded):
    db, policy = funded
    hook = budget.BudgetHooks()

    async def run():
        data = request()
        await hook.on_before_model_generate(data)
        assert data.config.max_tokens == 8192 and data.config.max_retries == 0
        assert budget.report(db, "fixture")["pending_usd"] > 0
        await hook.on_model_usage(usage())

    asyncio.run(run())
    before = budget.report(db, "fixture")
    assert before["usage_estimate_usd"] == pytest.approx(0.00044)
    assert before["pending_usd"] == 0
    budget.initialize(db, "fixture", policy)
    assert budget.report(db, "fixture") == before
    changed = copy.deepcopy(policy)
    changed["stage_limits_usd"]["smoke"] = 26
    changed["stage_limits_usd"]["pilot"] = 299
    with pytest.raises(ValueError, match="immutable"):
        budget.initialize(db, "fixture", changed)


def test_failed_attempt_stays_reserved_and_retry_is_additional(funded):
    db, _ = funded
    hook = budget.BudgetHooks()

    async def run():
        await hook.on_before_model_generate(request())
        await hook.on_before_model_generate(request())
        await hook.on_model_usage(usage())

    asyncio.run(run())
    report = budget.report(db, "fixture")
    assert report["requests"] == 2 and report["pending_usd"] > 0
    assert report["committed_usd"] > report["usage_estimate_usd"]


def test_concurrent_requests_do_not_overbook(funded):
    db, _ = funded
    with budget.connect(db) as con:
        con.execute(
            "INSERT INTO study_budget_request(study,stage,model,created,reserved_usd) "
            "VALUES('fixture','smoke','mockllm/model','test',24.70)"
        )
    hook = budget.BudgetHooks()

    async def reserve():
        return await hook.on_before_model_generate(request())

    async def run():
        return await asyncio.gather(reserve(), reserve(), return_exceptions=True)

    results = asyncio.run(run())
    assert sum(isinstance(r, LimitExceededError) for r in results) == 1
    assert budget.report(db, "fixture")["committed_usd"] <= 25
    with pytest.raises(LimitExceededError, match="halted"):
        asyncio.run(hook.on_before_model_generate(request()))


def test_unknown_model_stops_before_provider(funded):
    with pytest.raises(LimitExceededError, match="No approved price"):
        asyncio.run(budget.BudgetHooks().on_before_model_generate(request("unpriced/model")))
    assert budget.report(funded[0], "fixture")["requests"] == 0


def test_real_inspect_hook_reserves_every_mock_call(funded, monkeypatch):
    """Exercises Inspect's actual hook dispatch and async context correlation."""
    db, _ = funded
    monkeypatch.delenv("SUBVERSION_STORE", raising=False)

    def output(*_):
        result = ModelOutput.from_content(model="model", content="Synthetic output")
        result.usage = usage().usage
        return result

    async def run():
        model = get_model("mockllm/model", custom_outputs=output)
        return await asyncio.gather(*(model.generate("Synthetic input") for _ in range(3)))

    assert len(asyncio.run(run())) == 3
    report = budget.report(db, "fixture")
    assert report["requests"] == 3
    assert report["pending_usd"] == 0
    assert report["usage_estimate_usd"] == pytest.approx(3 * 0.00044)


def test_usage_mismatch_halts_subsequent_requests(funded):
    hook = budget.BudgetHooks()

    async def run():
        await hook.on_before_model_generate(request())
        wrong = usage()
        wrong.model_name = "another/model"
        with pytest.raises(LimitExceededError, match="does not match"):
            await hook.on_model_usage(wrong)
        with pytest.raises(LimitExceededError, match="halted"):
            await hook.on_before_model_generate(request())

    asyncio.run(run())


def test_add_model_prices_preserves_budget_history_and_prior_prices(funded):
    db, policy = funded
    hook = budget.BudgetHooks()
    asyncio.run(hook.on_before_model_generate(request()))
    before = budget.report(db, "fixture")
    budget.register_prices(db, "fixture", {"mockllm/new": {"input": 3, "output": 12}})
    assert budget.report(db, "fixture") == before
    budget.initialize(db, "fixture", policy)

    async def generate():
        await hook.on_before_model_generate(request("mockllm/new"))
        await hook.on_model_usage(SimpleNamespace(model_name="mockllm/new", usage=usage().usage))

    asyncio.run(generate())
    after = budget.report(db, "fixture")
    assert after["usage_estimate_usd"] == pytest.approx(1.1 * (100 * 3 + 20 * 12) / 1_000_000)
    assert after["pending_usd"] == before["pending_usd"]
    for model in ["mockllm/model", "mockllm/new"]:
        with pytest.raises(ValueError, match="immutable"):
            budget.register_prices(db, "fixture", {model: {"input": 0, "output": 0}})


@pytest.mark.parametrize("price", [{"input": -1, "output": 1}, {"input": float("nan"), "output": 1}])
def test_added_prices_reject_invalid_values(funded, price):
    with pytest.raises(ValueError, match="nonnegative"):
        budget.register_prices(funded[0], "fixture", {"mockllm/new": price})
