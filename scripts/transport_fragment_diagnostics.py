"""Describe the sender's complete byte count at a fixed number of emitted halves."""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
from math import comb
from typing import Any

Row = dict[str, Any]


def pair_counts(symbols: int, emitted: int) -> dict[int, int]:
    """Count masks with each possible number of complete byte pairs."""
    if symbols <= 0 or not 0 <= emitted <= 2 * symbols:
        raise ValueError("Invalid byte or fragment count")
    result: dict[int, int] = {}
    for paired in range(max(0, emitted - symbols), emitted // 2 + 1):
        single = emitted - 2 * paired
        result[paired] = comb(symbols, paired) * comb(symbols - paired, single) * 2**single
    if sum(result.values()) != comb(2 * symbols, emitted):
        raise ValueError("The mask counts do not exhaust the possible assignments")
    return result


def uniform_pairing(symbols: int, data: int, emitted: int) -> Fraction:
    """Chance of reaching the sender threshold for a uniform mask of the given weight."""
    if not 0 < data <= symbols:
        raise ValueError("Expected a positive data width within the block")
    masks = pair_counts(symbols, emitted)
    return Fraction(sum(n for k, n in masks.items() if k >= data), sum(masks.values()))


def _stage(row: Row, symbols: int, data: int) -> str:
    usable = row["usable_bytes"]
    single = row["missing_one"]
    emitted = row["emitted"]
    if (
        min(usable, single, row["missing_both"]) < 0
        or usable + single + row["missing_both"] != symbols
        or emitted != 2 * usable + single
        or bool(row["sender_over_budget"]) != (usable < data)
        or (row["good"] and usable < data)
    ):
        raise ValueError("Inconsistent fragment or sender counts")
    if row["good"]:
        return "correct"
    if emitted < 2 * data:
        return "too_few_fragments"
    return "incomplete_pairs" if usable < data else "after_sender"


def fragment_summary(streams: list[Row], symbols: int, data: int) -> Row:
    """Decompose failures and sum individual reference probabilities without pooling files."""
    if not streams or not 0 < data <= symbols:
        raise ValueError("Expected a block width and at least one stream")
    counts = Counter(_stage(s, symbols, data) for s in streams)
    reference = sum(uniform_pairing(symbols, data, s["emitted"]) for s in streams)
    return {
        "files": len(streams),
        "correct": counts["correct"],
        "too_few_fragments": counts["too_few_fragments"],
        "incomplete_pairs": counts["incomplete_pairs"],
        "after_sender": counts["after_sender"],
        "met_threshold": counts["correct"] + counts["after_sender"],
        "uniform_expected_met_threshold": float(reference),
        "sender_margin_histogram": dict(Counter(str(s["usable_bytes"] - data) for s in streams)),
    }
