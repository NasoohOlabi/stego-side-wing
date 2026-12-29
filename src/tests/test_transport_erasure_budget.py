"""Cross-check sender erasure counts against complete, correctly classified public fragments."""

import random

import pytest

from workflows.pipelines.transport import sender_erasure_budget
from workflows.utils.transport_codec import TransportProfile, encode_packets, recover_streams


def _plan(packets, dropped):
    return [
        {
            "stream_id": p.stream_id,
            "sequence": p.sequence,
            "comment_id": None if p.sequence in dropped else f"reply-{p.stream_id}-{p.sequence}",
        }
        for p in packets
    ]


def _profile(bits, depth):
    return TransportProfile(
        data_bytes=16,
        parity_bytes=4,
        addressing="roster",
        fragment_bits=bits,
        interleave_depth=depth,
    )


@pytest.mark.parametrize("bits", [4, 8])
@pytest.mark.parametrize("depth", [1, 2, 3])
@pytest.mark.parametrize("extra", [0, 1])
def test_one_block_over_budget_stops_even_when_other_blocks_have_spare_capacity(bits, depth, extra):
    profile = _profile(bits, depth)
    text = "a local test " * 7
    packets = encode_packets(text, 0, profile)
    blocks = len(packets) // profile.block_frames
    # In the final group the last block occupies the last column of each interleaved row.
    group = (blocks - depth) * profile.block_bytes
    gaps = {(group + depth * i + depth - 1) * profile.parts for i in range(4 + extra)}
    if bits == 4:
        gaps.add(min(gaps) + 1)
    result = sender_erasure_budget(_plan(packets, gaps), profile)
    stream = result["streams"][0]
    assert stream["missing_bytes"] == 4 + extra
    assert stream["block_margins"] == [4] * (blocks - 1) + [-extra]
    observed = [p for p in packets if p.sequence not in gaps]
    actual = recover_streams(observed, profile)[0]
    assert result["within_budget"] == stream["within_budget"] == (extra == 0)
    assert (actual.protected_payload == text) == result["within_budget"]
    assert actual.error == ("too_many_erasures" if extra else None)


def test_same_number_of_gaps_can_erase_different_numbers_of_bytes_per_stream():
    profile = _profile(4, 1)
    first = _plan(encode_packets("first", 0, profile, stream_count=2), {0, 1, 2, 3, 5, 6})
    last = _plan(encode_packets("other", 1, profile, stream_count=2), {0, 2, 4, 6, 8, 10})
    mixed = [f for pair in zip(first, last, strict=True) for f in pair]
    budget = sender_erasure_budget(mixed, profile)
    assert not budget["within_budget"]
    assert [s["block_margins"] for s in budget["streams"]] == [[0], [-2]]
    assert [s["within_budget"] for s in budget["streams"]] == [True, False]


def test_empty_or_malformed_plan_cannot_claim_sufficient_coverage():
    profile = _profile(8, 1)
    plan = _plan(encode_packets("eight", 0, profile), set())
    assert not sender_erasure_budget([], profile)["within_budget"]
    assert sender_erasure_budget(plan, profile)["streams"][0]["block_margins"] == [4]
    with pytest.raises(ValueError, match="Incomplete"):
        sender_erasure_budget(plan[:-1], profile)
    with pytest.raises(ValueError, match="ordered"):
        sender_erasure_budget(plan[:3] + plan[2:], profile)


@pytest.mark.parametrize("bits", [4, 8])
def test_uneven_bursts_match_the_actual_receiver_across_group_boundaries(bits):
    rng = random.Random(2731)
    for depth in (1, 2, 5):
        profile = _profile(bits, depth)
        text = "many words " * 15
        packets = encode_packets(text, 0, profile)
        for _ in range(20):
            start = rng.randrange(len(packets))
            dropped = set(range(start, start + rng.randrange(1, 40)))
            surviving = [p for p in packets if p.sequence not in dropped]
            actual = recover_streams(surviving, profile)[0]
            budget = sender_erasure_budget(_plan(packets, dropped), profile)
            assert budget["within_budget"] == (actual.protected_payload == text)
