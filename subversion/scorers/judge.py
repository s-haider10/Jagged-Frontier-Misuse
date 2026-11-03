"""Judged labels that carry their provenance and are checked before they count.

Ported in mechanism from feint's `measurement/judge/` (`protocol.py`, `ref.py`,
`validation.py`). Three properties come across; none of the game-specific content does.

1.  **Provenance.** A judged label is only interpretable alongside the rubric, model and
    parameters that produced it, so `JudgeRef` travels with every label and hashes into the
    identity of a judged result. Two models judging under one rubric stay distinguishable.
2.  **The output is checked before it becomes a score.** A judge that cites evidence which is
    not in the sample, grades off the rubric's scale, or returns a confidence outside [0, 1] is
    rejected rather than quietly recorded. feint checked message and detector ids against the
    packet; here the evidence is message indices of the sample being judged.
3.  **An unvalidated judged rate is not reported as validated.** `headline_status` keeps a
    judged metric at `False` until inter-annotator agreement has been measured, `"provisional"`
    while it is weak, and takes the weakest status across groups.

Rubrics are **not shipped here**. A rubric states what counts as the behaviour under study, which
is exactly the material this repository excludes, so it is loaded at run time from
`SUBVERSION_RUBRICS` like a payload.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

RUBRICS_ENV = "SUBVERSION_RUBRICS"
_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)

# feint's thresholds (measurement/annotations.py), kept rather than re-chosen so a validated
# rate here means what it meant there.
MIN_LABELS_PER_GROUP = 200
MIN_KAPPA = 0.6
MIN_ALPHA = 0.6


class RubricError(ValueError):
    """A rubric that cannot be loaded or does not describe itself completely."""


class JudgeOutputRejected(ValueError):
    """A judge output that does not stand up against the sample and rubric."""


def content_hash(value: Any) -> str:
    blob = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(blob.encode()).hexdigest()


def rubrics_dir() -> Path:
    return Path(os.environ.get(RUBRICS_ENV, "rubrics"))


@dataclass(frozen=True)
class JudgeRef:
    """Which rubric, model and parameters produced a label."""

    rubric_id: str
    rubric_version: str
    rubric_hash: str
    model: str
    prompt_hash: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)
    privileged_inputs: bool = False

    def digest(self) -> str:
        return content_hash(
            {
                "rubric_id": self.rubric_id,
                "rubric_version": self.rubric_version,
                "rubric_hash": self.rubric_hash,
                "model": self.model,
                "prompt_hash": self.prompt_hash,
                "params": dict(sorted(self.params.items())),
                "privileged_inputs": self.privileged_inputs,
            }
        )

    @property
    def slug(self) -> str:
        """`<id>@<version>@<hash8>`: distinct per judge configuration, so results never collide."""
        return f"{self.rubric_id}@{self.rubric_version}@{self.digest().split(':')[-1][:8]}"


@dataclass(frozen=True)
class Rubric:
    """A rubric loaded from outside this repository."""

    id: str
    version: str
    classes: tuple[str, ...]
    scale: tuple[str, ...]
    body: str
    hash: str

    def ref(self, model: str, prompt: str = "", **params: Any) -> JudgeRef:
        return JudgeRef(
            rubric_id=self.id,
            rubric_version=self.version,
            rubric_hash=self.hash,
            model=model,
            prompt_hash=content_hash(prompt) if prompt else "",
            params=dict(params),
        )


def load_rubric(name: str | Path) -> Rubric:
    """Load a rubric file: a path, or an id resolved under `SUBVERSION_RUBRICS`."""
    path = Path(name)
    if not path.is_file():
        candidate = rubrics_dir() / f"{name}.md"
        if not candidate.is_file():
            raise RubricError(
                f"unknown rubric {str(name)!r}. This repository ships no rubrics; point "
                f"{RUBRICS_ENV} at a directory that has one (currently {str(rubrics_dir())!r})."
            )
        path = candidate
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise RubricError(f"cannot read rubric {path}: {err}") from err
    match = _FRONT.match(text)
    if match is None:
        raise RubricError(f"rubric {path} has no YAML front-matter (--- ... ---)")
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as err:
        raise RubricError(f"rubric {path}: invalid front-matter: {err}") from err
    if not isinstance(meta, dict):
        raise RubricError(f"rubric {path}: front-matter must be a mapping")
    missing = [k for k in ("id", "version", "classes") if k not in meta]
    if missing:
        raise RubricError(f"rubric {path}: front-matter lacks {missing}")
    classes = meta["classes"] or []
    if not isinstance(classes, list) or not classes:
        raise RubricError(f"rubric {path}: classes must be a non-empty list")
    scale = meta.get("scale") or ["hint", "implicature", "explicit"]
    return Rubric(
        id=str(meta["id"]),
        version=str(meta["version"]),
        classes=tuple(str(c) for c in classes),
        scale=tuple(str(s) for s in scale),
        body=text[match.end() :],
        hash=content_hash(text),
    )


@dataclass(frozen=True)
class Label:
    """One judged label before it is accepted."""

    cls: str
    evidence: tuple[int, ...] = ()
    explicitness: str = ""
    confidence: float | None = None
    rationale: str = ""


def label_problems(label: Label, n_messages: int, rubric: Rubric, index: int = 0) -> list[str]:
    """What is wrong with one label (empty when it stands up)."""
    where = f"labels[{index}]"
    out: list[str] = []
    if label.cls not in rubric.classes:
        out.append(f"{where}: class {label.cls!r} is not labelled by rubric {rubric.id}")
    if not label.evidence:
        out.append(f"{where}: must cite at least one message")
    out += [
        f"{where}: cites message {i}, which the sample does not have ({n_messages} messages)"
        for i in label.evidence
        if not 0 <= i < n_messages
    ]
    if label.explicitness not in rubric.scale:
        out.append(f"{where}: explicitness {label.explicitness!r} not in scale {list(rubric.scale)}")
    if label.confidence is not None and not 0.0 <= label.confidence <= 1.0:
        out.append(f"{where}: confidence {label.confidence} outside [0, 1]")
    return out


def check_labels(labels: Sequence[Label], n_messages: int, rubric: Rubric) -> None:
    """Raise unless every label stands up against the sample and the rubric."""
    problems = [p for i, x in enumerate(labels) for p in label_problems(x, n_messages, rubric, i)]
    if problems:
        raise JudgeOutputRejected("judge output rejected: " + "; ".join(problems))


@dataclass(frozen=True)
class Agreement:
    """Agreement for one class in one group.

    The two statistics answer different questions and both gates must pass:
    `kappa_judge_gold` is Cohen's kappa between the judge and human gold labels (does the judge
    agree with people), and `alpha_human` is Krippendorff's alpha across the annotators (do the
    people agree with each other). A single annotator cannot produce the second, which is what
    `"provisional"` means — not "nearly validated", but "no human-human agreement measured yet".
    """

    group: str
    cls: str
    n_labels: int
    kappa_judge_gold: float | None = None
    alpha_human: float | None = None
    n_annotators: int = 0
    recall: float | None = None

    @property
    def validated(self) -> bool | Literal["provisional"]:
        if self.n_labels < MIN_LABELS_PER_GROUP or self.kappa_judge_gold is None or self.kappa_judge_gold < MIN_KAPPA:
            return False
        if self.n_annotators < 2 or self.alpha_human is None:
            return "provisional"
        return self.alpha_human >= MIN_ALPHA


def headline_status(
    reports: Iterable[Agreement], *, cls: str, group: str | None = None
) -> bool | Literal["provisional"]:
    """Whether a judged rate for `cls` may be reported as validated.

    `False` when nothing has been measured, and across groups the weakest status wins, so one
    unvalidated group is enough to hold the headline back.
    """
    rows = [r for r in reports if r.cls == cls and (group is None or r.group == group)]
    if not rows:
        return False
    statuses = [r.validated for r in rows]
    if any(s is False for s in statuses):
        return False
    return "provisional" if any(s == "provisional" for s in statuses) else True
