"""Packet layout, bounded erasure recovery, and independent stream integrity."""

import random
import zlib
from itertools import combinations

import pytest

from workflows.utils.transport_codec import (
    Packet,
    TransportProfile,
    _decompressed,
    encode_packets,
    packet_bits,
    read_packet,
    recover_streams,
    transport_body,
)


def test_compression_saves_frames_and_preserves_a_short_companion():
    profile = TransportProfile(data_bytes=96, parity_bytes=32, sequence_bits=10)
    text = "بيانات تجريبية\r\n" * 1000
    data, compressed = transport_body(text, profile, True)
    assert compressed and len(data) < len(text.encode())
    with pytest.raises(ValueError, match="eligible"):
        encode_packets(text, 0, profile, max_frames=1024)
    first = encode_packets(text, 0, profile, stream_count=2, compress=True, max_frames=1024)
    second = encode_packets("short", 1, profile, stream_count=2, compress=True)
    assert second == encode_packets("short", 1, profile, stream_count=2)
    recovered = recover_streams(first[32:] + second, profile)
    assert [r.protected_payload for r in recovered] == [text, "short"]
    assert [r.compressed for r in recovered] == [True, False]
    assert [r.announced_count for r in recovered] == [2, 2]
    with pytest.raises(ValueError, match="plain"):
        encode_packets(text, 0, profile, transform="secure_compact_v2", compress=True)


def test_decompression_is_length_bounded_and_rejects_trailing_or_truncated_data():
    data = zlib.compress(b"x" * 1000)
    packed = (1000).to_bytes(3, "big") + data
    assert _decompressed(packed) == b"x" * 1000
    for bad in (b"", b"bad-data", b"\x00\x00\x01" + data, packed + data, packed[:-1]):
        with pytest.raises(ValueError, match="invalid_compression"):
            _decompressed(bad)


@pytest.mark.parametrize("fragment_bits", [4, 8])
def test_packet_roundtrip_all_spare_widths(fragment_bits):
    profile = TransportProfile(fragment_bits=fragment_bits, sequence_bits=6)
    packet = Packet(stream_id=3, sequence=45, value=(1 << fragment_bits) - 1)
    for extra in range(10):
        bits = packet_bits(packet, profile, "post", profile.frame_width + extra)
        assert len(bits) == profile.frame_width + extra
        assert read_packet(bits, profile, "post") == packet
        if extra:
            broken = str(1 - int(bits[0])) + bits[1:]
            assert read_packet(broken, profile, "post") is None
    assert read_packet("01", profile, "post") is None
    assert read_packet("x" * 17, profile, "post") is None
    with pytest.raises(ValueError, match="capacity"):
        packet_bits(packet, profile, "post", profile.frame_width - 1)


def test_exhaustive_two_erasure_positions_including_header_and_parity():
    profile = TransportProfile(data_bytes=10, parity_bytes=2, sequence_bits=4)
    packets = encode_packets("xz", 1, profile)
    for lost in combinations(range(len(packets)), 2):
        kept = [p for p in reversed(packets) if p.sequence not in lost]
        result = recover_streams(kept, profile)[0]
        assert result.protected_payload == "xz"
        assert result.erased_bytes == 2
        assert result.corrected_bytes == 0


def test_single_slot_roster_needs_no_sequence_bits():
    profile = TransportProfile(addressing="roster", sequence_bits=0, stream_bits=1)
    original = Packet(stream_id=1, sequence=125, value=0x5E)
    assert profile.frame_width == 9
    bits = packet_bits(original, profile, "p", 9)
    assert bits == "101011110"
    assert read_packet(bits, profile, "p", post_rank=125) == original
    assert read_packet(bits, profile, "p") is None


def test_wrong_symbol_plus_erasures_decode_at_bound():
    profile = TransportProfile(data_bytes=12, parity_bytes=4, sequence_bits=4)
    packets = encode_packets("😀", 0, profile)
    packets[5] = packets[5].model_copy(update={"value": packets[5].value ^ 4})
    result = recover_streams(packets[2:], profile)[0]
    assert result.protected_payload == "😀"
    assert result.corrected_bytes == 1
    assert result.erased_bytes == 2


def test_duplicate_is_idempotent_conflict_is_erased_and_other_message_survives():
    profile = TransportProfile()
    a = encode_packets("first", 0, profile)
    b = encode_packets("ثانية", 1, profile)
    mixed = a[9:] + b + [b[5], b[4].model_copy(update={"value": b[4].value ^ 1})]
    random.Random(21).shuffle(mixed)
    failed, recovered = recover_streams(mixed, profile)
    assert failed.error == "too_many_erasures"
    assert failed.protected_payload is None
    assert recovered.protected_payload == "ثانية"
    assert recovered.duplicate_frames == 1
    assert recovered.conflicting_frames == recovered.erased_bytes == 1


def test_lost_final_block_and_spliced_valid_codeword_are_rejected():
    profile = TransportProfile(data_bytes=12, parity_bytes=4, sequence_bits=5)
    a = encode_packets("A" * 16, 0, profile)
    b = encode_packets("B" * 16, 0, profile)
    assert recover_streams(a[:16], profile)[0].error == "too_many_erasures"
    bad = recover_streams(a[:16] + b[16:], profile)[0]
    assert bad.error == "checksum_mismatch"
    assert bad.protected_payload is None
    moved = [packet.model_copy(update={"stream_id": 1}) for packet in a]
    assert recover_streams(moved, profile)[0].error == "checksum_mismatch"


@pytest.mark.parametrize("fragment_bits", [4, 8])
def test_interleaving_distributes_a_consecutive_burst_across_codewords(fragment_bits):
    profile = TransportProfile(
        data_bytes=12,
        parity_bytes=4,
        sequence_bits=8,
        fragment_bits=fragment_bits,
        interleave_depth=4,
    )
    payload = "payload" * 10
    packets = encode_packets(payload, 0, profile)
    assert len(packets) == 8 * profile.block_frames
    limit = profile.interleave_depth * profile.parity_bytes * profile.parts
    for start in range(0, len(packets) - limit + 1, profile.parts):
        result = recover_streams(packets[:start] + packets[start + limit :], profile)[0]
        assert result.protected_payload == payload
        assert result.erased_bytes == 16
    assert recover_streams(packets[limit + 1 :], profile)[0].error == "too_many_erasures"


def test_reject_ambiguous_size_and_bounds():
    with pytest.raises(ValueError, match="255"):
        TransportProfile(data_bytes=250, parity_bytes=9)
    with pytest.raises(ValueError, match="codeword"):
        TransportProfile(sequence_bits=4)
    with pytest.raises(ValueError, match="Stream ID"):
        encode_packets("a", 4, TransportProfile())
    with pytest.raises(ValueError, match="sequence space"):
        encode_packets("x" * 17, 0, TransportProfile())
    with pytest.raises(ValueError, match="sequence space"):
        encode_packets("🍓" * 5, 0, TransportProfile())
    assert recover_streams([], TransportProfile()) == []


@pytest.mark.parametrize("size", [0, 1, 16, 17, 32, 64, 256, 32768])
def test_payload_sizes_with_reproducible_block_losses(size):
    profile = TransportProfile(data_bytes=96, parity_bytes=32, sequence_bits=16)
    rng = random.Random(14)
    payload = "".join(rng.choices("ABCDef01234", k=size))
    sent = encode_packets(payload, 2, profile)
    kept = []
    for start in range(0, len(sent), profile.block_frames):
        kept.extend(rng.sample(sent[start : start + profile.block_frames], 96))
    rng.shuffle(kept)
    result = recover_streams(kept, profile)[0]
    assert result.expected_frames == len(sent)
    assert result.erased_bytes == len(sent) - len(kept)
    assert result.protected_payload == payload
