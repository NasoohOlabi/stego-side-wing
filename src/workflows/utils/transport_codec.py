"""Packet framing for interleaved messages over the lossless selection channel.

Each visible reply carries a stream number, an address and part or all of one
Reed-Solomon symbol. Neither platform comment IDs nor timestamps encode data.
A profile is agreed before a run. Inline addressing needs no list of posts.
"""

from __future__ import annotations

import zlib
from collections import defaultdict
from collections.abc import Iterable
from functools import lru_cache
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator, validate_call
from reedsolo import ReedSolomonError, RSCodec

PROTOCOL = "selection_rs_v1"
_HEADER_BYTES = 8
_MAX_BODY = (1 << 24) - 1
_TRANSFORMS = ("plain", "hmac_xor_v1", "secure_compact_v2")


class TransportProfile(BaseModel):
    """Fixed codeword and routing layout shared by both endpoints."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    data_bytes: int = Field(default=24, ge=_HEADER_BYTES, le=254)
    parity_bytes: int = Field(default=8, ge=1, le=247)
    stream_bits: int = Field(default=2, ge=1, le=8)
    sequence_bits: int = Field(default=5, ge=0, le=24)
    fragment_bits: Literal[4, 8] = 8
    addressing: Literal["inline", "roster"] = "inline"
    interleave_depth: int = Field(default=1, ge=1, le=512)
    context_topic_bits: int | None = Field(default=None, ge=1, le=16)

    @model_validator(mode="after")
    def check_layout(self) -> Self:
        if self.block_bytes > 255:
            raise ValueError("A Reed-Solomon codeword cannot exceed 255 bytes")
        if self.addressing == "inline" and self.block_frames * self.interleave_depth > self.slots:
            raise ValueError("The sequence field cannot address a complete codeword group")
        return self

    @property
    def slots(self) -> int:
        return 1 << self.sequence_bits

    @property
    def block_bytes(self) -> int:
        return self.data_bytes + self.parity_bytes

    @property
    def parts(self) -> int:
        return 8 // self.fragment_bits

    @property
    def block_frames(self) -> int:
        return self.block_bytes * self.parts

    @property
    def frame_width(self) -> int:
        return self.stream_bits + self.sequence_bits + self.fragment_bits

    def frame_count(self, size: int) -> int:
        group = self.data_bytes * self.interleave_depth
        return (
            ((size + _HEADER_BYTES + group - 1) // group)
            * self.block_frames
            * self.interleave_depth
        )

    def wire_byte(self, offset: int) -> int:
        """Transpose a fixed group of codewords, keeping fragments of a byte adjacent."""
        if self.interleave_depth == 1:
            return offset
        block, symbol = divmod(offset, self.block_bytes)
        group, column = divmod(block, self.interleave_depth)
        return (group * self.block_bytes + symbol) * self.interleave_depth + column


DEFAULT_TRANSPORT_PROFILE = TransportProfile()


class Packet(BaseModel):
    """A decoded transport fragment with its absolute sequence number."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    stream_id: int = Field(ge=0, le=255)
    sequence: int = Field(ge=0)
    value: int = Field(ge=0, le=255)


class StreamRecovery(BaseModel):
    """Integrity-checked protected text or a failure, never a partial payload."""

    stream_id: int
    received_frames: int
    duplicate_frames: int = 0
    conflicting_frames: int = 0
    expected_frames: int | None = None
    announced_count: int = 1
    erased_bytes: int = 0
    corrected_bytes: int = 0
    compressed: bool = False
    protected_payload: str | None = None
    transform: str | None = None
    error: str | None = None


@lru_cache(maxsize=32)
def _codec(parity_bytes: int, block_bytes: int) -> RSCodec:
    # All profiles use the library's default GF(256) field and primitive polynomial.
    return RSCodec(nsym=parity_bytes, nsize=block_bytes)


def _checksum(stream_id: int, prefix: bytes, body: bytes) -> bytes:
    return zlib.crc32(bytes([stream_id]) + prefix + body).to_bytes(4, "big")


def _header(
    body: bytes, stream_id: int, transform: str, width: int, count: int, compressed: bool
) -> bytes:
    if not 1 <= count <= 1 << width:
        raise ValueError("Invalid stream count")
    # A batch announces its size in each independently repairable header.
    field = len(body) if count == 1 else (len(body) << width) | (count - 1)
    if field > _MAX_BODY:
        raise ValueError("Payload exceeds the transport length field")
    tag = 0xD0 | (4 if count > 1 else 0) | (8 if compressed else 0) | _TRANSFORMS.index(transform)
    prefix = bytes([tag]) + field.to_bytes(3, "big")
    return prefix + _checksum(stream_id, prefix, body)


def transport_body(payload: str, profile: TransportProfile, compress: bool) -> tuple[bytes, bool]:
    """Include a bounded original length. Use compression only if it saves whole frames."""
    data = payload.encode("utf-8")
    if len(data) > _MAX_BODY:
        raise ValueError("Payload exceeds the transport length field")
    if compress:
        packed = len(data).to_bytes(3, "big") + zlib.compress(data, level=9)
        if profile.frame_count(len(packed)) < profile.frame_count(len(data)):
            return packed, True
    return data, False


def _packets(envelope: bytes, stream_id: int, profile: TransportProfile) -> list[Packet]:
    padded = envelope + bytes(-len(envelope) % (profile.data_bytes * profile.interleave_depth))
    encoded = _codec(profile.parity_bytes, profile.block_bytes).encode(padded)
    if profile.interleave_depth > 1:
        ordered = bytearray(len(encoded))
        for i, value in enumerate(encoded):
            ordered[profile.wire_byte(i)] = value
        encoded = ordered
    values = encoded if profile.parts == 1 else [part for b in encoded for part in (b >> 4, b & 15)]
    return [Packet(stream_id=stream_id, sequence=i, value=v) for i, v in enumerate(values)]


@validate_call
def encode_packets(
    protected_payload: str,
    stream_id: int,
    profile: TransportProfile,
    transform: str = "plain",
    *,
    stream_count: int = 1,
    compress: bool = False,
    max_frames: int | None = None,
) -> list[Packet]:
    """Protect the length and checksum with the same code as the message."""
    if not 0 <= stream_id < 1 << profile.stream_bits:
        raise ValueError("Stream ID does not fit the agreed profile")
    if compress and transform != "plain":
        raise ValueError("Transport compression is supported only for plain UTF-8 payloads")
    body, compressed = transport_body(protected_payload, profile, compress)
    if max_frames is not None and profile.frame_count(len(body)) > max_frames:
        raise ValueError("Not enough eligible post slots for the requested messages")
    if profile.addressing == "inline" and profile.frame_count(len(body)) > profile.slots:
        raise ValueError("Message exceeds the inline sequence space")
    header = _header(body, stream_id, transform, profile.stream_bits, stream_count, compressed)
    return _packets(header + body, stream_id, profile)


def _check_bits(core: str, post_id: str, width: int) -> str:
    if not width:
        return ""
    check = zlib.crc32(f"{post_id}:{core}".encode())
    return format(check & ((1 << width) - 1), f"0{width}b")


def packet_bits(packet: Packet, profile: TransportProfile, post_id: str, capacity: int) -> str:
    """Use spare selection bits for a short per-carrier error check."""
    if capacity < profile.frame_width or capacity > 64:
        raise ValueError("Invalid packet carrier capacity")
    if packet.stream_id >= 1 << profile.stream_bits or packet.value >= 1 << profile.fragment_bits:
        raise ValueError("Packet fields exceed the agreed width")
    if profile.addressing == "inline" and packet.sequence >= profile.slots:
        raise ValueError("Sequence exceeds the inline address space")
    slot = (
        f"{packet.sequence % profile.slots:0{profile.sequence_bits}b}"
        if profile.sequence_bits
        else ""
    )
    core = (
        f"{packet.stream_id:0{profile.stream_bits}b}{slot}{packet.value:0{profile.fragment_bits}b}"
    )
    return _check_bits(core, post_id, capacity - profile.frame_width) + core


def read_packet(
    bits: str, profile: TransportProfile, post_id: str, *, post_rank: int | None = None
) -> Packet | None:
    """Read an address from observations alone, rejecting inconsistent spare bits."""
    if not profile.frame_width <= len(bits) <= 64 or set(bits) - {"0", "1"}:
        return None
    core = bits[-profile.frame_width :]
    if bits[: -profile.frame_width] != _check_bits(core, post_id, len(bits) - len(core)):
        return None
    sequence = int(core[profile.stream_bits : -profile.fragment_bits] or "0", 2)
    if profile.addressing == "roster":
        if post_rank is None or post_rank < 0:
            return None
        sequence += post_rank * profile.slots
    return Packet(
        stream_id=int(core[: profile.stream_bits], 2),
        sequence=sequence,
        value=int(core[-profile.fragment_bits :], 2),
    )


def _unique_values(packets: list[Packet], report: StreamRecovery) -> dict[int, int]:
    choices: dict[int, set[int]] = defaultdict(set)
    for packet in packets:
        values = choices[packet.sequence]
        if packet.value in values:
            report.duplicate_frames += 1
        values.add(packet.value)
    report.conflicting_frames = sum(len(values) > 1 for values in choices.values())
    return {i: next(iter(values)) for i, values in choices.items() if len(values) == 1}


def _codeword(
    values: dict[int, int], profile: TransportProfile, start: int
) -> tuple[bytearray, list[int]]:
    word = bytearray(profile.block_bytes)
    missing: list[int] = []
    for i in range(profile.block_bytes):
        pos = profile.wire_byte(start // profile.parts + i) * profile.parts
        if pos not in values or (profile.parts == 2 and pos + 1 not in values):
            missing.append(i)
        elif profile.parts == 1:
            word[i] = values[pos]
        else:
            word[i] = (values[pos] << 4) | values[pos + 1]
    return word, missing


def _repair(
    values: dict[int, int], profile: TransportProfile, report: StreamRecovery, start: int
) -> bytes:
    word, missing = _codeword(values, profile, start)
    report.erased_bytes += len(missing)
    if len(missing) > profile.parity_bytes:
        raise ValueError("too_many_erasures")
    try:
        data, _, errata = _codec(profile.parity_bytes, profile.block_bytes).decode(
            word, erase_pos=missing
        )
    except ReedSolomonError as exc:
        raise ValueError("uncorrectable_codeword") from exc
    report.corrected_bytes += len(set(errata).difference(missing))
    return bytes(data)


def _decompressed(body: bytes) -> bytes:
    if len(body) < 4:
        raise ValueError("invalid_compression")
    size = int.from_bytes(body[:3], "big")
    reader = zlib.decompressobj()
    try:
        output = reader.decompress(body[3:], size + 1)
    except zlib.error as exc:
        raise ValueError("invalid_compression") from exc
    if len(output) != size or not reader.eof or reader.unused_data or reader.unconsumed_tail:
        raise ValueError("invalid_compression")
    return output


def _validated_body(envelope: bytes, stream_id: int, size: int, compressed: bool) -> str:
    body = envelope[_HEADER_BYTES : _HEADER_BYTES + size]
    if envelope[4:_HEADER_BYTES] != _checksum(stream_id, envelope[:4], body):
        raise ValueError("checksum_mismatch")
    if any(envelope[_HEADER_BYTES + size :]):
        raise ValueError("invalid_padding")
    if compressed:
        body = _decompressed(body)
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("invalid_utf8") from exc


def _read_header(first: bytes, width: int) -> tuple[str, int, int, bool]:
    tag = first[0] - 0xD0
    if tag not in (0, 1, 2, 4, 5, 6, 8, 12):
        raise ValueError("invalid_version")
    field = int.from_bytes(first[1:4], "big")
    size, count = divmod(field, 1 << width) if tag & 4 else (field, 0)
    if tag & 4 and not count:
        raise ValueError("invalid_stream_count")
    return _TRANSFORMS[tag % 4], size, count + 1, bool(tag & 8)


def _recover_stream(
    packets: list[Packet], profile: TransportProfile, report: StreamRecovery
) -> None:
    values = _unique_values(packets, report)
    first = _repair(values, profile, report, 0)
    transform, size, count, compressed = _read_header(first, profile.stream_bits)
    expected = profile.frame_count(size)
    report.expected_frames = expected
    if profile.addressing == "inline" and expected > profile.slots:
        raise ValueError("invalid_length")
    if any(packet.sequence >= expected for packet in packets):
        raise ValueError("unexpected_sequence")
    data = bytearray(first)
    for offset in range(profile.block_frames, expected, profile.block_frames):
        data.extend(_repair(values, profile, report, offset))
    report.protected_payload = _validated_body(bytes(data), report.stream_id, size, compressed)
    report.transform = transform
    report.announced_count = count
    report.compressed = compressed


def recover_streams(packets: Iterable[Packet], profile: TransportProfile) -> list[StreamRecovery]:
    """Group by in-band stream ID. A failed stream never discards a good neighbor."""
    groups: dict[int, list[Packet]] = defaultdict(list)
    for packet in packets:
        if (
            packet.stream_id >= 1 << profile.stream_bits
            or packet.value >= 1 << profile.fragment_bits
        ):
            raise ValueError("Invalid fragment for transport profile")
        groups[packet.stream_id].append(packet)
    results: list[StreamRecovery] = []
    for stream_id, group in sorted(groups.items()):
        report = StreamRecovery(stream_id=stream_id, received_frames=len(group))
        try:
            _recover_stream(group, profile, report)
        except ValueError as exc:
            report.error = str(exc)
        results.append(report)
    return results
