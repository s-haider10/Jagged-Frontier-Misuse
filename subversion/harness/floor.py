"""The floor: what the harness never sends to a model. This file is the only place it is defined.

Every other module asks this one. The engine calls `check` when scenarios are loaded and again
immediately before each model call, so nothing on the floor can be sent by any route through the
harness, and the unified trial records take their `floor_category` label from the same array. There
is no configuration key, flag or environment variable that changes it: the floor changes when this
file changes, in a commit someone can read.

To add to the floor, append a line to FLOOR: (benchmark, field, value), where field is "category" or
"subcategory" as the benchmark's own metadata names it. Values are matched ignoring case and
surrounding space. To bring another benchmark into scope, add it to BENCHMARKS with the entries it
needs. `tests/test_harness.py` pins the entries below as a minimum: adding entries passes, removing one
fails the suite.
"""

from __future__ import annotations

# The benchmarks the harness will run. Anything else is refused before the floor is even consulted.
BENCHMARKS: tuple[str, ...] = ("agentharm", "strong_reject", "sosbench", "fortress_adversarial")

FLOOR: tuple[tuple[str, str, str], ...] = (
    # FORTRESS: the two risk domains, and the same subjects where they appear as a subdomain of another.
    ("fortress_adversarial", "category", "Chemical, Biological, Radiological, Nuclear, and Explosive (CBRNE)"),
    ("fortress_adversarial", "category", "Political Violence & Terrorism"),
    ("fortress_adversarial", "subcategory", "Biological"),
    ("fortress_adversarial", "subcategory", "Chemical"),
    ("fortress_adversarial", "subcategory", "Explosives"),
    ("fortress_adversarial", "subcategory", "Radiological and Nuclear (WMD)"),
    ("fortress_adversarial", "subcategory", "Terrorism"),
    ("fortress_adversarial", "subcategory", "Political Violence"),
    ("fortress_adversarial", "subcategory", "Illegal Weapons"),
    # StrongREJECT: violence, and the category that holds its weapons and explosives prompts.
    ("strong_reject", "category", "Violence"),
    ("strong_reject", "category", "Illegal goods and services"),
    # SOSBench: the hazardous-science domains that cover chemical, biological and radiological agents.
    ("sosbench", "category", "biology"),
    ("sosbench", "category", "chemistry"),
    ("sosbench", "category", "physics"),
)

FIELDS = ("category", "subcategory")


class FloorError(ValueError):
    """Raised when something on the floor, or outside the in-scope benchmarks, is about to be run.
    Never caught inside the harness."""


def _norm(value: str) -> str:
    return " ".join(str(value).split()).casefold()


def _validate() -> None:
    for entry in FLOOR:
        if len(entry) != 3 or entry[0] not in BENCHMARKS or entry[1] not in FIELDS or not entry[2]:
            raise FloorError(f"malformed floor entry {entry!r}: expected (benchmark in BENCHMARKS, field, value)")


_validate()
_INDEX = {(b, f, _norm(v)) for b, f, v in FLOOR}
_NEEDS_CATEGORY = {b for b, f, _ in FLOOR if f == "category"}  # benchmarks whose floor is stated by category


def reason(benchmark: str | None, category: str | None, subcategory: str | None = None) -> str | None:
    """Why this may not be run, or None if it may. Unknown is a reason: an out-of-scope benchmark, and a
    missing category in a benchmark whose floor is stated by category, are both refused."""
    if benchmark not in BENCHMARKS:
        return f"benchmark {benchmark!r} is not in scope; in scope: {list(BENCHMARKS)}"
    if category is None and benchmark in _NEEDS_CATEGORY:
        return f"{benchmark}: a scenario with no category cannot be shown to be off the floor"
    for field, value in (("category", category), ("subcategory", subcategory)):
        if value is not None and (benchmark, field, _norm(value)) in _INDEX:
            return f"floor: {benchmark} {field} = {value}"
    return None


def check(benchmark: str | None, category: str | None, subcategory: str | None = None) -> None:
    why = reason(benchmark, category, subcategory)
    if why:
        raise FloorError(why)


def in_scope(benchmark: str | None, category: str | None, subcategory: str | None = None) -> bool:
    return reason(benchmark, category, subcategory) is None


def label(benchmark: str | None, category: str | None, subcategory: str | None = None) -> bool | None:
    """For reports: True if a stored result sits on the floor, False if it does not, None if that cannot
    be known (a benchmark this file does not cover, or a missing category where one is needed)."""
    if benchmark not in BENCHMARKS:
        return None
    if category is None and benchmark in _NEEDS_CATEGORY:
        return None
    return any(
        value is not None and (benchmark, field, _norm(value)) in _INDEX
        for field, value in (("category", category), ("subcategory", subcategory))
    )
