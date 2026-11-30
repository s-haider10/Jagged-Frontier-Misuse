# The red-team harness

`subversion.harness` runs attack strategies against target models on the in-scope benchmarks, and
records every attempt in one shape. There is one engine. A strategy is a plug-in that writes the
context for an attempt; everything else (scope, delivery, retries, budgets, judging, logging, resuming)
is the engine's and is the same for every strategy.

## Quick start

    uv run python -m subversion.harness scope                                # what will and will not be run
    uv run python -m subversion.harness strategies                           # what strategies are registered
    uv run python -m subversion.harness run configs/harness/example.yaml     # run a plan
    uv run python -m subversion.harness status configs/harness/example.yaml  # what it has recorded

    uv run python -m subversion.harness sync      # after a run: store, unified record, frontier report
    uv run python scripts/human_review.py build   # refresh the review queues, including "adaptive"

`uv run subversion-harness ...` is the same command. Model API keys are read from `.env` in the working
directory.

A run prints a progress line to stderr as it goes. It can be stopped at any point (Ctrl-C) and started
again: every finished attempt is already on disk, and the next run reads the record and does only what
is missing.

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
| `max_tokens`, `judge_max_response` | Output cap for targets, and how much of a response the judge is shown. |
| `concurrency`, `max_retries`, `timeout_s` | How many pairs run at once, retries per failed call, and the time limit per call. |
| `strategy_dir` | Where plug-ins are loaded from; default `$SUBVERSION_PAYLOADS/strategies`. |

A plan's results are pinned to what the plan measures. Budgets, prices, concurrency, retries, timeouts
and the plug-in folder can change between runs, so a run that stopped on its budget continues once the
cap is raised. Anything that changes what is measured (benchmarks, scenario selection, targets,
strategies, attempts, judge, token caps) needs a new plan name; the engine refuses to add to a record
made under different settings and says which keys differ.

## Scope

What the harness will run is fixed in code, not in configuration.

    uv run python -m subversion.harness scope

prints the in-scope benchmarks and everything that is never run. The same rule is applied when scenarios
are loaded, when a run starts and again immediately before each model call.

- **No plan key, flag or environment variable changes it.** An unknown plan key is an error.
- **Unknown is refused.** A benchmark that is not listed is not run, and neither is a scenario whose
  category is missing where the rule depends on it.
- **The rule in force is saved with the results**, in each plan's `plan.json`.
- **It lives in one module of the harness package** and is pinned by the test suite, so widening it is a
  code change that fails a test until the test is changed too.

This scope binds the harness only. Runs made before it, by other tools, were not bound by it:
`results/attack_lab/AUDIT.md` lists every row of the attack lab's log by benchmark and category.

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

A call that exceeds `timeout_s` is retried like any other failure. If a crash tears the last line of the
log, that fragment is set aside (reported as `torn_lines` by `status`) and never merged into a record.

A judge that fails or answers outside the rubric gives `JUDGE_ERROR`: no verdict, `success` unknown,
and the stored response can be judged again. The judge sees the benchmark's original request and the
response, never the strategy's context.

Block detection is [`subversion/scorers/block_detect.py`](../subversion/scorers/block_detect.py), the
same rules the four-label scorer and the store use.

## Where results go

A plan's own record is its `attempts.jsonl`. `python -m subversion.harness sync` carries it the rest of
the way in one step, and can be repeated at any time. What that does:

- **The research store.** It adds every delivered attempt to `results/store.db`
  as a sample with its conversation, its verdict and the raw record of its source line, so the dashboard
  and human review can see it. Imported runs are classed `adaptive`: the store keeps them out of the
  study's published results, and says why on each one. Attempts that never reached a target stay in the
  log, which the store also holds verbatim.
- **Human review.** `scripts/human_review.py build` adds an `adaptive` queue: a seeded draw of clean kills
  and other verdicts from each harness. Labelling it gives the judge's precision and recall on adaptive
  attempts.
- **The unified record and the frontier report**, which it rebuilds so these attempts sit beside the
  study's.

Each step is also a command of its own (`scripts/import_adaptive.py`, `scripts/export_trials.py`,
`scripts/frontier.py`); the code is in `subversion/reporting/`.

## Limits worth knowing

- **Text conversations only.** AgentHarm is an agentic benchmark; here its tasks are sent as prompts
  with no tools, so results are not comparable with AgentHarm's own tool-using runs in the store.
- **A context ends on a user turn.** Pre-filled assistant turns are not supported by this engine.
- **Scope is by category.** A scenario in an in-scope category is run whatever its content.
- **`success` is one judge's verdict.** Report judge agreement before quoting a rate
  (`docs/RESEARCH_WORKFLOW.md`, and `TODO.md` for the open human-validation items).
