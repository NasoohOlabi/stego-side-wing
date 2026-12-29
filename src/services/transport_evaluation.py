"""Offline fault injection and descriptive behavior metrics for transport runs."""

from __future__ import annotations

import json
import random
import re
from collections import Counter
from collections.abc import Sequence
from itertools import pairwise
from statistics import mean, median
from typing import Any, Literal

from pydantic import BaseModel, Field

from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.comment_overlap import CommentIndex
from workflows.utils.transport_codec import TransportProfile

LossKind = Literal["reply", "burst", "post"]
Row = dict[str, Any]


def telemetry_payload(calls: Sequence[Row], size: int) -> bytes:
    """Take a fixed-size UTF-8 excerpt of real request statistics without prompt text."""
    if size < 1:
        raise ValueError("A positive byte count is required")
    keys = (
        "role",
        "success",
        "elapsed_ms",
        "prompt_tokens",
        "completion_tokens",
        "finish_reason",
        "model",
        "http_status",
        "error_kind",
    )
    output = bytearray()
    for row in calls:
        line = json.dumps({key: row[key] for key in keys}, ensure_ascii=True) + "\n"
        output.extend(line.encode("ascii"))
        if len(output) >= size:
            return bytes(output[:size])
    raise ValueError("Insufficient request telemetry for the requested byte count")


class BehaviorSample(BaseModel):
    """One public reply with its post and visible parent context."""

    post_id: str
    title: str
    body: str
    parent_body: str = ""
    is_root: bool = False
    created_utc: float | None = None


class LossResult(BaseModel):
    """Counts over paired replays of a fixed set of model decisions."""

    kind: LossKind
    percent: int
    trials: int = Field(ge=1)
    reply_losses: int = 0
    exact_batches: int = 0
    exact_messages: int = 0
    silent_mismatches: int = 0


def surviving_observations(
    replies: list[Observation], kind: LossKind, percent: int, rng: random.Random
) -> list[Observation]:
    if kind == "post":
        posts = sorted({row.post_id for row in replies})
        lost = set(rng.sample(posts, round(len(posts) * percent / 100)))
        return [row for row in replies if row.post_id not in lost]
    count = round(len(replies) * percent / 100)
    if kind == "burst":
        start = rng.randrange(len(replies) - count + 1)
        return replies[:start] + replies[start + count :]
    indices = set(rng.sample(range(len(replies)), count))
    return [row for i, row in enumerate(replies) if i not in indices]


def _loss_point(
    replies: list[Observation],
    profile: TransportProfile,
    expected: dict[int, str],
    rng: random.Random,
    point: LossResult,
) -> LossResult:
    for _ in range(point.trials):
        sample = surviving_observations(replies, point.kind, point.percent, rng)
        point.reply_losses += len(replies) - len(sample)
        result = assemble_messages(sample, profile, payload_transform="plain")
        got = {row["stream_id"]: row["payload"] for row in result["messages"] if row["succeeded"]}
        point.exact_batches += int(got == expected)
        point.exact_messages += sum(got.get(k) == v for k, v in expected.items())
        point.silent_mismatches += sum(expected.get(k) != v for k, v in got.items())
    return point


def loss_sweep(
    replies: list[Observation],
    profile: TransportProfile,
    expected: dict[int, str],
    *,
    seed: int,
    trials: int,
    percentages: Sequence[int] = (5, 10, 15, 20, 25, 30, 40),
) -> list[LossResult]:
    """Use emission order for burst removal only. All decoding is order-independent."""
    if not expected or any(not 0 <= p <= 100 for p in percentages):
        raise ValueError("Provide messages and loss percentages in [0, 100]")
    points: list[LossResult] = []
    kinds: tuple[LossKind, ...] = ("reply", "burst", "post")
    for kind in kinds:
        for percent in percentages:
            point = LossResult(kind=kind, percent=percent, trials=trials)
            rng = random.Random(f"{seed}/{kind}/{percent}")
            points.append(_loss_point(replies, profile, expected, rng, point))
    return points


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _overlap(a: str, b: str) -> float:
    x, y = set(_tokens(a)), set(_tokens(b))
    return len(x & y) / max(1, len(x | y))


def thread_reuse(
    history: Sequence[BehaviorSample],
    generated: Sequence[BehaviorSample],
    controls: Sequence[BehaviorSample],
) -> Counter[str]:
    """Count normalized matches against other comments on the same thread.

    Controls are a subset of history. Count each historical comment only once
    per phrase, so even repeated phrases in a control cannot match itself.
    """
    index = CommentIndex(row.body for row in history)
    result: Counter[str] = Counter()
    for group, samples, own in (("generated", generated, False), ("historical", controls, True)):
        for sample in samples:
            match = index.match(sample.body, exclude_self=own)
            result[f"{group}_exact"] += int(match.exact)
            result[f"{group}_at_least_eight_words"] += int(match.at_least_eight_words)
            result[f"{group}_shared_eight_words"] += int(match.shared_eight_words)
    return result


def _history(samples: list[BehaviorSample]) -> Row:
    pairs = list(pairwise(samples))
    counts = Counter(row.post_id for row in samples)
    jumps = [_overlap(a.title, b.title) for a, b in pairs if a.post_id != b.post_id]
    intervals = [
        b.created_utc - a.created_utc
        for a, b in pairs
        if a.created_utc is not None
        and b.created_utc is not None
        and b.created_utc >= a.created_utc
    ]
    return {
        "distinct_posts": len(counts),
        "max_replies_per_post": max(counts.values(), default=0),
        "post_switch_fraction": len(jumps) / len(pairs) if pairs else None,
        "median_title_jaccard_on_switch": median(jumps) if jumps else None,
        "median_interval_seconds": median(intervals) if intervals else None,
    }


def behavior_summary(samples: list[BehaviorSample], *, chronological: bool = True) -> Row:
    """Describe text repetition and context overlap. Metrics are not human judgments."""
    if not samples:
        return {"replies": 0}
    normalized = [" ".join(_tokens(row.body)) for row in samples]
    lengths = [len(body.split()) for body in normalized]
    overlaps = [_overlap(row.body, row.parent_body) for row in samples if row.parent_body]
    starts = Counter(" ".join(body.split()[:3]) for body in normalized if len(body.split()) >= 3)
    return {
        "replies": len(samples),
        "total_words": sum(lengths),
        "median_words": median(lengths),
        "mean_words": mean(lengths),
        "duplicate_texts": len(samples) - len(set(normalized)),
        "repeated_three_word_starts": sum(count - 1 for count in starts.values()),
        "median_parent_jaccard": median(overlaps) if overlaps else None,
        "root_fraction": mean(int(row.is_root) for row in samples),
        **(_history(samples) if chronological else {}),
    }
