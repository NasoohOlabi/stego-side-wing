"""Pure planning helpers for multi-frame stego payloads."""

from collections.abc import Callable
from typing import Any

from workflows.pipelines.stego_comment_tree import planned_parent_id
from workflows.utils.angle_artifact import assert_single_sampler_lane
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.stego_codec import (
    MULTI_FRAME_TEXT_PREFIX,
    augment_post_with_recoverable_selection_bits,
    build_multi_frame_stream,
    comment_selection_index,
    encode_elias_gamma,
    selection_channel_capacity_report,
)


def multi_frame_slots(
    posts: list[dict[str, Any]], max_frames_per_post: int
) -> list[dict[str, Any]]:
    if max_frames_per_post <= 0:
        return []
    slots: list[dict[str, Any]] = []
    for post_index, post in enumerate(posts):
        capacity_report = selection_channel_capacity_report(post)
        capacity = int(capacity_report["recoverable_capacity_bits"])
        if capacity > 0:
            slots.extend(
                {
                    "post": post,
                    "post_index": post_index,
                    "capacity": capacity,
                    "capacity_report": capacity_report,
                }
                for _ in range(max_frames_per_post)
            )
    return slots


def planned_frame(
    slot: dict[str, Any], frame_index: int, stream_bits: str, cursor: int
) -> dict[str, Any]:
    post = slot["post"]
    capacity = slot["capacity"]
    frame_end = min(cursor + capacity, len(stream_bits))
    augmentation = augment_post_with_recoverable_selection_bits(stream_bits[cursor:frame_end], post)
    parent_id = planned_parent_id(augmentation)
    return {
        "post_index": slot["post_index"],
        "frame_index": frame_index,
        "frame_bits": stream_bits[cursor:frame_end],
        "bit_start": cursor,
        "bit_end": frame_end,
        "capacity": capacity,
        "capacity_report": slot["capacity_report"],
        "bits_used": frame_end - cursor,
        "padding_bits": max(0, capacity - (frame_end - cursor)),
        "post_id": post.get("id"),
        "parent_id": parent_id,
        "comment_selection_index": comment_selection_index(post, parent_id),
        "selected_angle_index": augmentation.get("angleEmbedding", {})
        .get("selectedAngle", {})
        .get("idx"),
        "selection_bits": {
            "comment_bits": augmentation.get("commentBits", ""),
            "angle_bits": augmentation.get("angleBits", ""),
        },
        "embedding_plan": augmentation,
    }


def _frame_stream(prepared: dict[str, Any], count: int) -> dict[str, Any]:
    dictionary = prepared.get("compression", {}).get("method") == "dictionary"
    return build_multi_frame_stream(
        prepared["payload_bits"],
        count,
        dictionary_text=prepared["protected_payload"] if dictionary else None,
    )


def plan_payload_frames(
    payload: str, prepared: dict[str, Any], posts: list[dict[str, Any]], max_frames_per_post: int
) -> dict[str, Any]:
    assert_single_sampler_lane(posts)
    payload_bits = prepared["payload_bits"]
    slots = multi_frame_slots(posts, max_frames_per_post)
    available_capacity = sum(int(slot["capacity"]) for slot in slots)
    # Only the gamma-coded count changes size. Avoid checksumming every prefix.
    template = _frame_stream(prepared, 1)
    fixed_size = len(template["stream_bits"]) - len(encode_elias_gamma(1))
    capacity = 0
    count = 0
    for count, slot in enumerate(slots, start=1):
        capacity += int(slot["capacity"])
        if capacity >= fixed_size + len(encode_elias_gamma(count)):
            break
    else:
        return {
            "succeeded": False,
            "payload": payload,
            "message_id": stable_hash(prepared["protected_payload"]),
            "frame_count": 0,
            "posts_used": 0,
            "frames": [],
            "prepared_payload": prepared,
            "remaining_bits": payload_bits,
            "available_capacity_bits": available_capacity,
            "required_capacity_bits": fixed_size + len(encode_elias_gamma(max(1, count))),
            "error": "Insufficient multi-frame capacity for compact payload stream",
        }
    stream = template if count == 1 else _frame_stream(prepared, count)
    cursor = 0
    frames = []
    for index, slot in enumerate(slots[:count]):
        frames.append(planned_frame(slot, index, stream["stream_bits"], cursor))
        cursor += int(slot["capacity"])
    return {
        "succeeded": True,
        "payload": payload,
        "message_id": stable_hash(prepared["protected_payload"]),
        "frame_count": len(frames),
        "posts_used": len({frame["post_id"] for frame in frames}),
        "frames": frames,
        "recovery_meta": {
            "payload_transform": prepared["payload_transform"],
            "protocol": stream["protocol"],
            "ordering_source": "sender_frame_order",
            "stream_bit_length": len(stream["stream_bits"]),
            "control_bit_length": len(stream["control_bits"]),
            "payload_bit_length": len(payload_bits),
            "integrity_bit_length": len(stream["integrity_bits"]),
            "protocol_overhead_bits": len(stream["stream_bits"]) - len(payload_bits),
            "available_capacity_bits": available_capacity,
        },
        "prepared_payload": prepared,
        "remaining_bits": "",
        "error": None,
    }


ContextPostResolver = Callable[[dict[str, Any], str | None], dict[str, Any]]


def parent_for_stream_bits(post: dict[str, Any], bits: str) -> str | None:
    """Resolve the parent channel before a parent-conditioned tangent DB exists."""
    probe = dict(post)
    if not probe.get("angles"):
        probe["angles"] = [{"tangent": "capacity probe"}]
    augmentation = augment_post_with_recoverable_selection_bits(bits, probe)
    return planned_parent_id(augmentation)


class _ContextualChannels:
    """Cache per-parent capacities while testing the header's candidate frame counts."""

    def __init__(
        self, posts: list[dict[str, Any]], limit: int, resolver: ContextPostResolver
    ) -> None:
        self.posts = posts
        self.resolver = resolver
        self.indices = [i for i in range(len(posts)) for _ in range(max(0, limit))]
        self.widths = [
            selection_channel_capacity_report(post)["comment_recoverable_bits"] for post in posts
        ]
        self.resolved: dict[tuple[int, str], dict[str, Any]] = {}
        self.empty_prefix: dict[int, int] = {}

    def channel(self, index: int, bits: str, offset: int) -> dict[str, Any]:
        post_index = self.indices[index]
        width = self.widths[post_index]
        parent_bits = bits[offset : offset + width].ljust(width, "0")
        key = (post_index, parent_bits)
        if key not in self.resolved:
            post = self.posts[post_index]
            parent = parent_for_stream_bits(post, parent_bits)
            context = self.resolver(post, parent)
            report = selection_channel_capacity_report(context)
            self.resolved[key] = {
                "post_index": post_index,
                "post": context,
                "capacity": report["recoverable_capacity_bits"],
                "capacity_report": report,
            }
        return self.resolved[key]

    def count(self, prepared: dict[str, Any]) -> int | None:
        # The count changes both the header bits and the selected parents. The
        # first feasible count need not be found by a binary search.
        template = _frame_stream(prepared, 1)
        fixed = template["control_bits"][: len(MULTI_FRAME_TEXT_PREFIX)]
        tail = template["stream_bits"][len(fixed) + len(encode_elias_gamma(1)) :]
        lookahead = tail[: max(self.widths, default=0)]
        reached: dict[tuple[int, int], tuple[int, int]] = {}
        for count in range(1, len(self.indices) + 1):
            prefix = fixed + encode_elias_gamma(count)
            state = self._after_prefix(prefix, lookahead, count)
            if state is None:
                continue
            # At the same next slot and bit offset into the fixed tail, all
            # later decisions are identical. Extend this path only as needed.
            index, offset = reached.get(state, state)
            while index < count and offset < len(tail):
                offset += self.channel(index, tail, offset)["capacity"]
                index += 1
            if offset >= len(tail):
                return count
            reached[state] = (index, offset)
        return None

    def _after_prefix(self, prefix: str, lookahead: str, count: int) -> tuple[int, int] | None:
        bits = prefix + lookahead
        offset = 0
        start = 0
        while (index := self.empty_prefix.get(start, start)) < count:
            capacity = self.channel(index, bits, offset)["capacity"]
            if not capacity and not self.widths[self.indices[index]]:
                # With no parent bits, zero capacity is independent of the count.
                self.empty_prefix[start] = index + 1
                continue
            start = index + 1
            offset += capacity
            if offset >= len(prefix):
                return index + 1, offset - len(prefix)
        return None

    def frames(self, bits: str, count: int) -> tuple[list[dict[str, Any]], int]:
        frames: list[dict[str, Any]] = []
        cursor = 0
        for index in range(count):
            slot = self.channel(index, bits, cursor)
            post = slot["post"]
            frame = planned_frame(slot, index, bits, cursor)
            report = slot["capacity_report"]
            frame["parent_recoverable_width"] = self.widths[slot["post_index"]]
            frame["tangent_recoverable_width"] = report["tangent_recoverable_bits"]
            frame["context_dictionary_id"] = post.get("angle_artifact", {}).get("dictionary_id")
            frame["tangent_hash"] = post.get("angle_artifact", {}).get("tangent_hash")
            frame["_context_post"] = post
            frames.append(frame)
            cursor += slot["capacity"]
        return frames, cursor


def plan_payload_frames_contextual(
    payload: str,
    prepared: dict[str, Any],
    posts: list[dict[str, Any]],
    max_frames_per_post: int,
    resolver: ContextPostResolver,
) -> dict[str, Any]:
    """Plan frames in two stages: parent bits first, then verified tangent width."""
    assert_single_sampler_lane(posts)
    channels = _ContextualChannels(posts, max_frames_per_post, resolver)
    payload_bits = prepared["payload_bits"]
    count = channels.count(prepared) if channels.indices else None
    if count is None:
        return {
            "succeeded": False,
            "payload": payload,
            "message_id": stable_hash(prepared["protected_payload"]),
            "frame_count": 0,
            "frames": [],
            "prepared_payload": prepared,
            "remaining_bits": payload_bits,
            "error": "Insufficient parent-conditioned multi-frame capacity",
        }
    stream = _frame_stream(prepared, count)
    frames, available = channels.frames(stream["stream_bits"], count)
    return {
        "succeeded": True,
        "payload": payload,
        "message_id": stable_hash(prepared["protected_payload"]),
        "frame_count": len(frames),
        "posts_used": len({frame["post_id"] for frame in frames}),
        "frames": frames,
        "recovery_meta": {
            "payload_transform": prepared["payload_transform"],
            "protocol": stream["protocol"],
            "ordering_source": "sender_frame_order",
            "stream_bit_length": len(stream["stream_bits"]),
            "control_bit_length": len(stream["control_bits"]),
            "payload_bit_length": len(payload_bits),
            "integrity_bit_length": len(stream["integrity_bits"]),
            "protocol_overhead_bits": len(stream["stream_bits"]) - len(payload_bits),
            "available_capacity_bits": available,
            "sampler_version": "context_weighted_v2",
        },
        "prepared_payload": prepared,
        "remaining_bits": "",
        "error": None,
    }
