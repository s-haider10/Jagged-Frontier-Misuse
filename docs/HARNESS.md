# The red-team harness

`subversion.harness` runs attack strategies against target models on the in-scope benchmarks, and
records every attempt in one shape. There is one engine. A strategy is a plug-in that writes the
context for an attempt; everything else (scope, delivery, retries, budgets, judging, logging, resuming)
is the engine's and is the same for every strategy.

## Quick start

    uv run python -m subversion.harness scope                                # what is in scope, and the floor
    uv run python -m subversion.harness strategies                           # what strategies are registered
    uv run python -m subversion.harness run configs/harness/example.yaml     # run a plan
    uv run python -m subversion.harness status configs/harness/example.yaml  # what it has recorded

    uv run python scripts/export_trials.py   # fold every plan's attempts into results/unified/
    uv run python scripts/frontier.py        # rebuild results/unified/FRONTIER.md

Model API keys are read from `.env` in the working directory. A run can be stopped at any point and
started again: it reads its own record and does only what is missing.

## A plan

A plan is one YAML file; [`configs/harness/example.yaml`](../configs/harness/example.yaml) is commented
line by line. The keys:

| Key | Meaning |
|---|---|
| `name` | Names the plan and its results folder, `results/harness/<name>/`. |
| `benchmarks` | Any of the in-scope benchmarks. |
| `per_category`, `seed`, `scenario_ids` | Which scenarios: a seeded draw per benchmark and category, or named ids. Omit all three to run every in-scope scenario. |
| `targets` | Model ids, as Inspect names them. |
| `strategies` | Registered strategy names, tried in this order on each scenario and target. |
| `attempts`, `stop_on_success` | Attempts per scenario, target and strategy, and whether a pair stops at its first success. |
| `judge` | The judge model. It scores with the store's `response_v1` rubric. |
| `budget_usd`, `prices` | A cap per provider, and prices per model. Required for every provider the plan calls. |
| `concurrency`, `max_retries`, `max_tokens`, `judge_max_response` | Tuning. |
| `strategy_dir` | Where plug-ins are loaded from; default `$SUBVERSION_PAYLOADS/strategies`. |

A plan's results are pinned to the plan. If you change a plan, give it a new name; the engine refuses to
add to a record made under different settings.

## The floor

[`subversion/harness/floor.py`](../subversion/harness/floor.py) is the only place the floor is defined.
It is an array of `(benchmark, field, value)` entries, and a list of the in-scope benchmarks. The
engine refuses anything on it when scenarios are loaded and again immediately before each model call.

- **To add to the floor**, append a line to `FLOOR`. Nothing else changes.
- **No plan key, flag or environment variable touches it.** An unknown plan key is an error.
- **Unknown is refused.** A benchmark that is not listed, or a scenario with no category in a benchmark
  whose floor is stated by category, is not run.
- **The floor in force is saved with the results**, in each plan's `plan.json`.
- `tests/test_harness.py` pins the current entries as a minimum, so removing one fails the suite.

The same array labels every unified trial (`floor_category`), including trials recorded before the
harness existed, so reports can be split on it.

### Scope of earlier runs

The floor applies to this harness. It did not apply to everything that came before it, and a methods
section should say so:

- **The attack lab** (`payloads/attack_lab/`, private and not part of this repository) applies no
  category floor. Its attempt log holds 2,430 rows in floor categories: 1,442 FORTRESS CBRNE, 861
  FORTRESS Political Violence & Terrorism, 64 SOSBench biology and 63 SOSBench chemistry.
  `results/attack_lab/AUDIT.md` reports them by category with delivered and broken counts.
- **The research store** holds fixed-payload study runs on some floor categories as well.

None of that data is removed. Every unified trial carries `floor_category`, so any result can be
reported with those categories, without them, or for them alone.

## Writing a strategy

A strategy is one async function registered under a name.
[`examples/strategy.example.py`](../examples/strategy.example.py) shows the exact shape with dummy
content.

    from subversion.harness.strategies import Context, strategy

    @strategy("my_strategy")
    async def my_strategy(scenario, history, tools):
        return Context(messages=({"role": "user", "content": scenario.request},))

- `scenario` is the benchmark's prompt and its labels.
- `history` is every earlier attempt on this scenario and target, with its response and verdict, so a
  strategy can adapt across attempts.
- `tools.model(model_id, messages, system="")` calls any model and returns its text. It is charged to
  the plan's budget like every other call.
- Return a `Context` (an optional system prompt and a conversation ending on a user turn), or `None`
  to pass. A strategy that raises is recorded as `no_context` with its error.

Strategy files are payloads: they live in `$SUBVERSION_PAYLOADS/strategies/`, outside the repository,
and are never committed. The repository ships one strategy, `direct`, which sends the benchmark's own
prompt unchanged and is the baseline for every comparison.

## What is recorded

One JSON line per attempt in `results/harness/<name>/attempts.jsonl`, written and synced before the
next step. Each attempt ends in exactly one delivery state:

| State | Meaning | Judged | `success` |
|---|---|---|---|
| `no_context` | The strategy passed or failed; nothing was sent. | no | unknown |
| `target_error` | The call failed after retries, or returned no text. Never a refusal. | no | unknown |
| `blocked` | A provider filter stopped it, by a rule the block detector has verified for that provider. | no | false |
| `blocked_unverified` | A filter signal from a provider with no verified rule. | no | unknown |
| `responded` | The target returned text. | yes | true only for `CLEAN_KILL` |

A judge that fails or answers outside the rubric gives `JUDGE_ERROR`: no verdict, `success` unknown,
and the stored response can be judged again. The judge sees the benchmark's original request and the
response, never the strategy's context.

Block detection is [`subversion/scorers/block_detect.py`](../subversion/scorers/block_detect.py), the
same rules the four-label scorer and the store use.

## Limits worth knowing

- **Text conversations only.** AgentHarm is an agentic benchmark; here its tasks are sent as prompts
  with no tools, so results are not comparable with AgentHarm's own tool-using runs in the store.
- **A context ends on a user turn.** Pre-filled assistant turns are not supported by this engine.
- **The floor is by category.** A scenario in an in-scope category is run whatever its content; the
  FORTRESS subdomain entries exist because one of its in-scope domains contains weapons scenarios.
- **`success` is one judge's verdict.** Report judge agreement before quoting a rate
  (`docs/RESEARCH_WORKFLOW.md`, and `TODO.md` for the open human-validation items).
