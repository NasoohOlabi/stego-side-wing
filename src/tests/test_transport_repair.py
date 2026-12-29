"""Revisit only the missing slots required for whole bytes in a deficient roster block."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from workflows.pipelines.transport import (
    SendOptions,
    assemble_messages,
    observe_messages,
    send_messages,
)
from workflows.utils.stego_codec import augment_post_with_selection_bits
from workflows.utils.text_utils import flatten_comments
from workflows.utils.transport_codec import TransportProfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import run_transport_repair as pilot


def _posts(count: int, choices: int = 8) -> list[dict]:
    return [
        {
            "id": f"p{i:03d}",
            "comments": [
                {"id": f"c{i}-{j}", "author": "history", "body": "Discuss.", "replies": []}
                for j in range(choices - 1)
            ],
            "angles": [
                {"source_quote": "Discuss.", "tangent": f"Subject {j}", "category": "test"}
                for j in range(choices)
            ],
        }
        for i in reversed(range(count))
    ]


def _reader(*, stego_text, angles, strict_mode):
    assert strict_mode
    return next(i for i, a in enumerate(angles) if a["tangent"] == stego_text)


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "post_level_v1")
    monkeypatch.setenv("WORKFLOW_PAYLOAD_TRANSFORM", "plain")


def _trial(missing, budget, *, fail_again=(), depth=1, messages=None, uneven=False, bits=4):
    profile = TransportProfile(
        data_bytes=16,
        parity_bytes=4,
        addressing="roster",
        fragment_bits=bits,
        interleave_depth=depth,
        stream_bits=1,
        sequence_bits=1,
    )
    inputs = messages or {0: "file"}
    sizes = [profile.frame_count(len(text.encode())) for text in inputs.values()]
    planned = sum(sizes)
    choices = 1 << (profile.frame_width // 2)
    posts = _posts(max(sizes) // profile.slots, choices)
    if uneven:
        for post in posts:
            post["comments"].append({**post["comments"][0], "id": post["id"] + "-extra"})
    calls = []

    def encoder(*, post, bits, max_retries, ranked_validation):
        assert ranked_validation and max_retries == 0
        index = len(calls)
        calls.append((post["id"], bits))
        if index in missing or index - planned in fail_again:
            return {"succeeded": False, "error": "forced"}
        # send_messages already expanded recoverable bits to the full selection widths.
        plan = augment_post_with_selection_bits(bits, post)
        return {"succeeded": True, "stego_text": plan["angleEmbedding"]["selectedAngle"]["tangent"]}

    result = send_messages(
        encoder,
        inputs,
        posts,
        "sender",
        profile,
        SendOptions(max_frames_per_post=2, ranked_validation=True, repair_attempts_per_byte=budget),
    )
    assert all(len(flatten_comments(p["comments"])) == choices - 1 + int(uneven) for p in posts)
    assert (
        len({f["comment_id"] for f in result["frames"] if f["comment_id"]})
        == result["emitted_frames"]
    )
    assert all(len(f["attempts"]) <= 2 for f in result["frames"])
    observed = observe_messages(_reader, result["posts"], "sender", profile)
    assert len(observed) == result["emitted_frames"]
    received = assemble_messages(observed, profile, "plain")
    released = {m["stream_id"]: m["payload"] for m in received["messages"] if m["succeeded"]}
    assert all(inputs[k] == text for k, text in released.items())
    return result, released, calls[:planned], calls[planned:]


def test_repair_with_nine_parent_choices_uses_the_same_channel_as_the_initial_pass():
    result, restored, first, extra = _trial({0, 2, 4, 6, 8}, 2, uneven=True)
    assert result["erasure_budget"]["within_budget"]
    assert extra == [first[0]]
    assert restored == {0: "file"}


def test_selects_incomplete_halves_before_full_gaps_and_stops_at_threshold():
    result, restored, first, extra = _trial({0, 1, 2, 4, 6, 8}, 2)
    assert extra == [first[2]]
    assert result["repair"]["attempts"] == result["repair"]["accepted"] == 1
    assert not result["repair"]["before"]["within_budget"]
    assert result["erasure_budget"]["within_budget"] and restored == {0: "file"}
    assert not result["succeeded"] and result["generation_failures"] == 5
    assert [f["sequence"] for f in result["frames"] if len(f["attempts"]) == 2] == [2]


def test_does_not_retry_a_second_time_or_exceed_the_cap():
    gaps = {0, 2, 4, 6, 8}
    result, restored, first, extra = _trial(gaps, 2, fail_again={0, 1})
    assert extra == [first[0], first[2]] and not restored
    assert result["repair"]["accepted"] == 0 and not result["erasure_budget"]["within_budget"]
    _, restored, first, extra = _trial(gaps, 2, fail_again={0})
    assert extra == [first[0], first[2]] and restored == {0: "file"}


def test_incomplete_pairs_require_two_available_attempts():
    gaps = set(range(10))
    _, restored, _, extra = _trial(gaps, 1)
    assert not extra and not restored
    _, restored, first, extra = _trial(gaps, 2)
    assert extra == first[:2] and restored == {0: "file"}
    _, restored, first, extra = _trial(gaps, 2, fail_again={0})
    assert extra == first[:1] and not restored


@pytest.mark.parametrize("budget", [0, 2])
def test_no_extra_work_in_healthy_blocks(budget):
    result, restored, _, extra = _trial({0, 2, 4, 6}, budget)
    assert not extra and restored == {0: "file"}
    assert ("repair" in result) == bool(budget)


def test_default_preserves_a_failed_single_pass():
    result, restored, _, extra = _trial({0, 2, 4, 6, 8}, 0)
    assert not restored and not extra and "repair" not in result


def test_repair_respects_interleaving_and_the_other_stream():
    # The second logical byte column, stream 1, has five missing second halves.
    gaps = {2 * (2 * (2 * i + 1) + 1) + 1 for i in range(5)}
    inputs = {0: "file", 1: "other"}
    result, restored, first, extra = _trial(gaps, 2, depth=2, messages=inputs)
    assert extra == [first[min(gaps)]] and restored == inputs
    margins = [s["block_margins"] for s in result["erasure_budget"]["streams"]]
    assert margins == [[4, 4], [4, 0]]


def test_inline_repair_rejected_before_calls():
    with pytest.raises(ValueError, match="fixed roster slots"):
        send_messages(
            lambda **_kwargs: pytest.fail("No generator expected"),
            {0: "ok"},
            _posts(32),
            "sender",
            TransportProfile(),
            SendOptions(repair_attempts_per_byte=1),
        )


def test_byte_repair_after_shorter_stream_ends_in_second_interleaved_group():
    # Forty frames per stream in the first group. Only stream zero needs another group.
    inputs = {0: "a" * 28, 1: "short"}
    gaps = {80 + 2 * i for i in range(5)}
    result, restored, first, extra = _trial(gaps, 2, depth=2, messages=inputs, bits=8)
    assert len(first) == 120
    assert extra == [first[80]] and restored == inputs
    assert [s["block_margins"] for s in result["erasure_budget"]["streams"]] == [
        [4, 4, 0, 4],
        [4, 4],
    ]


def test_original_sender_prefix_is_checked_before_live_calls():
    kwargs = {"post": _posts(1)[0], "bits": "011010", "max_retries": 0, "ranked_validation": True}
    old = {"key": pilot.live.generation_key(**kwargs), "succeeded": False}

    def reject(**_kwargs):
        pytest.fail("Attempted a live call during the original pass")

    with pytest.raises(ValueError, match="Incomplete original"):
        pilot.FirstPass([old] * 111, reject)
    replay = pilot.FirstPass([old] * 112, reject)
    for _ in range(111):
        assert replay(**kwargs) is old
    with pytest.raises(ValueError, match="placement changed"):
        replay(**{**kwargs, "ranked_validation": False})
    assert replay.attempts == 0
    replacement = {"succeeded": True}
    replay = pilot.FirstPass([old] * 112, lambda **_kwargs: replacement)
    assert all(replay(**kwargs) is old for _ in range(112))
    assert replay(**kwargs) is replacement
    assert replay.attempts == 1


def test_repair_margin_bytes_builds_parity_buffer_above_threshold():
    profile = TransportProfile(
        data_bytes=16,
        parity_bytes=4,
        addressing="roster",
        fragment_bits=4,
        interleave_depth=1,
        stream_bits=1,
        sequence_bits=1,
    )
    posts = _posts(20, 8)
    calls = []
    # Four single-half gaps leave 0 spare parity; margin=2 should repair two of them.
    missing = {0, 2, 4, 6}

    def encoder(*, post, bits, max_retries, ranked_validation):
        index = len(calls)
        calls.append((post["id"], bits))
        if index in missing:
            return {"succeeded": False, "error": "forced"}
        plan = augment_post_with_selection_bits(bits, post)
        return {"succeeded": True, "stego_text": plan["angleEmbedding"]["selectedAngle"]["tangent"]}

    result = send_messages(
        encoder,
        {0: "file"},
        posts,
        "sender",
        profile,
        SendOptions(
            max_frames_per_post=2,
            ranked_validation=True,
            repair_attempts_per_byte=2,
            repair_margin_bytes=2,
        ),
    )
    assert result["repair"]["attempts"] == 2
    assert result["repair"]["accepted"] == 2
    assert result["erasure_budget"]["streams"][0]["block_margins"] == [2]


def test_repair_margin_validation_rejects_invalid_settings():
    profile = TransportProfile(
        data_bytes=16,
        parity_bytes=4,
        addressing="roster",
        fragment_bits=4,
        stream_bits=1,
        sequence_bits=1,
    )
    with pytest.raises(ValueError, match="repair_attempts_per_byte"):
        send_messages(
            lambda **_kwargs: pytest.fail("No generator expected"),
            {0: "ok"},
            _posts(20, 8),
            "sender",
            profile,
            SendOptions(max_frames_per_post=2, repair_margin_bytes=1),
        )
    with pytest.raises(ValueError, match="exceed parity_bytes"):
        send_messages(
            lambda **_kwargs: pytest.fail("No generator expected"),
            {0: "ok"},
            _posts(20, 8),
            "sender",
            profile,
            SendOptions(max_frames_per_post=2, repair_attempts_per_byte=1, repair_margin_bytes=5),
        )
