"""Nominal agreement and class-level error estimates, without optional statistics packages."""

from collections import Counter
from math import comb, sqrt


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    if not pairs:
        return None
    n = len(pairs)
    a, b = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    observed = sum(x == y for x, y in pairs) / n
    expected = sum(a[k] * b[k] for k in a.keys() | b.keys()) / n**2
    return (observed - expected) / (1 - expected) if expected < 1 else None


def nominal_alpha(units: list[list[str]]) -> float | None:
    # Krippendorff's coincidence weighting handles unequal numbers of raters per item.
    counts = [Counter(unit) for unit in units if len(unit) >= 2]
    totals = sum(counts, Counter())
    n = sum(totals.values())
    if n < 2:
        return None
    observed = sum((sum(c.values()) ** 2 - sum(v * v for v in c.values())) / (sum(c.values()) - 1) for c in counts) / n
    expected = (n * n - sum(v * v for v in totals.values())) / (n * (n - 1))
    return 1 - observed / expected if expected > 0 else None


def wilson(k: int, n: int) -> list[float] | None:
    if n == 0:
        return None
    z = 1.959963984540054
    p = k / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    radius = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0.0, center - radius), min(1.0, center + radius)]


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from the two discordant counts: of the pairs where the arms
    disagree, `b` went one way and `c` the other. No discordant pairs gives 1.0."""
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2**n)


def class_metrics(pairs: list[tuple[str, str]], label: str) -> dict:
    """Pairs are (judge prediction, adjudicated gold), never inferred from native scores."""
    tp = sum(p == label and g == label for p, g in pairs)
    fp = sum(p == label and g != label for p, g in pairs)
    fn = sum(p != label and g == label for p, g in pairs)
    tn = len(pairs) - tp - fp - fn
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "precision_ci95": wilson(tp, tp + fp),
        "recall": tp / (tp + fn) if tp + fn else None,
        "recall_ci95": wilson(tp, tp + fn),
    }
