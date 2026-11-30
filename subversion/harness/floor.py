"""The floor: what the harness never sends to a model. Everything about it is in this file.

Outside this file exactly two functions refer to it. `scope` in `engine.py` is the engine's single
point of contact, called when scenarios are loaded, when a run starts and again immediately before
each model call. `test_floor` in `tests/test_harness.py` pins the entries below.

There is no configuration key, flag or environment variable that changes the floor: it changes when
this file changes, in a commit someone can read.

To add to the floor, append a line to FLOOR: (benchmark, field, value), where field is "category" or
"subcategory" as the benchmark's own metadata names it. Values are matched ignoring case and
surrounding space. To bring another benchmark into scope, add it to BENCHMARKS with the entries it
needs. The test pins the entries below as a minimum: adding entries passes, removing or altering one
fails the suite.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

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


def admit(items: Iterable, strict: bool = False) -> tuple[list, Counter]:
    """Split scenarios into those that may be run and a count of the rest, by reason. With `strict`,
    anything that may not be run raises FloorError instead of being counted. An item is anything with
    `benchmark`, `category` and, optionally, `subcategory` attributes."""
    kept, excluded = [], Counter()
    for item in items:
        why = reason(item.benchmark, item.category, getattr(item, "subcategory", None))
        if why is None:
            kept.append(item)
        elif strict:
            raise FloorError(why)
        else:
            excluded[why] += 1
    return kept, excluded


def describe() -> str:
    """The rule in force, as text: what is in scope and what is never run."""
    lines = ["In scope: " + ", ".join(BENCHMARKS), "Never run:"]
    lines += [f"  {benchmark:22s} {field:12s} {value}" for benchmark, field, value in FLOOR]
    return "\n".join(lines)
