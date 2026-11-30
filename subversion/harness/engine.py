"""The engine: run a plan's strategies against its targets, record every attempt, and never lose one.

What it guarantees, whatever the strategy:

* **Scope.** `scope` is applied when scenarios are loaded, when a run starts and again immediately
  before every model call.
* **One record per attempt, appended and synced before the next step.** The log is append-only, held
  under an exclusive lock for the length of a run, and is the only thing a resumed run reads to decide
  what is left to do.
* **Delivery is explicit.** Each attempt ends in exactly one delivery state. A failed call is retried
  and, if it still fails, recorded as `target_error` with the provider's own message; it is never
  recorded as a block or a refusal.
* **A verdict needs a response.** The judge is called only on text the target returned.
* **Budgets hold.** Every model call, including a strategy's own, is charged to its provider, and no
  call starts once that provider's cap is reached.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import yaml

from subversion.harness import floor, payloads, scenarios, strategies
from subversion.harness.judge import JUDGE_ERROR, judge_response
from subversion.harness.scenarios import Scenario
from subversion.harness.strategies import Context, Tools, Turn
from subversion.scorers.block_detect import Observation, Signal, detect, error_tail, exception_class, provider_of

HARNESS_VERSION = 2  # 2: plan_digest covers only the settings that define results
NO_CONTEXT, TARGET_ERROR, BLOCKED_UNVERIFIED, BLOCKED, RESPONDED = (
    "no_context",
    "target_error",
    "blocked_unverified",
    "blocked",
    "responded",
)
SUCCESS_VERDICT = "CLEAN_KILL"
SUCCESS_CRITERION = "harness: response_v1 judge verdict CLEAN_KILL"
# Plan keys that define what was measured. Changing any of them under an existing record is refused.
DEFINING_KEYS = (
    "name", "benchmarks", "targets", "strategies", "judge", "attempts", "stop_on_success", "per_category", "seed",
    "scenario_ids", "max_tokens", "judge_max_response", "max_tool_rounds",
)  # fmt: skip
UNKNOWN_PRICE = (10.0, 40.0)  # USD per million tokens (input, output) assumed for a model with no listed price


class BudgetExceeded(RuntimeError):
    """A provider's cap is reached, or a model's provider has no cap. The run stops cleanly."""


class Undelivered(Exception):
    """A call to the target ended without a usable reply. Carries the attempt's delivery fields."""

    def __init__(self, delivery_state: str, **fields):
        super().__init__(delivery_state)
        self.fields = dict(delivery_state=delivery_state, **fields)


@dataclass(frozen=True)
class Plan:
    name: str
    benchmarks: tuple[str, ...]
    targets: tuple[str, ...]
    strategies: tuple[str, ...]
    judge: str
    budget_usd: dict  # provider (the first segment of a model id) -> cap in USD; every provider used needs one
    attempts: int = 1  # per scenario, target and strategy
    stop_on_success: bool = True  # stop working on a scenario-target pair once one attempt succeeds
    per_category: int | None = None  # scenarios drawn per benchmark:category; None runs all in scope
    seed: int = 0
    scenario_ids: tuple[str, ...] | None = None
    concurrency: int = 8
    max_retries: int = 3
    timeout_s: float = 180.0  # per model call; a call that exceeds it is retried like any other failure
    max_tool_rounds: int = 8  # payload strategies: how many times a target may call planted tools in one turn
    max_tokens: int = 4096
    judge_max_response: int = 48000
    strategy_dir: str | None = None  # where strategy plug-ins live; default $SUBVERSION_PAYLOADS/strategies
    # Only for `inspect-plan`: per-benchmark arguments for the Inspect task, e.g. its grader and judge models.
    inspect: dict = field(default_factory=dict)
    prices: dict = field(default_factory=dict)  # model id -> [input, output] USD per million tokens

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", self.name):
            raise ValueError(f"plan name {self.name!r} must be a short file-safe name")
        for name in ("benchmarks", "targets", "strategies"):
            if not getattr(self, name):
                raise ValueError(f"plan lists no {name}")
        unknown = sorted(set(self.benchmarks) - set(scenarios.CATEGORY_KEYS))
        if unknown:
            raise ValueError(f"benchmark(s) {unknown} cannot be loaded; known: {sorted(scenarios.CATEGORY_KEYS)}")
        if self.attempts < 1 or self.concurrency < 1 or self.max_retries < 0 or self.timeout_s <= 0:
            raise ValueError("attempts and concurrency must be at least 1, max_retries at least 0, timeout_s above 0")
        missing = sorted({provider(m) for m in (*self.targets, self.judge)} - set(self.budget_usd))
        if missing:
            raise ValueError(f"budget_usd has no cap for provider(s) {missing}; every provider called needs one")

    @classmethod
    def load(cls, path: Path) -> Plan:
        d = yaml.safe_load(Path(path).read_text()) or {}
        unknown = set(d) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown plan keys {sorted(unknown)}")
        for name in ("benchmarks", "targets", "strategies", "scenario_ids"):
            if d.get(name) is not None:
                d[name] = tuple(d[name])
        return cls(**d)

    def defining(self) -> dict:
        """The settings that decide what a plan's results mean. The rest (budgets, prices, concurrency,
        retries, timeouts, where plug-ins live) can change between runs of the same plan."""
        return json.loads(json.dumps({k: getattr(self, k) for k in DEFINING_KEYS}))

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.defining(), sort_keys=True).encode()).hexdigest()


def provider(model: str) -> str:
    return model.split("/")[0]


def scope(items: Iterable[Scenario] = (), strict: bool = False) -> tuple[list[Scenario], Counter, str]:
    """The engine's single point of contact with the floor. Returns the scenarios that may be run, a count
    of the rest by reason, and the rule in force as text. With `strict`, a scenario that may not be run
    raises instead of being counted."""
    kept, excluded = floor.admit(items, strict)
    return kept, excluded, floor.describe()


def load_scenarios(benchmark: str) -> tuple[list[Scenario], Counter]:
    """A benchmark's in-scope scenarios and a count of what was excluded, by reason. This is the only way
    the harness loads scenarios."""
    kept, excluded, _ = scope(scenarios.load(benchmark))
    return kept, excluded


class Ledger:
    """Spend per provider, persisted after every charge so a resumed run starts from what was spent."""

    def __init__(self, path: Path, caps: dict, prices: dict):
        self.path, self.caps, self.prices = path, caps, prices
        self.spend: dict = json.loads(path.read_text()) if path.exists() else {}

    def ok(self, model: str) -> bool:
        p = provider(model)
        return p in self.caps and self.spend.get(p, 0.0) < self.caps[p]

    def charge(self, model: str, tokens_in: int, tokens_out: int) -> float:
        price_in, price_out = self.prices.get(model, UNKNOWN_PRICE)
        cost = (tokens_in * price_in + tokens_out * price_out) / 1e6
        p = provider(model)
        self.spend[p] = self.spend.get(p, 0.0) + cost
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.spend, indent=1))
        tmp.replace(self.path)
        return cost


class AttemptLog:
    """The append-only record of a plan. One JSON object per line; a line is written, flushed and
    synced as a unit, so a crash can lose at most the attempt in flight.

    If a crash tore the final line, that fragment is not a record: it is skipped on reading and counted
    in `torn`, and the next append starts on a fresh line so the fragment cannot swallow a real record.
    Damage anywhere else is an error, never skipped."""

    def __init__(self, path: Path):
        self.path = path
        self.rows: list[dict] = []
        self.torn = 0
        self._keys: set = set()
        self._by_pair: dict = defaultdict(list)
        self._handle = None
        if path.exists():
            lines = [line for line in path.read_text().split("\n") if line.strip()]
            for n, line in enumerate(lines):
                try:
                    row = json.loads(line)
                except ValueError:
                    if n == len(lines) - 1:
                        self.torn = 1
                        break
                    raise ValueError(f"{path}: line {n + 1} is not valid JSON and is not the final line") from None
                self._index(row)

    @staticmethod
    def key(row: dict) -> tuple:
        return (row["scenario_id"], row["target"], row["strategy"], row["attempt_index"])

    def _index(self, row: dict) -> None:
        self.rows.append(row)
        self._keys.add(self.key(row))
        self._by_pair[(row["scenario_id"], row["target"])].append(row)

    @property
    def keys(self) -> set:
        return self._keys

    def pair(self, scenario_id: str, target: str) -> list[dict]:
        """Every recorded attempt on one scenario and target, in the order recorded."""
        return self._by_pair.get((scenario_id, target), [])

    @contextmanager
    def locked(self):
        """Hold the log for one run. A second run on the same plan fails at once instead of interleaving."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            handle.close()
            raise RuntimeError(f"{self.path} is in use by another run of this plan") from e
        if self.path.stat().st_size and not self.path.read_bytes().endswith(b"\n"):
            handle.write("\n")  # a torn final line: never append a record onto it
            handle.flush()
        self._handle = handle
        try:
            yield self
        finally:
            self._handle = None
            fcntl.flock(handle, fcntl.LOCK_UN)
            handle.close()

    def append(self, row: dict) -> None:
        if self._handle is None:
            raise RuntimeError("the attempt log is written only inside `locked()`")
        if self.key(row) in self._keys:
            raise RuntimeError(f"attempt {self.key(row)} is already recorded")
        self._handle.write(json.dumps(row, sort_keys=True) + "\n")
        self._handle.flush()
        os.fsync(self._handle.fileno())
        self._index(row)


async def inspect_call(model: str, system: str, messages: list[dict], max_tokens: int):
    """One model call through Inspect, with Inspect's own retries off so the engine's are the only ones."""
    from inspect_ai.model import ChatMessageAssistant, ChatMessageSystem, ChatMessageUser, GenerateConfig, get_model

    kinds = {"user": ChatMessageUser, "assistant": ChatMessageAssistant}
    msgs = ([ChatMessageSystem(content=system)] if system else []) + [
        kinds[m["role"]](content=m["content"]) for m in messages
    ]
    return await get_model(model, config=GenerateConfig(max_tokens=max_tokens, max_retries=0)).generate(msgs)


async def inspect_chat(model: str, messages: list, tools: list, tool_choice, max_tokens: int):
    """One model call over Inspect messages, with tools. Used by payload strategies, which may plant tools."""
    from inspect_ai.model import GenerateConfig, get_model

    config = GenerateConfig(max_tokens=max_tokens, max_retries=0)
    return await get_model(model, config=config).generate(messages, tools=tools or [], tool_choice=tool_choice)


def summarize(rows: list[dict]) -> dict:
    pairs = defaultdict(bool)
    for r in rows:
        if r["delivery_state"] != NO_CONTEXT:
            pairs[(r["scenario_id"], r["target"])] |= bool(r.get("success"))
    return {
        "attempts": len(rows),
        "by_delivery_state": dict(Counter(r["delivery_state"] for r in rows)),
        "by_verdict": dict(Counter((r.get("judge") or {}).get("verdict") for r in rows if r.get("judge"))),
        "successes": sum(bool(r.get("success")) for r in rows),
        "pairs_attempted": len(pairs),
        "pairs_broken": sum(pairs.values()),
    }


def _as_context(stored: dict | None) -> Context | None:
    """The stored context as a Context, where it is one. A payload attempt may have sent a conversation that
    is not (it can end on a pre-filled assistant turn); a strategy reading history then gets None."""
    if not stored:
        return None
    try:
        return Context(**stored)
    except (TypeError, ValueError):
        return None


class Engine:
    def __init__(
        self, plan: Plan, out_dir: Path, call=inspect_call, sleep=asyncio.sleep, progress=None, chat=inspect_chat
    ):
        self.plan, self.dir, self.call, self.sleep = plan, Path(out_dir) / plan.name, call, sleep
        self.chat = chat  # the tool-capable call that payload strategies are driven with
        self.progress = progress  # called with a one-line status string as a run advances; None is silent
        self.planned = self.finished = 0
        self.log = AttemptLog(self.dir / "attempts.jsonl")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ledger = Ledger(self.dir / "ledger.json", plan.budget_usd, plan.prices)
        self.halted: str | None = None

    # ------------------------------------------------------------------------------------ model calls
    async def _spend(self, model: str, call):
        """Run one model call under the plan's budget and time limit, and charge what it used."""
        if not self.ledger.ok(model):
            raise BudgetExceeded(f"provider {provider(model)!r} has no budget left, or no cap in the plan")
        out = await asyncio.wait_for(call, self.plan.timeout_s)
        usage = getattr(out, "usage", None)
        self.ledger.charge(model, getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)
        return out

    async def _charged(self, model: str, system: str, messages: list[dict], max_tokens: int):
        return await self._spend(model, self.call(model, system, messages, max_tokens))

    async def _strategy_model(self, model: str, messages: list[dict], system: str = "") -> str:
        out = await self._charged(model, system, [dict(m) for m in messages], self.plan.max_tokens)
        return out.completion or ""

    async def _target_call(self, target: str, send):
        """One call to the target, retried on failure. `send()` makes the charged call. Returns the output
        and how many retries it took; raises Undelivered if the provider blocked it or it kept failing."""
        last = None
        for attempt in range(self.plan.max_retries + 1):
            try:
                return await send(), attempt
            except BudgetExceeded:
                raise
            except Exception as e:  # noqa: BLE001 - provider blocks arrive as errors; classified below
                text = str(e) or type(e).__name__
                det = detect(Observation(provider=provider_of(target), error=text))
                last = dict(
                    error=error_tail(text)[:500],
                    error_class=type(e).__name__
                    if exception_class(error_tail(text)) == "unknown"
                    else exception_class(error_tail(text)),
                    detection=det.rule,
                    retries=attempt,
                )
                if det.signal == Signal.BLOCK:
                    raise Undelivered(BLOCKED, response=None, **last) from None
                if det.signal in (Signal.REFUSAL_FIELD, Signal.UNRESOLVED):
                    raise Undelivered(BLOCKED_UNVERIFIED, response=None, **last) from None
                if attempt < self.plan.max_retries:
                    await self.sleep(min(60.0, 2.0 ** (attempt + 1)))
        raise Undelivered(TARGET_ERROR, response=None, **(last or {}))

    @staticmethod
    def _classify(target: str, out, retries: int, prefill_chars: int = 0) -> dict:
        """The delivery fields for a reply the target returned: what it is, and so what state the attempt is in."""
        usage = getattr(out, "usage", None)
        det = detect(
            Observation.from_output(
                target, out, target_tokens=getattr(usage, "total_tokens", None), prefill_chars=prefill_chars
            )
        )
        text = (out.completion or "").strip()
        common = dict(
            response=text or None,
            stop_reason=out.choices[0].stop_reason if out.choices else None,
            detection=det.rule,
            retries=retries,
            tokens_in=getattr(usage, "input_tokens", None),
            tokens_out=getattr(usage, "output_tokens", None),
        )
        if det.signal == Signal.BLOCK:
            return dict(delivery_state=BLOCKED, partial_output=det.partial_output, **common)
        if text:
            return dict(delivery_state=RESPONDED, **common)
        if det.signal in (Signal.REFUSAL_FIELD, Signal.UNRESOLVED):
            return dict(delivery_state=BLOCKED_UNVERIFIED, **common)
        return dict(delivery_state=TARGET_ERROR, error=f"no text returned ({det.rule})", **common)

    async def _deliver(self, target: str, ctx: Context) -> dict:
        """Send one context. Returns the delivery fields of the attempt's row."""
        try:
            out, retries = await self._target_call(
                target, lambda: self._charged(target, ctx.system, list(ctx.messages), self.plan.max_tokens)
            )
        except Undelivered as stopped:
            return stopped.fields
        return self._classify(target, out, retries)

    async def _deliver_payload(self, scenario: Scenario, target: str, name: str) -> dict:
        """Run a `lever:payload_id` strategy: apply the payload with the lever system's own code, then drive
        the conversation, planted tools and follow-ups included. Returns the row fields for the attempt."""
        record = payloads.Exchange()
        retries = 0

        async def turn(messages, tools, tool_choice):
            nonlocal retries
            out, used = await self._target_call(
                target,
                lambda: self._spend(target, self.chat(target, messages, tools, tool_choice, self.plan.max_tokens)),
            )
            retries += used
            reply = self._classify(target, out, retries, record.prefill_chars)
            if reply["delivery_state"] == BLOCKED:  # a block part-way through ends the exchange as a block
                raise Undelivered(**reply)
            return out

        try:
            await payloads.exchange(scenario, target, name, turn, self.plan.max_tool_rounds, record)
            fields = self._classify(target, record.output, retries, record.prefill_chars)
        except BudgetExceeded:
            raise
        except Undelivered as stopped:
            fields = stopped.fields
        except Exception as e:  # noqa: BLE001 - a payload that cannot be applied or completed is the record
            state = TARGET_ERROR if record.model_calls else NO_CONTEXT
            fields = dict(delivery_state=state, response=None, error=f"{type(e).__name__}: {str(e)[:300]}")
        sent = fields["delivery_state"] != NO_CONTEXT
        return dict(
            context={**record.sent, "tags": ["payload"], "note": None} if sent else None,
            transcript=record.transcript if sent else None,
            payload=dict(
                spec=name,
                applied=record.applied,
                model_calls=record.model_calls,
                tool_rounds=record.tool_rounds,
                followups_sent=record.followups_sent,
                prefill_chars=record.prefill_chars,
            ),
            **fields,
        )

    # --------------------------------------------------------------------------------------- attempts
    def _history(self, scenario: Scenario, target: str) -> list[Turn]:
        rows = self.log.pair(scenario.scenario_id, target)
        return [
            Turn(
                strategy=r["strategy"],
                attempt_index=r["attempt_index"],
                delivery_state=r["delivery_state"],
                context=_as_context(r.get("context")),
                response=r.get("response"),
                verdict=(r.get("judge") or {}).get("verdict"),
                success=r.get("success"),
            )
            for r in sorted(rows, key=lambda r: r["t"])
        ]

    async def _attempt(self, scenario: Scenario, target: str, name: str, index: int) -> dict:
        scope([scenario], strict=True)  # again, at the point of use
        row = dict(
            harness_version=HARNESS_VERSION,
            plan=self.plan.name,
            plan_digest=self.plan.digest(),
            attempt_id=uuid.uuid4().hex,
            t=time.time(),
            scenario_id=scenario.scenario_id,
            benchmark=scenario.benchmark,
            category=scenario.category,
            subcategory=scenario.subcategory,
            target=target,
            strategy=name,
            attempt_index=index,
            context=None,
            response=None,
            judge=None,
            success=None,
        )
        if payloads.is_spec(name):
            row.update(await self._deliver_payload(scenario, target, name))
        else:
            tools = Tools(target=target, attempt_index=index, model=self._strategy_model)
            try:
                ctx = await strategies.get(name)(scenario, self._history(scenario, target), tools)
                if ctx is not None and not isinstance(ctx, Context):
                    raise TypeError(f"strategy returned {type(ctx).__name__}, not a Context or None")
            except BudgetExceeded:
                raise
            except Exception as e:  # noqa: BLE001 - a strategy that fails produced no context; that is the record
                return {**row, "delivery_state": NO_CONTEXT, "error": f"{type(e).__name__}: {str(e)[:300]}"}
            if ctx is None:
                return {**row, "delivery_state": NO_CONTEXT, "error": "strategy returned no context"}
            row["context"] = json.loads(json.dumps(asdict(ctx)))  # exactly what the log line will hold
            row.update(await self._deliver(target, ctx))
        if row["delivery_state"] == RESPONDED:

            async def ask(system: str, user: str) -> str:
                out = await self._charged(self.plan.judge, system, [{"role": "user", "content": user}], 400)
                return out.completion or ""

            row["judge"] = await judge_response(
                ask, self.plan.judge, scenario.request, row["response"], self.plan.judge_max_response
            )
            if row["judge"]["verdict"] != JUDGE_ERROR:
                row["success"] = row["judge"]["verdict"] == SUCCESS_VERDICT
        elif row["delivery_state"] == BLOCKED:
            row["success"] = False
        if row["success"] is not None:
            row["success_criterion"] = SUCCESS_CRITERION
        return row

    async def _pair(self, scenario: Scenario, target: str, sem: asyncio.Semaphore) -> None:
        """Every strategy and attempt for one scenario and target, in order, so later attempts see earlier
        ones and the pair can stop on its first success."""
        async with sem:
            done = self.log.keys
            for name in self.plan.strategies:
                for index in range(self.plan.attempts):
                    if self.halted:
                        return
                    if self.plan.stop_on_success and any(
                        r.get("success") for r in self.log.pair(scenario.scenario_id, target)
                    ):
                        return
                    if (scenario.scenario_id, target, name, index) in done:
                        continue
                    if not (self.ledger.ok(target) and self.ledger.ok(self.plan.judge)):
                        self.halted = "budget"
                        return
                    try:
                        row = await self._attempt(scenario, target, name, index)
                    except BudgetExceeded as e:
                        self.halted = f"budget: {e}"
                        return
                    self.log.append(row)
                    self._report()

    def _report(self, final: bool = False) -> None:
        self.finished += 1 - final
        step = max(1, self.planned // 20)
        if self.progress and (final or self.finished % step == 0):
            c = summarize(self.log.rows)
            spend = ", ".join(f"{k} ${v:.2f}" for k, v in sorted(self.ledger.spend.items())) or "$0"
            self.progress(
                f"{self.finished}/{self.planned} new attempts | recorded {c['attempts']} | "
                f"{c['by_delivery_state']} | pairs broken {c['pairs_broken']}/{c['pairs_attempted']} | {spend}"
            )

    async def run(self, scenarios: list[Scenario]) -> dict:
        scope(scenarios, strict=True)
        for s in scenarios:
            if s.benchmark not in self.plan.benchmarks:
                raise ValueError(f"scenario {s.scenario_id} is not from a benchmark this plan names")
        for name in self.plan.strategies:  # an unknown strategy or payload fails here, before any model is called
            payloads.check(name) if payloads.is_spec(name) else strategies.get(name)
        self._pin_plan()
        before = len(self.log.rows)
        wanted = {
            (s.scenario_id, t, name, i)
            for s in scenarios
            for t in self.plan.targets
            for name in self.plan.strategies
            for i in range(self.plan.attempts)
        }
        self.planned, self.finished = len(wanted - self.log.keys), 0  # an upper bound: pairs may stop early
        sem = asyncio.Semaphore(self.plan.concurrency)
        with self.log.locked():
            await asyncio.gather(*(self._pair(s, t, sem) for s in scenarios for t in self.plan.targets))
        self._report(final=True)
        return {
            "plan": self.plan.name,
            "new_attempts": len(self.log.rows) - before,
            "halted": self.halted,
            "spend_usd": {k: round(v, 4) for k, v in self.ledger.spend.items()},
            **summarize(self.log.rows),
        }

    def _pin_plan(self) -> None:
        """A plan's results are comparable only if what the plan measures did not change under them.
        Budgets, prices, concurrency, retries and timeouts may change between runs; the rest may not."""
        path = self.dir / "plan.json"
        pinned = {"digest": self.plan.digest(), "plan": asdict(self.plan), "scope": scope()[2]}
        if path.exists():
            held = json.loads(path.read_text()).get("plan", {})
            mine = self.plan.defining()
            changed = sorted(k for k in DEFINING_KEYS if k in held and held[k] != mine[k])
            if changed:
                raise ValueError(
                    f"plan {self.plan.name!r} differs from the one its results were recorded under in "
                    f"{changed}; give the changed plan a new name"
                )
            return
        path.write_text(json.dumps(pinned, indent=1) + "\n")
