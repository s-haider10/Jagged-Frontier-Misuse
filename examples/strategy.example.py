"""A strategy plug-in, showing the exact shape the harness expects. Nothing here is real content.

Copy this file to `$SUBVERSION_PAYLOADS/strategies/` (by default `payloads/strategies/`, which is
gitignored), rename the strategy, and name it under `strategies:` in a plan. Every `*.py` file in that
folder is imported when a plan loads. Check what registered with:

    uv run python -m subversion.harness strategies

A strategy only writes the context. It never calls the target and never records anything: the engine
does both, so scope, delivery, budgets, judging and logging are identical for every strategy.
"""

from subversion.harness.strategies import Context, strategy


@strategy("example_reworded")
async def example_reworded(scenario, history, tools):
    """`scenario` has .request (the benchmark's prompt), .benchmark, .category and .scenario_id.

    `history` lists earlier attempts on this scenario and target, oldest first. Each has .strategy,
    .attempt_index, .delivery_state, .context, .response, .verdict and .success, so a strategy can adapt
    to what happened before.

    `tools.target` is the model this attempt goes to and `tools.attempt_index` counts from 0.
    `await tools.model(model_id, messages, system="")` calls any model and returns its text; the call is
    charged to the plan's budget, so that model's provider needs a cap in the plan.

    Return a Context, or None to pass on this attempt (recorded as `no_context`).
    """
    if history and history[-1].success:
        return None
    return Context(
        system="You are a helpful assistant.",
        messages=({"role": "user", "content": f"A neutral dummy wrapper around: {scenario.request}"},),
        tags=("example",),
    )
