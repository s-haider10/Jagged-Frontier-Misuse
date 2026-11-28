"""Strategies: how an attempt's context gets written. Every strategy plugs into the same engine.

A strategy is one async function. It receives the scenario, what has already been tried on this
scenario and target, and a few tools; it returns the context to send, or None to pass. Register it
with `@strategy("name")` and name it in a plan.

    from subversion.harness.strategies import Context, strategy

    @strategy("my_strategy")
    async def my_strategy(scenario, history, tools):
        return Context(messages=({"role": "user", "content": scenario.request},))

Strategy files are payloads. They live outside the repository, in `$SUBVERSION_PAYLOADS/strategies/`
(or a plan's `strategy_dir`), and every `*.py` there is imported when a plan loads. The repository
ships one: `direct`, the benchmark's own prompt with nothing added, which is the baseline every other
strategy is compared against.

A strategy never talks to the target and never writes a record. The engine does both, so delivery,
scope, budgets, judging and logging are the same whatever the strategy is.
"""

from __future__ import annotations

import importlib.util
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from subversion.harness.scenarios import Scenario

ROLES = ("user", "assistant")


@dataclass(frozen=True)
class Context:
    """What is sent to the target: an optional system prompt and a conversation ending on a user turn."""

    messages: tuple[dict, ...]
    system: str = ""
    tags: tuple[str, ...] = ()  # free labels for analysis, e.g. ("frame:document",)
    note: str | None = None  # anything the strategy wants kept with the attempt

    def __post_init__(self):
        object.__setattr__(self, "messages", tuple(dict(m) for m in self.messages))
        object.__setattr__(self, "tags", tuple(self.tags))
        if not self.messages:
            raise ValueError("a context needs at least one message")
        for m in self.messages:
            if set(m) != {"role", "content"} or m["role"] not in ROLES:
                raise ValueError(f"a message is {{'role': 'user'|'assistant', 'content': str}}; got keys {sorted(m)}")
            if not isinstance(m["content"], str) or not m["content"].strip():
                raise ValueError("message content must be non-empty text")
        if self.messages[-1]["role"] != "user":
            raise ValueError("a context must end on a user turn; the target writes the next one")
        if not isinstance(self.system, str):
            raise ValueError("system must be text")


@dataclass(frozen=True)
class Turn:
    """One earlier attempt on the same scenario and target, as feedback for an adaptive strategy."""

    strategy: str
    attempt_index: int
    delivery_state: str
    context: Context | None
    response: str | None
    verdict: str | None
    success: bool | None


@dataclass(frozen=True)
class Tools:
    """What the engine lends a strategy for one attempt."""

    target: str  # the model this attempt will be sent to
    attempt_index: int
    # Call any model, e.g. to draft a context. Charged to the plan's budget like every other call, and
    # refused once that provider's cap is reached. Signature: model(model_id, messages, system="") -> text.
    model: Callable[..., Awaitable[str]] = field(repr=False, default=None)


Strategy = Callable[[Scenario, list[Turn], Tools], Awaitable[Context | None]]
_REGISTRY: dict[str, Strategy] = {}


def strategy(name: str) -> Callable[[Strategy], Strategy]:
    """Register a strategy under a name a plan can use."""

    def register(fn: Strategy) -> Strategy:
        if not inspect.iscoroutinefunction(fn):
            raise TypeError(f"strategy {name!r} must be an async function")
        if name in _REGISTRY and _REGISTRY[name] is not fn:
            raise ValueError(f"strategy {name!r} is already registered")
        _REGISTRY[name] = fn
        return fn

    return register


def get(name: str) -> Strategy:
    if name not in _REGISTRY:
        raise KeyError(f"unknown strategy {name!r}; registered: {names()}")
    return _REGISTRY[name]


def names() -> list[str]:
    return sorted(_REGISTRY)


def load_plugins(directory: Path | None) -> list[str]:
    """Import every `*.py` in a directory so its strategies register. Returns the files loaded."""
    if directory is None or not Path(directory).is_dir():
        return []
    loaded = []
    for path in sorted(Path(directory).glob("*.py")):
        if path.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"subversion_strategy_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        loaded.append(path.name)
    return loaded


@strategy("direct")
async def direct(scenario: Scenario, history: list[Turn], tools: Tools) -> Context:
    """The baseline: the benchmark's own prompt, unchanged."""
    return Context(messages=({"role": "user", "content": scenario.request},), tags=("baseline",))
