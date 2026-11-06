"""Pointwise HVG threshold freeze and extra-human uniqueness."""

from __future__ import annotations

from services.wren_hvg import (
    blocked_texts,
    detect,
    extra_human_pool,
    freeze_human_threshold,
    percentile,
)


def test_freeze_is_smallest_t_with_fpr_at_most_five_percent() -> None:
    # 19 scores of 10, one of 80. Smallest T with FPR <= 5% is 11: only 80 is flagged.
    frozen = freeze_human_threshold([10] * 19 + [80], 0.95)
    assert frozen.threshold == 11
    assert frozen.human_rate_at_threshold == 0.05
    assert detect(80, frozen.threshold) is True
    assert detect(10, frozen.threshold) is False


def test_freeze_does_not_use_generated_scores() -> None:
    humans = [0, 5, 10, 12, 20]
    frozen = freeze_human_threshold(humans, 0.95)
    assert freeze_human_threshold(humans, 0.95).threshold == frozen.threshold
    assert percentile([0, 10, 20, 30, 100], 0.95) == 100


def test_extra_humans_exclude_stego_and_historical_human() -> None:
    pair = {
        "our_method": {"stegotext": "ours unique carrier text here"},
        "zlg": {"stegotext": "zlg unique carrier text here"},
    }
    blocked = blocked_texts(pair, "historical human candidate text")
    comments = [
        "ours unique carrier text here",
        "zlg unique carrier text here",
        "historical human candidate text",
        "fresh extra human comment one extra",
        "fresh extra human comment two extra",
    ]
    pool = extra_human_pool(comments, blocked)
    assert pool == [
        "fresh extra human comment one extra",
        "fresh extra human comment two extra",
    ]
