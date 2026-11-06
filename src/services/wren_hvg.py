"""Pointwise human-versus-generated suspicion with a frozen human threshold."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, ConfigDict, validate_call


class WrenHvgThreshold(BaseModel):
    """Detection rule frozen on calibration humans only."""

    model_config = ConfigDict(frozen=True)
    quantile: float
    threshold: int
    n_human: int
    human_rate_at_threshold: float


@validate_call
def freeze_human_threshold(scores: list[int], quantile: float = 0.95) -> WrenHvgThreshold:
    """Smallest integer T such that the empirical human rate at score >= T is <= 1-quantile.

    If every human is below 100, T can be 100 and the calibration FPR is 0.
    """
    if not scores:
        raise ValueError("need human scores to freeze a threshold")
    if not 0 < quantile < 1:
        raise ValueError("quantile must be in (0, 1)")
    ordered = sorted(int(score) for score in scores)
    target_fpr = 1 - quantile
    threshold = 101
    for candidate in range(0, 101):
        rate = sum(score >= candidate for score in ordered) / len(ordered)
        if rate <= target_fpr:
            threshold = candidate
            break
    if threshold > 100:
        threshold = 100
    rate = sum(score >= threshold for score in ordered) / len(ordered)
    return WrenHvgThreshold(
        quantile=quantile,
        threshold=threshold,
        n_human=len(ordered),
        human_rate_at_threshold=rate,
    )


def detect(score: int | None, threshold: int) -> bool | None:
    if score is None:
        return None
    return int(score) >= threshold


def score_from_judgment(row: dict[str, Any]) -> int | None:
    if row.get("error"):
        return None
    result = row.get("result")
    if not isinstance(result, dict):
        return None
    value = result.get("suspicion")
    return int(value) if isinstance(value, int) else None


def percentile(scores: list[int], q: float) -> int:
    if not scores:
        raise ValueError("empty scores")
    ordered = sorted(scores)
    index = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return ordered[index]


def extra_human_pool(comments: list[str], blocked: set[str]) -> list[str]:
    return [text for text in comments if text not in blocked]


def blocked_texts(pair: dict[str, dict[str, Any]], historical_human: str) -> set[str]:
    blocked = {
        " ".join(str(pair[method].get("stegotext") or "").split())
        for method in ("our_method", "zlg")
        if method in pair
    }
    if historical_human:
        blocked.add(historical_human)
    return blocked
