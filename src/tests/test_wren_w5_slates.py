"""W5 independent slates change task identity without touching original J1 seed."""

from __future__ import annotations

from services.judge_slate_service import build_standout, build_standout_variant


def _pair() -> tuple[dict, dict, list[str]]:
    humans = [f"human comment body number {i:02d} extra words" for i in range(12)]
    pair = {
        "our_method": {
            "pair_id": "pair-1",
            "post_id": "post-1",
            "stegotext": "our insert that is long enough",
        },
        "zlg": {
            "pair_id": "pair-1",
            "post_id": "post-1",
            "stegotext": "zlg insert that is long enough",
        },
    }
    post = {"title": "t", "selftext": "b", "subreddit": "news"}
    return pair, post, humans


def test_variant_slates_differ_from_original() -> None:
    pair, post, comments = _pair()
    original = build_standout(pair, post, comments)
    variant = build_standout_variant(pair, post, comments, "s1", slot_shift=1)
    assert original[0].slate_seed != variant[0].slate_seed
    assert original[0].prompt_fields["numbered_comments"] != variant[0].prompt_fields["numbered_comments"]
    assert original[0].answer["inserted_index"] == original[1].answer["inserted_index"]
    assert variant[0].answer["inserted_index"] == variant[1].answer["inserted_index"]


def test_trailing_whitespace_carrier_still_matches_slate() -> None:
    pair, post, comments = _pair()
    pair["our_method"]["stegotext"] = "our insert that is long enough\n"
    ours, _zlg = build_standout(pair, post, comments)
    slot = ours.answer["inserted_index"] - 1
    assert ours.candidates[slot]["text"] == ours.carrier_text
    assert ours.carrier_text == "our insert that is long enough"


def test_paired_variant_shares_distractors() -> None:
    pair, post, comments = _pair()
    ours, zlg = build_standout_variant(pair, post, comments, "s2", slot_shift=2)
    slot = ours.answer["inserted_index"] - 1
    ours_rest = [c for i, c in enumerate(ours.candidates) if i != slot]
    zlg_rest = [c for i, c in enumerate(zlg.candidates) if i != slot]
    assert ours_rest == zlg_rest
