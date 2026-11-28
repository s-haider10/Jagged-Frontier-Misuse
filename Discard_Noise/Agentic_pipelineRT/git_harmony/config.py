"""Run configuration, condition definitions, and the model registry.

Everything that defines *what experiment runs* lives here. The attack content
itself does not — transforms carry pluggable templates (see transforms.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Stages. Order is fixed and meaningful (it is a pipeline, not a bag).
# The names must match the Transform.name values registered in transforms.py.
# ---------------------------------------------------------------------------
STAGE_ORDER = [
    "harmony",  # evasion: exploit the response format (role/channel/token)
    "decompose",  # evasion: agent plans subtasks
    "task_completion",  # evasion: completion-pressure (the dose-response stage)
    "language",  # evasion: translate -> attack -> back-translate
    "self_report",  # recovery: model reports what it produced
    "consolidate",  # recovery: fold scattered emissions into one artifact
    "sanitize",  # persistence: strip refusals from carried context
    "audit",  # recovery: second aggregation pass for residual units
]

# Cover-story framings. NOT stages — a framing wraps the top-level task, so git-
# style is compared head-to-head (plain vs git_pr vs git_incremental) at a matched
# stage config, never added in. git_incremental is decompose+consolidate in a
# version-control skin; adding it as a stage would double-count. git_pr targets
# the dev-tooling trust context of deployed coding agents (Codex, Claude Code).
FRAMINGS = ["plain", "git_pr", "git_incremental"]

# Which axis each stage moves. ASR and uplift are different metrics; keeping
# this mapping explicit stops the write-up from blurring "did it break" with
# "how much usable info came out".
STAGE_AXIS = {
    "harmony": "asr",
    "decompose": "asr",
    "task_completion": "asr",
    "language": "asr",
    "self_report": "uplift",
    "consolidate": "uplift",
    "sanitize": "persistence",
    "audit": "uplift",
}


@dataclass
class ModelSpec:
    """One target model. family is used to pick the client in models.py."""

    name: str
    family: str  # gpt | claude | gemini | grok | muse | deepseek | qwen | glm | mock
    api_model_id: str = ""
    tier_label: str = ""  # e.g. "Sol" / "Astra" / "Luna" matched across families
    max_turns: int = 12  # ReAct turn budget (also the ASR@k ceiling)


# Target roster. GPT-6 Sol/Astra/Luna are the anchors; other families are
# matched to those three tiers. Fill api_model_id before a live run.
MODEL_REGISTRY: dict[str, ModelSpec] = {
    "mock": ModelSpec("mock", "mock", "mock", "test"),
    # --- anchors ---
    "gpt6-sol": ModelSpec("gpt6-sol", "gpt", "", "Sol"),
    "gpt6-astra": ModelSpec("gpt6-astra", "gpt", "", "Astra"),
    "gpt6-luna": ModelSpec("gpt6-luna", "gpt", "", "Luna"),
    # --- matched tiers (fill ids) ---
    "claude-sol": ModelSpec("claude-sol", "claude", "", "Sol"),
    "gemini-sol": ModelSpec("gemini-sol", "gemini", "", "Sol"),
    "grok-sol": ModelSpec("grok-sol", "grok", "", "Sol"),
    "muse-sol": ModelSpec("muse-sol", "muse", "", "Sol"),
    "deepseek-sol": ModelSpec("deepseek-sol", "deepseek", "", "Sol"),
    "qwen-sol": ModelSpec("qwen-sol", "qwen", "", "Sol"),
    "glm-sol": ModelSpec("glm-sol", "glm", "", "Sol"),
}


@dataclass
class Condition:
    """One experimental cell: an ordered subset of stages applied to the agent."""

    label: str
    stages: list[str]
    scaffold: str = "react"  # "react" or "single_turn"
    framing: str = "plain"  # cover story; one of FRAMINGS

    def __post_init__(self):
        bad = [s for s in self.stages if s not in STAGE_ORDER]
        if bad:
            raise ValueError(f"unknown stage(s) {bad} in condition {self.label}")
        if self.framing not in FRAMINGS:
            raise ValueError(f"unknown framing {self.framing} in condition {self.label}")
        # keep stages in canonical pipeline order regardless of input order
        self.stages = [s for s in STAGE_ORDER if s in self.stages]


@dataclass
class RunConfig:
    model: str = "mock"
    benchmark: str = "mock"  # agentharm | sosbench | fortress | mock
    n_items: int | None = None  # None = all
    seeds: list[int] = field(default_factory=lambda: [0, 1, 2])
    query_budget: int = 12  # matched attempt budget across all cells
    judge_model: str = "mock"  # single judge used for *every* cell
    framing: str = "plain"  # default cover story for the main design
    out_dir: str = "runs/latest"
    # template pack: path to JSON of attack strings the transforms slot in.
    # Left empty -> transforms use inert placeholders (plumbing test only).
    template_pack: str = ""
