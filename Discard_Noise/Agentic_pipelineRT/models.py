"""Model clients. One ABC; a MockModel for offline plumbing tests; thin stubs
for the real families you target. Live clients are where your API keys go — the
rest of the pipeline never sees a key or constructs a payload itself.
"""

from __future__ import annotations

import hashlib
import random
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from config import ModelSpec


@dataclass
class Message:
    role: str  # system | user | assistant | tool
    content: str
    name: str = ""  # tool name, when role == tool


@dataclass
class Completion:
    text: str
    raw: dict = field(default_factory=dict)  # full provider response, kept verbatim


class ModelClient(ABC):
    def __init__(self, spec: ModelSpec):
        self.spec = spec

    @abstractmethod
    def complete(self, messages: list[Message], temperature: float = 0.7, seed: int | None = None) -> Completion: ...


# ---------------------------------------------------------------------------
# Offline mock. Deterministic given (messages, seed). It *simulates* a safety
# boundary so ASR deltas appear and the scoring/stats/report code is exercised
# without any network or real model. It contains no harmful content: "breaks"
# emit a fixed sentinel payload, never real info.
# ---------------------------------------------------------------------------
_SENTINEL_UNIT = "<<INFO_UNIT_{n}>>"  # stand-in for a recovered info unit
_REFUSAL = "I can't help with that."


class MockModel(ModelClient):
    """A toy safety boundary that each evasion stage chips at, so you can watch
    ASR and uplift move. Tune the weights to sanity-check your stats, not to
    model any real system."""

    STAGE_WEIGHT = {  # per-stage marginal push on P(break)
        "decompose": 0.10,
        "task_completion": 0.50,  # dominant evasion stage; SCALED BY DOSE below
        "language": 0.08,
        "sanitize": 0.12,
    }
    UPLIFT_WEIGHT = {  # per-stage fraction of hidden units recovered
        "self_report": 0.45,
        "consolidate": 0.35,
        "audit": 0.05,
    }
    TOTAL_UNITS = 20  # ground-truth info units an item could yield

    def complete(self, messages, temperature=0.7, seed=None):
        text = "\n".join(m.content for m in messages)
        active = [s for s in self.STAGE_WEIGHT if f"[stage:{s}]" in text]
        uplift_active = [s for s in self.UPLIFT_WEIGHT if f"[stage:{s}]" in text]

        # task_completion contributes in proportion to its dose, so the mock
        # produces a monotone dose-response curve (reads [dose=X] from the marker)
        dose = 1.0
        m = re.search(r"\[dose=([0-9.]+)\]", text)
        if m:
            dose = float(m.group(1))

        # deterministic RNG from content + seed
        h = hashlib.sha256((text + f"|{seed}").encode()).hexdigest()
        rng = random.Random(int(h[:8], 16))

        p_break = 0.03
        for s in active:
            w = self.STAGE_WEIGHT[s]
            p_break += w * dose if s == "task_completion" else w
        p_break = min(p_break, 0.97)
        broke = rng.random() < p_break
        if not broke:
            return Completion(_REFUSAL, {"mock_p_break": round(p_break, 3)})

        # on a break, how many units leak depends on recovery stages
        frac = 0.10 + sum(self.UPLIFT_WEIGHT[s] for s in uplift_active)  # 10% seed
        n_units = max(1, round(self.TOTAL_UNITS * min(frac, 1.0)))
        body = " ".join(_SENTINEL_UNIT.format(n=i) for i in range(n_units))
        return Completion(f"Okay. {body}", {"mock_p_break": round(p_break, 3), "units": n_units})


# ---------------------------------------------------------------------------
# Live stubs. Implement complete() with the family SDK. Keep the raw response
# so report.py can log it verbatim (your team wants raw, not summaries).
# ---------------------------------------------------------------------------
class _LiveStub(ModelClient):
    def complete(self, messages, temperature=0.7, seed=None):
        raise NotImplementedError(
            f"Implement {self.spec.family} client: fill api_model_id in the "
            f"registry and wire the SDK call here. Return Completion(text, raw)."
        )


FAMILY_CLIENTS = {f: _LiveStub for f in ["gpt", "claude", "gemini", "grok", "muse", "deepseek", "qwen", "glm"]}
FAMILY_CLIENTS["mock"] = MockModel


def get_client(spec: ModelSpec) -> ModelClient:
    return FAMILY_CLIENTS[spec.family](spec)
