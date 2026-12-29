"""Local sender and receiver for packetized, interleaved messages."""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from infrastructure.config import (
    get_workflow_angles_generation_mode,
    get_workflow_angles_max_output,
    get_workflow_context_sampler,
    get_workflow_encoding_secret,
    get_workflow_payload_transform,
)
from workflows.errors import DecodeUnexpectedError
from workflows.pipelines.gen_angles import GenAnglesPipeline
from workflows.pipelines.stego_comment_tree import (
    append_comment_to_tree_with_flag,
    author_matches,
    build_pre_sender_post_all,
    planned_parent_id,
)
from workflows.pipelines.stego_multiframe import parent_for_stream_bits
from workflows.utils.angle_artifact import assert_single_sampler_lane
from workflows.utils.stego_codec import (
    augment_post_with_recoverable_selection_bits,
    flatten_nested_angles,
    observed_comment_selection_index,
    protect_payload,
    recoverable_frame_bit_candidates_from_observations,
    selection_channel_capacity_report,
    unprotect_payload,
)
from workflows.utils.text_utils import flatten_comments
from workflows.utils.transport_codec import (
    PROTOCOL,
    Packet,
    StreamRecovery,
    TransportProfile,
    encode_packets,
    packet_bits,
    read_packet,
    recover_streams,
)

Post = dict[str, Any]
Encode = Callable[..., dict[str, Any]]
Decode = Callable[..., int | None]


class SendOptions(BaseModel):
    """Limits on accepted replies per post per stream and on generation attempts."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    max_frames_per_post: int = Field(default=1, ge=1)
    placements: int = Field(default=1, ge=1)
    max_retries: int = Field(default=0, ge=0)
    ranked_validation: bool = False
    reject_source_overlap: bool = False
    compress: bool = False
    repair_attempts_per_byte: int = Field(default=0, ge=0)
    repair_margin_bytes: int = Field(default=0, ge=0)


DEFAULT_SEND_OPTIONS = SendOptions()


class Carrier(BaseModel):
    """A public post and its shared context before this sender's replies."""

    post_index: int
    post_id: str
    context: Post
    capacity: int


class Observation(BaseModel):
    """A receiver's interpretation of one public reply, before message assembly."""

    post_id: str
    comment_id: str
    packet: Packet | None = None
    error: str | None = None


def _check_sampler(posts: list[Post], profile: TransportProfile) -> None:
    sampler = assert_single_sampler_lane(posts)
    active = get_workflow_context_sampler()
    if profile.context_topic_bits is None:
        if active != "post_level_v1" or sampler == "context_weighted_v2":
            raise ValueError("This profile requires frozen post-level angle lists")
        return
    if active != "context_weighted_v2" or sampler not in (None, "context_weighted_v2"):
        raise ValueError(
            "Contextual profiles require context_weighted_v2 without post-level artifacts"
        )
    if get_workflow_angles_generation_mode() != "extractive_zero_kld":
        raise ValueError("Contextual packet recovery requires deterministic extractive angles")
    if get_workflow_angles_max_output() < 1 << profile.context_topic_bits:
        raise ValueError("The configured angle limit is below the contextual profile size")


def transport_capacity(post: Post, profile: TransportProfile) -> int:
    """Reserve a fixed topic width before selecting a parent so roster ranks stay public."""
    report = selection_channel_capacity_report(post)
    if profile.context_topic_bits:
        return report["comment_recoverable_bits"] + profile.context_topic_bits
    return report["recoverable_capacity_bits"] if report["tangent_choices"] else 0


class _ContextTopics:
    """Rebuild the same deterministic topic list from a public parent on both sides."""

    def __init__(self, bits: int | None) -> None:
        self.size = 1 << bits if bits else 0
        self.generator = GenAnglesPipeline() if bits else None

    def for_parent(self, carrier: Carrier, parent: str | None) -> Post | None:
        if self.generator is None:
            return carrier.context
        result = self.generator.preview_post(carrier.context, selected_parent_id=parent)
        angles = flatten_nested_angles(result["post"])
        if len(angles) < self.size:
            return None
        return {**carrier.context, "angles": angles[: self.size], "options_count": self.size}


def _identified_posts(posts: list[Post]) -> Iterator[tuple[str, Post]]:
    ids: set[str] = set()
    for post in posts:
        key = str(post.get("id") or "").strip()
        if not key or key in ids:
            raise ValueError("Transport requires distinct, nonempty post IDs")
        ids.add(key)
        yield key, post


def _carriers(posts: list[Post], sender: str, profile: TransportProfile) -> list[Carrier]:
    if not sender.strip():
        raise ValueError("A sender identity is required")
    _check_sampler(posts, profile)
    carriers: list[Carrier] = []
    for i, (key, post) in enumerate(_identified_posts(posts)):
        context = build_pre_sender_post_all(post, sender)
        capacity = transport_capacity(context, profile)
        if capacity >= profile.frame_width:
            carriers.append(Carrier(post_index=i, post_id=key, context=context, capacity=capacity))
    return sorted(carriers, key=lambda p: p.post_id) if profile.addressing == "roster" else carriers


def build_post_roster(posts: list[Post], sender: str, profile: TransportProfile) -> list[str]:
    """Freeze the public, eligible IDs before any source posts disappear."""
    if profile.addressing != "roster":
        raise ValueError("Inline addressing does not use a post roster")
    return [carrier.post_id for carrier in _carriers(posts, sender, profile)]


def _roster_ranks(ids: list[str] | None, profile: TransportProfile) -> dict[str, int] | None:
    if ids is None:
        return None
    if profile.addressing != "roster":
        raise ValueError("Inline addressing does not use a post roster")
    if not ids or any(not key or key.strip() != key for key in ids) or len(set(ids)) != len(ids):
        raise ValueError("A post roster needs distinct, nonempty post IDs")
    return {key: rank for rank, key in enumerate(sorted(ids))}


def _prepare(
    messages: dict[int, str], profile: TransportProfile, options: SendOptions, count: int
) -> list[Packet]:
    if not messages:
        raise ValueError("At least one message is required")
    if options.repair_attempts_per_byte and profile.addressing != "roster":
        raise ValueError("Targeted repair requires fixed roster slots")
    if options.repair_margin_bytes and not options.repair_attempts_per_byte:
        raise ValueError("Repair margin requires repair_attempts_per_byte > 0")
    if options.repair_margin_bytes > profile.parity_bytes:
        raise ValueError("Repair margin cannot exceed parity_bytes")
    limit = options.max_frames_per_post
    if profile.addressing == "roster":
        if limit < profile.slots or options.placements != 1:
            raise ValueError("Roster mode needs all per-post slots and a single placement")
        limit = profile.slots
    transform = get_workflow_payload_transform()
    packets: list[Packet] = []
    for stream_id, payload in messages.items():
        protected = protect_payload(payload, transform, get_workflow_encoding_secret())
        packets.extend(
            encode_packets(
                protected,
                stream_id,
                profile,
                transform,
                stream_count=len(messages),
                compress=options.compress,
                max_frames=count * limit,
            )
        )
    return sorted(packets, key=lambda p: (p.sequence, p.stream_id))


def _placements(
    packet: Packet,
    carriers: list[Carrier],
    profile: TransportProfile,
    options: SendOptions,
    used: Counter[tuple[int, str]],
) -> Iterator[Carrier]:
    if profile.addressing == "roster":
        yield carriers[packet.sequence // profile.slots]
        return
    attempts = 0
    for offset in range(len(carriers)):
        current = carriers[(packet.sequence + offset) % len(carriers)]
        if used[(packet.stream_id, current.post_id)] >= options.max_frames_per_post:
            continue
        yield current
        attempts += 1
        if attempts >= options.placements:
            return


def _generate(
    encode: Encode,
    packet: Packet,
    carrier: Carrier,
    profile: TransportProfile,
    options: SendOptions,
    topics: _ContextTopics,
) -> dict[str, Any]:
    bits = packet_bits(packet, profile, carrier.post_id, carrier.capacity)
    post = carrier.context
    if profile.context_topic_bits:
        parent = parent_for_stream_bits(post, bits[: -profile.context_topic_bits])
        context = topics.for_parent(carrier, parent)
        if context is None:
            return {
                "post_id": carrier.post_id,
                "parent_id": parent,
                "capacity": carrier.capacity,
                "error": "insufficient_context_angles",
                "retry_count": 0,
                "body": None,
            }
        post = context
    plan = augment_post_with_recoverable_selection_bits(bits, post)
    flags = {"ranked_validation": True} if options.ranked_validation else {}
    if options.reject_source_overlap:
        flags["reject_source_overlap"] = True
    result = encode(
        bits=plan["fullEncodedBits"], post=post, max_retries=options.max_retries, **flags
    )
    text = result.get("stego_text")
    accepted = bool(result.get("succeeded") and isinstance(text, str) and text.strip())
    return {
        "post_id": carrier.post_id,
        "capacity": carrier.capacity,
        "parent_id": planned_parent_id(plan),
        "retry_count": result.get("retry_count", 0),
        "error": None if accepted else result.get("error") or "invalid_reply",
        "body": text if accepted else None,
    }


def _insert(post: Post, attempt: dict[str, Any], sender: str) -> str:
    comment = {
        "id": uuid4().hex,
        "author": sender,
        "body": attempt["body"],
        "created_utc": int(time.time()),
        "parent_id": attempt["parent_id"],
        "replies": [],
    }
    updated, inserted = append_comment_to_tree_with_flag(
        post.get("comments") or [], comment, attempt["parent_id"]
    )
    if not inserted:
        raise ValueError("Selected parent is missing from the outgoing post")
    post["comments"] = updated
    return str(comment["id"])


PlannedSlot = tuple[Packet, dict[str, Any]]
Attempt = Callable[[Packet, Carrier, list[dict[str, Any]]], str | None]


def _missing_parts(
    slots: list[PlannedSlot], profile: TransportProfile, start: int
) -> list[list[PlannedSlot]]:
    """Prefer a nearly complete byte, breaking ties in logical codeword order."""
    gaps = []
    for logical in range(start, start + profile.block_bytes):
        first = profile.wire_byte(logical) * profile.parts
        absent = [s for s in slots[first : first + profile.parts] if s[1]["comment_id"] is None]
        if absent:
            gaps.append(absent)
    return sorted(gaps, key=len)


def _repair_block(
    gaps: list[list[PlannedSlot]],
    carriers: list[Carrier],
    profile: TransportProfile,
    attempts_per_byte: int,
    attempt: Attempt,
    margin_bytes: int = 0,
) -> int:
    """The budget is fixed by the initial deficit. Never duplicate a successful placement."""
    allowed_erasures = max(0, profile.parity_bytes - margin_bytes)
    deficit = len(gaps) - allowed_erasures
    if deficit <= 0:
        return 0
    limit = deficit * attempts_per_byte
    tries = 0
    for missing in gaps:
        if deficit <= 0 or len(missing) > limit - tries:
            break
        for packet, frame in missing:
            carrier = carriers[packet.sequence // profile.slots]
            tries += 1
            frame["comment_id"] = attempt(packet, carrier, frame["attempts"])
            if frame["comment_id"] is None:
                break
        else:
            deficit -= 1
    return tries


def _repair_roster(
    plan: Iterator[PlannedSlot],
    carriers: list[Carrier],
    profile: TransportProfile,
    attempts_per_byte: int,
    attempt: Attempt,
    margin_bytes: int = 0,
) -> int:
    streams: dict[int, list[PlannedSlot]] = defaultdict(list)
    for packet, frame in plan:
        streams[packet.stream_id].append((packet, frame))
    tries = 0
    for slots in streams.values():
        for start in range(0, len(slots) // profile.parts, profile.block_bytes):
            gaps = _missing_parts(slots, profile, start)
            tries += _repair_block(
                gaps, carriers, profile, attempts_per_byte, attempt, margin_bytes
            )
    return tries


def send_messages(
    encode: Encode,
    messages: dict[int, str],
    posts: list[Post],
    sender: str,
    profile: TransportProfile,
    options: SendOptions,
) -> dict[str, Any]:
    """Attempt every packet. Failed generation consumes no public reply slot."""
    carriers = _carriers(posts, sender, profile)
    packets = _prepare(messages, profile, options, len(carriers))
    topics = _ContextTopics(profile.context_topic_bits)
    output = [dict(post) for post in posts]
    used: Counter[tuple[int, str]] = Counter()
    frames: list[dict[str, Any]] = []

    def attempt(packet: Packet, carrier: Carrier, attempts: list[dict[str, Any]]) -> str | None:
        result = _generate(encode, packet, carrier, profile, options, topics)
        attempts.append({k: v for k, v in result.items() if k != "body"})
        if result["error"] is not None:
            return None
        return _insert(output[carrier.post_index], result, sender)

    for packet in packets:
        attempts: list[dict[str, Any]] = []
        comment_id = None
        for carrier in _placements(packet, carriers, profile, options, used):
            comment_id = attempt(packet, carrier, attempts)
            if comment_id is not None:
                used[(packet.stream_id, carrier.post_id)] += 1
                break
        frames.append(
            {
                "stream_id": packet.stream_id,
                "sequence": packet.sequence,
                "attempts": attempts,
                "comment_id": comment_id,
            }
        )
    limit = options.repair_attempts_per_byte
    repair = None
    if limit:
        before = sender_erasure_budget(frames, profile)
        tries = _repair_roster(
            zip(packets, frames, strict=True),
            carriers,
            profile,
            limit,
            attempt,
            options.repair_margin_bytes,
        )
        repair = {
            "before": before,
            "attempts": tries,
            "accepted": sum(len(f["attempts"]) > 1 and f["comment_id"] is not None for f in frames),
        }
    result = _send_result(output, sender, profile, frames, len(carriers))
    if repair is not None:
        result["repair"] = repair
    result["compression_requested"] = options.compress
    return result


def _block_margins(profile: TransportProfile, count: int, missing: set[int]) -> list[int]:
    """Return remaining byte erasures per codeword in logical order, including padding."""
    if count % (profile.block_frames * profile.interleave_depth):
        raise ValueError("Incomplete planned group of codewords")
    if not missing:
        return [profile.parity_bytes] * (count // profile.block_frames)
    return [
        profile.parity_bytes
        - sum(profile.wire_byte(i) in missing for i in range(start, start + profile.block_bytes))
        for start in range(0, count // profile.parts, profile.block_bytes)
    ]


def _stream_budget(
    stream: int, count: int, profile: TransportProfile, missing: set[int]
) -> dict[str, Any]:
    margins = _block_margins(profile, count, missing)
    return {
        "stream_id": stream,
        "missing_bytes": len(missing),
        "block_margins": margins,
        "within_budget": min(margins) >= 0,
    }


def sender_erasure_budget(
    frames: list[dict[str, Any]], profile: TransportProfile
) -> dict[str, Any]:
    """Audit the private plan before reception. A nonnegative margin still requires correct reads."""
    counts: Counter[int] = Counter()
    missing: dict[int, set[int]] = {}
    for frame in frames:
        stream = frame["stream_id"]
        if frame["sequence"] != counts[stream]:
            raise ValueError("Expected a complete, ordered sender plan for each stream")
        counts[stream] += 1
        if frame["comment_id"] is None:
            missing.setdefault(stream, set()).add(frame["sequence"] // profile.parts)
    streams = [
        _stream_budget(stream, count, profile, missing.get(stream, set()))
        for stream, count in sorted(counts.items())
    ]
    return {
        "within_budget": bool(streams) and all(s["within_budget"] for s in streams),
        "streams": streams,
    }


def _send_result(
    posts: list[Post],
    sender: str,
    profile: TransportProfile,
    frames: list[dict[str, Any]],
    eligible: int,
) -> dict[str, Any]:
    emitted = sum(frame["comment_id"] is not None for frame in frames)
    return {
        "protocol": PROTOCOL,
        "profile": profile.model_dump(),
        "succeeded": emitted == len(frames),
        "sender_user_id": sender,
        "eligible_posts": eligible,
        "message_count": len({frame["stream_id"] for frame in frames}),
        "planned_frames": len(frames),
        "emitted_frames": emitted,
        "generation_failures": len(frames) - emitted,
        "erasure_budget": sender_erasure_budget(frames, profile),
        "frames": frames,
        "posts": posts,
    }


@dataclass(slots=True)
class _Reply:
    carrier: Carrier
    rank: int
    comment: Post
    angles: list[Post] | None


def _observe(decode: Decode, reply: _Reply, profile: TransportProfile) -> Observation:
    carrier, comment, angles = reply.carrier, reply.comment, reply.angles
    observation = Observation(post_id=carrier.post_id, comment_id=str(comment.get("id") or ""))
    if angles is None:
        observation.error = "invalid_selection"
        return observation
    text = comment.get("body")
    if not isinstance(text, str) or not text.strip() or text.strip() in {"[deleted]", "[removed]"}:
        observation.error = "missing_body"
        return observation
    if not angles:
        observation.error = "insufficient_context_angles"
        return observation
    try:
        index = decode(stego_text=text, angles=angles)
    except DecodeUnexpectedError:
        observation.error = "decoder_error"
        return observation
    if index is None:
        observation.error = "angle_decode_failed"
        return observation
    candidates = recoverable_frame_bit_candidates_from_observations(
        post=carrier.context,
        parent_id=comment.get("parent_id"),
        decoded_angle_index=index,
        n_angles=len(angles),
    )
    if candidates:
        observation.packet = read_packet(
            candidates[0], profile, carrier.post_id, post_rank=reply.rank
        )
    if observation.packet is None:
        observation.error = "invalid_packet" if candidates else "invalid_selection"
    return observation


def _reception_inputs(
    posts: list[Post],
    sender: str,
    profile: TransportProfile,
    post_roster: list[str] | None,
    source_posts: list[Post] | None,
) -> Iterator[tuple[Carrier, int, Post]]:
    """Keep the original address space even if entire posts have disappeared."""
    ranks = _roster_ranks(post_roster, profile)
    sources = source_posts if source_posts is not None else posts
    if ranks is not None:
        sources = [post for post in sources if str(post.get("id") or "").strip() in ranks]
    feed = dict(_identified_posts(posts)) if source_posts is not None else None
    for i, carrier in enumerate(_carriers(sources, sender, profile)):
        live = sources[carrier.post_index] if feed is None else feed.get(carrier.post_id)
        if live is not None:
            rank = i if ranks is None else ranks[carrier.post_id]
            yield carrier, rank, live


def _replies(
    posts: list[Post],
    sender: str,
    profile: TransportProfile,
    post_roster: list[str] | None,
    source_posts: list[Post] | None,
) -> Iterator[_Reply]:
    topics = _ContextTopics(profile.context_topic_bits)
    for carrier, rank, live in _reception_inputs(posts, sender, profile, post_roster, source_posts):
        angles = flatten_nested_angles(carrier.context)
        comments = flatten_comments(live.get("comments"))
        for comment in comments:
            if not author_matches(comment, sender):
                continue
            if profile.context_topic_bits:
                parent = comment.get("parent_id")
                if observed_comment_selection_index(carrier.context, parent) is None:
                    yield _Reply(carrier, rank, comment, None)
                    continue
                context = topics.for_parent(carrier, parent)
                angles = flatten_nested_angles(context) if context else []
            yield _Reply(carrier, rank, comment, angles)


def observe_messages(
    decode: Decode,
    posts: list[Post],
    sender: str,
    profile: TransportProfile,
    *,
    post_roster: list[str] | None = None,
    source_posts: list[Post] | None = None,
) -> list[Observation]:
    """Classify all live replies strictly, optionally using original public contexts."""
    strict = partial(decode, strict_mode=True)
    replies = _replies(posts, sender, profile, post_roster, source_posts)
    return [_observe(strict, reply, profile) for reply in replies]


def receive_semantic_first(
    first_ranked_index: Decode,
    decode: Decode,
    posts: list[Post],
    sender: str,
    profile: TransportProfile,
    *,
    payload_transform: str | None = None,
    post_roster: list[str] | None = None,
    source_posts: list[Post] | None = None,
) -> dict[str, Any]:
    """Try local ranking, then rejected packets, then strict classification of the rest."""
    replies = list(_replies(posts, sender, profile, post_roster, source_posts))
    observed = [_observe(first_ranked_index, reply, profile) for reply in replies]
    rejected: list[int] = []
    accepted: list[int] = []
    for i, row in enumerate(observed):
        if not replies[i].angles or row.error == "missing_body":
            continue
        (rejected if row.error else accepted).append(i)
    strict = partial(decode, strict_mode=True)
    result = assemble_messages(observed, profile, payload_transform)
    stage, calls = "ranked", 0
    for name, indices in (("retry_rejected", rejected), ("strict", accepted)):
        if result["succeeded"]:
            break
        if not indices:
            continue
        for i in indices:
            observed[i] = _observe(strict, replies[i], profile)
        calls += len(indices)
        stage = "strict" if calls == len(rejected) + len(accepted) else name
        result = assemble_messages(observed, profile, payload_transform)
    result["classification"] = {
        "stage": stage,
        "ranked": len(rejected) + len(accepted),
        "initially_rejected": len(rejected),
        "strict": calls,
    }
    return result


def _message(report: StreamRecovery, transform: str) -> dict[str, Any]:
    result = report.model_dump(exclude={"protected_payload"})
    if not report.compressed:
        result.pop("compressed")
    if report.announced_count == 1:
        result.pop("announced_count")
    payload = None
    if report.protected_payload is not None:
        if report.transform == transform:
            payload = unprotect_payload(
                report.protected_payload, transform, get_workflow_encoding_secret()
            )
        if payload is None:
            result["error"] = "payload_transform_failed"
    return {**result, "payload": payload, "succeeded": payload is not None}


def assemble_messages(
    observations: list[Observation], profile: TransportProfile, payload_transform: str | None = None
) -> dict[str, Any]:
    """Reassemble previously observed replies, including loss experiments without further LLM calls."""
    packets = [row.packet for row in observations if row.packet is not None]
    transform = payload_transform or get_workflow_payload_transform()
    messages = [_message(report, transform) for report in recover_streams(packets, profile)]
    announced = max((row.get("announced_count", 1) for row in messages), default=1)
    missing = max(0, announced - len(messages))
    return {
        "protocol": PROTOCOL,
        "succeeded": not missing and all(row["succeeded"] for row in messages),
        **({"unseen_streams": missing} if announced > 1 else {}),
        "messages": messages,
        "observed_replies": len(observations),
        "valid_packets": len(packets),
        "rejections": dict(Counter(row.error for row in observations if row.error)),
    }
