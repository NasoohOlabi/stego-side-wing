"""Cross-check split-byte accounting against explicit masks and an independent recurrence."""

import sys
from collections import Counter
from fractions import Fraction
from itertools import product
from math import comb
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from transport_fragment_diagnostics import fragment_summary, pair_counts, uniform_pairing


def test_exact_mask_counts_for_small_blocks():
    for symbols in range(1, 7):
        counts = [Counter() for _ in range(2 * symbols + 1)]
        for mask in product((0, 1), repeat=2 * symbols):
            paired = sum(a * b for a, b in zip(mask[::2], mask[1::2], strict=True))
            counts[sum(mask)][paired] += 1
        for emitted, expected in enumerate(counts):
            assert pair_counts(symbols, emitted) == expected


def test_study_weights_by_building_a_block_one_byte_at_a_time():
    ways = Counter({(0, 0): 1})
    for _ in range(28):
        expanded = Counter()
        for (total, complete), n in ways.items():
            expanded[total, complete] += n
            expanded[total + 1, complete] += 2 * n
            expanded[total + 2, complete + 1] += n
        ways = expanded
    for m in range(57):
        passing = sum(ways[m, k] for k in range(16, 29))
        chance = uniform_pairing(28, 16, m)
        assert chance == Fraction(passing, comb(56, m))
        assert (chance == 0) == (m < 32)
        assert (chance == 1) == (m >= 44)


def _stream(pairs, singles, good=0):
    return {
        "usable_bytes": pairs,
        "missing_one": singles,
        "missing_both": 28 - pairs - singles,
        "emitted": 2 * pairs + singles,
        "good": good,
        "sender_over_budget": int(pairs < 16),
    }


def test_sender_shortage_is_separate_from_failures_after_emission():
    rows = [_stream(15, 1), _stream(15, 10), _stream(16, 12), _stream(28, 0, 1)]
    stats = fragment_summary(rows, 28, 16)
    assert stats["files"] == 4 and stats["met_threshold"] == 2
    for key in ("too_few_fragments", "incomplete_pairs", "after_sender", "correct"):
        assert stats[key] == 1
    assert stats["sender_margin_histogram"] == {"-1": 2, "0": 1, "12": 1}
    assert 2 < stats["uniform_expected_met_threshold"] < 3


@pytest.mark.parametrize("args", [(28, 0, 10), (28, 30, 5), (28, 16, -1), (28, 16, 57)])
def test_bad_widths_or_fragment_totals_fail(args):
    with pytest.raises(ValueError):
        uniform_pairing(*args)


@pytest.mark.parametrize("field", ["emitted", "usable_bytes", "missing_both", "good"])
def test_inconsistent_sender_record_is_rejected(field):
    bad = _stream(15, 9)
    bad[field] += 1
    with pytest.raises(ValueError, match="Inconsistent"):
        fragment_summary([bad], 28, 16)
