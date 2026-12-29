"""Offline transport checks with a deterministic visible tangent lookup."""

import os
import random
import string

import pytest

from workflows.pipelines.receiver import ReceiverPipeline
from workflows.pipelines.stego import StegoPipeline
from workflows.pipelines.stego_comment_tree import append_comment_to_tree_with_flag
from workflows.pipelines.stego_multiframe import plan_payload_frames_contextual
from workflows.pipelines.transport import SendOptions, build_post_roster
from workflows.utils.stego_codec import (
    augment_post_with_selection_bits,
    build_multi_frame_stream,
    observed_comment_selection_index,
)
from workflows.utils.text_utils import flatten_comments
from workflows.utils.transport_codec import TransportProfile


def _posts(count, prefix):
    return [
        {
            "id": f"{prefix}{i}",
            "comments": [
                {"id": f"c{i}x{j}", "author": "reader", "body": "Interesting.", "replies": []}
                for j in range(7)
            ],
            "angles": [
                {"source_quote": "Interesting.", "tangent": f"Topic {j}", "category": "test"}
                for j in range(8)
            ],
        }
        for i in range(count)
    ]


def _encode(bits, post, **kwargs):
    angle = augment_post_with_selection_bits(bits, post)["angleEmbedding"]["selectedAngle"]
    return {"succeeded": True, "stego_text": angle["tangent"], "angle_index": angle["idx"]}


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "post_level_v1")
    monkeypatch.setenv("WORKFLOW_PAYLOAD_TRANSFORM", "plain")
    sender = StegoPipeline.__new__(StegoPipeline)
    sender.encode_binary_selection_bits = _encode
    receiver = ReceiverPipeline()
    receiver.decode.decode = lambda stego_text, angles, **kw: next(
        i for i, angle in enumerate(angles) if angle["tangent"] == stego_text
    )
    return sender, receiver


def _receive(receiver, posts, refs):
    return receiver.run_multi_frame(
        posts, "sender", ordered_frame_refs=refs, payload_transform="plain"
    )


def _contextual_reference(bits, slots):
    """Direct count search. Three parent bits precede a variable number of topic bits."""
    for count in range(1, slots + 1):
        stream = build_multi_frame_stream(bits, count)["stream_bits"]
        cursor = 0
        expected = []
        for i in range(count):
            parent = int(stream[cursor : cursor + 3].ljust(3, "0"), 2)
            width = (i // 2 + parent) % 5
            expected.append((stream[cursor : cursor + 3 + width], width))
            cursor += 3 + width
        if cursor >= len(stream):
            return expected
    return []


@pytest.mark.parametrize("size", [1, 16, 63, 64, 126, 150, 240, 480, 1089])
def test_contextual_planning_matches_exhaustive_count_search(size):
    bits = "".join(random.Random(511 + size).choices("01", k=size))
    posts = _posts(70, "p")
    seen = set()

    def resolve(post, parent):
        key = (post["id"], parent)
        assert key not in seen
        seen.add(key)
        index = 0 if parent is None else int(parent.split("x")[-1]) + 1
        width = (int(post["id"][1:]) + index) % 5
        return {**post, "angles": [{"tangent": f"T{j}"} for j in range(1 << width)]}

    prepared = {"payload_bits": bits, "protected_payload": "text", "payload_transform": "plain"}
    result = plan_payload_frames_contextual("text", prepared, posts, 2, resolve)
    expected = _contextual_reference(bits, len(posts) * 2)
    assert result["succeeded"] == bool(expected)
    assert [(f["frame_bits"], f["tangent_recoverable_width"]) for f in result["frames"]] == expected


def test_contextual_zero_capacity_prefix_is_preserved():
    posts = [{"id": str(i), "comments": []} for i in range(1000)]
    calls = []

    def resolver(post, parent):
        calls.append(post["id"])
        count = 1 if int(post["id"]) < 900 else 8
        return {**post, "angles": [{"tangent": str(i)} for i in range(count)]}

    prepared = {"payload_bits": "101", "protected_payload": "x", "payload_transform": "plain"}
    plan = plan_payload_frames_contextual("x", prepared, posts, 1, resolver)
    assert plan["succeeded"] and plan["frame_count"] > 900
    assert len(calls) == len(set(calls)) == plan["frame_count"]
    assert all(f["frame_bits"] == "" for f in plan["frames"][:900])


def test_parent_conditioned_dictionary_full_roundtrip(transport, monkeypatch):
    sender, receiver = transport
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "context_weighted_v2")
    monkeypatch.setenv("WORKFLOW_ANGLES_GENERATION_MODE", "extractive_zero_kld")
    monkeypatch.setenv("WORKFLOW_TANGENT_DB_BUILDER", "legacy")
    sender.gen_angles_pipeline = receiver.gen_angles
    posts = _posts(40, "p")
    for post in posts:
        post["selftext"] = "We compared two approaches for the local train timetable."
        for i, c in enumerate(post["comments"]):
            c["body"] = f"I would prefer a train at {i + 6} pm on weekdays."
    out = sender.encode_payload_frames("message", posts)
    assert out["succeeded"]
    result = _receive(receiver, out["posts"][::-1], out["ordered_frame_refs"])
    assert result["succeeded"] and result["payload"] == "message"


def _contextual_feed(monkeypatch):
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "context_weighted_v2")
    monkeypatch.setenv("WORKFLOW_ANGLES_GENERATION_MODE", "extractive_zero_kld")
    monkeypatch.setenv("WORKFLOW_TANGENT_DB_BUILDER", "legacy")
    monkeypatch.setenv("WORKFLOW_CONTEXT_REPLY_CHAIN_ONLY", "false")
    monkeypatch.setenv("WORKFLOW_ANGLES_MAX_OUTPUT", "4")
    monkeypatch.setenv("WORKFLOW_NATURALNESS_GATE_ENABLED", "false")
    posts = _posts(32, "p")
    for i, post in enumerate(posts):
        post.pop("angles")
        post["title"] = f"How can we improve service for route {i}?"
        for j, c in enumerate(post["comments"]):
            c["parent_id"] = "t3_" + post["id"]
            if i:
                c["body"] = f"I take the train at {j + 6} pm on route {i} every Friday."
    profile = TransportProfile(
        data_bytes=12,
        parity_bytes=4,
        stream_bits=1,
        sequence_bits=0,
        fragment_bits=4,
        addressing="roster",
        context_topic_bits=2,
    )
    return posts, profile


def test_contextual_packets_rebuild_from_visible_parents_and_handle_short_lists(
    transport, monkeypatch
):
    sender, receiver = transport
    posts, profile = _contextual_feed(monkeypatch)
    sent = sender.encode_messages(["one", "two"], posts, profile=profile)
    assert sent["emitted_frames"] == 62
    assert sent["frames"][0]["attempts"][0]["error"] == "insufficient_context_angles"
    assert all("angles" not in p for p in sent["posts"])
    _sender_replies(sent["posts"])[0]["parent_id"] = "unknown"
    result = receiver.run_messages(sent["posts"][::-1], "sender", profile=profile)
    assert result["succeeded"] and result["rejections"] == {"invalid_selection": 1}
    assert [r["payload"] for r in result["messages"]] == ["one", "two"]


def test_contextual_packets_fail_closed_on_unshared_settings(transport, monkeypatch):
    sender, _ = transport
    posts, profile = _contextual_feed(monkeypatch)
    sender.encode_binary_selection_bits = lambda **kwargs: pytest.fail("unexpected generation")
    monkeypatch.setenv("WORKFLOW_ANGLES_GENERATION_MODE", "model")
    with pytest.raises(ValueError, match="deterministic"):
        sender.encode_messages(["one", "two"], posts, profile=profile)
    monkeypatch.setenv("WORKFLOW_ANGLES_GENERATION_MODE", "extractive_zero_kld")
    monkeypatch.setenv("WORKFLOW_ANGLES_MAX_OUTPUT", "2")
    with pytest.raises(ValueError, match="limit"):
        sender.encode_messages(["one", "two"], posts, profile=profile)
    posts[0]["angle_artifact"] = {"sampler_version": "stable_round_robin_v1"}
    with pytest.raises(ValueError, match="post-level"):
        sender.encode_messages(["one", "two"], posts, profile=profile)


def test_contextual_receiver_rebuilds_topics_from_source_when_live_feed_is_sparse(
    transport, monkeypatch
):
    sender, receiver = transport
    sources, profile = _contextual_feed(monkeypatch)
    sent = sender.encode_messages(["one", "two"], sources, profile=profile)
    feed = [{"id": post["id"], "comments": _sender_replies([post])} for post in sent["posts"]]
    assert not receiver.run_messages(feed, "sender", profile=profile)["succeeded"]
    result = receiver.run_messages(feed[::-1], "sender", profile=profile, source_posts=sources)
    assert result["succeeded"] and result["valid_packets"] == 62
    assert [r["payload"] for r in result["messages"]] == ["one", "two"]


@pytest.mark.parametrize("contextual", [False, True])
def test_dictionary_source_drift_cannot_release_another_message(transport, monkeypatch, contextual):
    sender, receiver = transport
    payload = "Meet me at the station at noon!"
    posts = _posts(24, "p")
    for post in posts:
        post["selftext"] = "A " * 200 + payload
        for i, comment in enumerate(post["comments"]):
            comment["body"] = f"I would prefer a train at {i + 6} pm on weekdays."
    if contextual:
        monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "context_weighted_v2")
        monkeypatch.setenv("WORKFLOW_ANGLES_GENERATION_MODE", "extractive_zero_kld")
        monkeypatch.setenv("WORKFLOW_TANGENT_DB_BUILDER", "legacy")
        sender.gen_angles_pipeline = receiver.gen_angles
    sent = sender.encode_payload_frames(payload, posts)
    assert sent["succeeded"] and sent["recovery_meta"]["protocol"] == "multi_frame_text_crc32_v3"
    refs = sent["ordered_frame_refs"]
    normal = _receive(receiver, sent["posts"][::-1], refs)
    assert normal["succeeded"] and normal["payload"] == payload
    assert normal["recovery_meta"]["integrity_bits"] == 64
    assert normal["recovery_meta"]["integrity_verified"]
    for replacement in ("dawn!", "dusk!", "ten!!"):
        feed = [
            {**post, "selftext": post["selftext"].replace("noon!", replacement)}
            for post in sent["posts"]
        ]
        result = _receive(receiver, feed, refs)
        assert not result["succeeded"] and result["payload"] is None
        if not contextual and replacement == "dawn!":
            assert "dictionary text integrity" in result["error"]


def test_older_pointer_message_is_readable_but_only_its_bits_are_checked(transport, monkeypatch):
    sender, receiver = transport
    payload = "Meet me at the station at noon!"
    posts = [{**post, "selftext": payload} for post in _posts(6, "p")]
    prepared = sender._prepare_multi_frame_payload_bits(payload, posts)
    assert prepared["compression"]["method"] == "dictionary"
    old = build_multi_frame_stream(prepared["payload_bits"], 1)["stream_bits"]
    monkeypatch.setattr(
        receiver,
        "_collect_multi_frame_frames",
        lambda *args: [{"post_id": "p0", "frame_candidates": [old]}],
    )
    result = _receive(receiver, posts, [])
    assert result["payload"] == payload
    assert result["recovery_meta"]["protocol"] == "multi_frame_crc32_v2"
    assert result["recovery_meta"]["integrity_status"] == "encoded_bits_only"
    assert result["recovery_meta"]["bitstream_integrity_verified"]
    assert not result["recovery_meta"]["integrity_verified"]


def test_parent_ids_with_underscores_do_not_alias_other_comments():
    comments = [
        {"id": "a_1", "replies": []},
        {"id": "b_1", "replies": [{"id": "1", "replies": []}]},
        {"id": "t1_2", "replies": []},
    ]
    post = {"id": "thread", "comments": comments}
    for key, index in (("a_1", 1), ("b_1", 2), ("1", 3), ("t1_1", 3), ("2", 4), ("t1_2", 4)):
        assert observed_comment_selection_index(post, key) == index
        reply = {"id": "new", "author": "sender"}
        updated, ok = append_comment_to_tree_with_flag(comments, reply, key)
        assert ok
        assert flatten_comments(updated)[index - 1]["replies"][-1] == reply
        assert len(flatten_comments(updated)) == 5
        assert len(flatten_comments(comments)) == 4
    assert observed_comment_selection_index(post, "unrelated_1") is None
    assert not append_comment_to_tree_with_flag(comments, {}, "unrelated_1")[1]


def test_reference_path_can_require_strict_graded_candidates(transport, monkeypatch):
    sender, receiver = transport
    requests = []
    checked = []
    decode = receiver.decode.decode

    def generate(**kwargs):
        requests.append(kwargs["ranked_validation"])
        return _encode(**kwargs)

    def classify(**kwargs):
        checked.append(kwargs["strict_mode"])
        return decode(**kwargs)

    monkeypatch.setattr(sender, "encode_binary_selection_bits", generate)
    monkeypatch.setattr(receiver.decode, "decode", classify)
    sent = sender.encode_payload_frames("payload", _posts(30, "p"), ranked_validation=True)
    got = receiver.run_multi_frame(
        sent["posts"],
        "sender",
        ordered_frame_refs=sent["ordered_frame_refs"],
        strict_decode=True,
    )
    assert got["payload"] == "payload"
    assert requests == checked == [True] * len(sent["frames"])


def test_reference_feed_rejects_ambiguous_post_or_reply_id(transport):
    sender, receiver = transport
    inputs = _posts(30, "p")
    with pytest.raises(ValueError, match="distinct"):
        sender.encode_payload_frames("payload", [*inputs, inputs[0]])
    sent = sender.encode_payload_frames("payload", inputs)
    feed = sent["posts"]
    refs = sent["ordered_frame_refs"]
    assert _receive(receiver, feed, refs)["succeeded"]
    assert not _receive(receiver, [*feed, feed[0]], refs)["succeeded"]
    same = {**feed[0], "comments": [*feed[0]["comments"], _sender_replies(feed)[0]]}
    result = _receive(receiver, [same, *feed[1:]], refs)
    assert not result["succeeded"] and result["recovery_meta"]["failed_frames"] == 1


def test_legacy_repeated_sends_on_same_posts_have_distinct_ids(transport):
    sender, receiver = transport
    first = sender.encode_payload_frames("first", _posts(35, "p"))
    second = sender.encode_payload_frames("second", first["posts"])
    refs = [row["ordered_frame_refs"] for row in (first, second)]
    assert {r["comment_id"] for r in refs[0]}.isdisjoint(r["comment_id"] for r in refs[1])
    assert _receive(receiver, second["posts"], refs[0])["payload"] == "first"
    assert _receive(receiver, second["posts"], refs[1])["payload"] == "second"


def _narrow_profile():
    return TransportProfile(
        stream_bits=1,
        sequence_bits=1,
        fragment_bits=4,
        addressing="roster",
        data_bytes=24,
        parity_bytes=8,
    )


def _sender_replies(posts):
    return [
        row
        for post in posts
        for row in flatten_comments(post["comments"])
        if row.get("author") == "sender"
    ]


def test_automatic_overlap_no_reference_list_or_platform_ids(transport):
    sender, receiver = transport
    original = _posts(32, "p")
    messages = {0: "first", 1: "مرحباً"}
    sent = sender.encode_messages(
        list(messages.values()),
        original,
        profile=_narrow_profile(),
        options=SendOptions(max_frames_per_post=2),
    )
    assert sent["emitted_frames"] == sent["planned_frames"] == 128
    assert not _sender_replies(original)
    feed = sent["posts"]
    assert all(len(_sender_replies([p])) == 4 for p in feed)
    for comment in _sender_replies(feed):
        comment.pop("id")
        comment.pop("created_utc")
    random.Random(21).shuffle(feed)
    for post in feed[:8]:
        for comment in _sender_replies([post]):
            comment["body"] = "[deleted]"
    result = receiver.run_messages(feed, "sender", profile=_narrow_profile())
    assert result["succeeded"]
    assert result["rejections"] == {"missing_body": 32}
    assert {m["stream_id"]: m["payload"] for m in result["messages"]} == messages
    assert all(m["erased_bytes"] == 8 for m in result["messages"])


def test_frozen_post_ids_preserve_slots_after_entire_posts_disappear(transport):
    sender, receiver = transport
    profile = _narrow_profile()
    original = _posts(32, "p")
    roster = build_post_roster(original, "sender", profile)
    sent = sender.encode_messages(
        ["one", "two"], original, profile=profile, options=SendOptions(max_frames_per_post=2)
    )
    lost = set(roster[::4])
    feed = [post for post in reversed(sent["posts"]) if post["id"] not in lost]
    assert not receiver.run_messages(feed, "sender", profile=profile)["succeeded"]
    other = _posts(1, "other")
    other[0]["comments"][0]["author"] = "sender"
    result = receiver.run_messages(
        feed + other, "sender", profile=profile, post_roster=roster[::-1]
    )
    assert result["succeeded"] and result["observed_replies"] == 96
    assert [m["payload"] for m in result["messages"]] == ["one", "two"]
    assert all(m["erased_bytes"] == 8 for m in result["messages"])
    assert not receiver.run_messages(feed[1:], "sender", profile=profile, post_roster=roster)[
        "succeeded"
    ]
    for bad in ([], [*roster, ""], [*roster, roster[0]]):
        with pytest.raises(ValueError, match="distinct"):
            receiver.run_messages(feed, "sender", profile=profile, post_roster=bad)
    with pytest.raises(ValueError, match="Inline"):
        receiver.run_messages(feed, "sender", post_roster=roster)


def test_source_snapshots_preserve_original_parent_order_but_never_supply_replies(transport):
    sender, receiver = transport
    sources, profile = _posts(32, "p"), _narrow_profile()
    sent = sender.encode_messages(
        ["one", "two"], sources, profile=profile, options=SendOptions(max_frames_per_post=2)
    )
    feed = [
        {**post, "comments": [{"id": "later", "author": "other"}, *post["comments"]]}
        for post in sent["posts"][8:]
    ]
    roster = build_post_roster(sources, "sender", profile)
    assert not receiver.run_messages(feed, "sender", profile=profile, post_roster=roster)[
        "succeeded"
    ]
    for saved, ids in ((sources[::-1], None), (sources[8:], roster)):
        result = receiver.run_messages(
            feed[::-1], "sender", profile=profile, source_posts=saved, post_roster=ids
        )
        assert result["succeeded"] and result["observed_replies"] == 96
        assert [row["payload"] for row in result["messages"]] == ["one", "two"]
    # An old snapshot containing sender replies cannot resurrect a missing delivery.
    absent = receiver.run_messages([], "sender", profile=profile, source_posts=sent["posts"])
    assert not absent["succeeded"] and absent["observed_replies"] == 0
    with pytest.raises(ValueError, match="distinct"):
        receiver.run_messages(feed * 2, "sender", profile=profile, source_posts=sources)
    with pytest.raises(ValueError, match="distinct"):
        receiver.run_messages(feed, "sender", profile=profile, source_posts=sources * 2)


@pytest.mark.parametrize(
    ("invalid", "wrong", "stage", "calls"),
    [(0, False, "ranked", 0), (40, False, "retry_rejected", 40), (40, True, "strict", 128)],
)
def test_semantic_first_uses_each_strict_classification_at_most_once(
    transport, invalid, wrong, stage, calls
):
    sender, receiver = transport
    sources, profile = _posts(32, "p"), _narrow_profile()
    sent = sender.encode_messages(
        ["one", "two"], sources, profile=profile, options=SendOptions(max_frames_per_post=2)
    )
    match, tried, checked = receiver.decode.decode, [], []

    def first(stego_text, angles):
        tried.append(stego_text)
        if len(tried) <= invalid:
            return None
        return match(stego_text, angles) ^ int(wrong)

    def strict(stego_text, angles, strict_mode):
        assert strict_mode
        checked.append(stego_text)
        return match(stego_text, angles)

    receiver.decode.first_ranked_index = first
    receiver.decode.decode = strict
    for row in _sender_replies(sent["posts"]):
        row.pop("id")
    result = receiver.run_messages(
        sent["posts"][::-1], "sender", profile=profile, source_posts=sources, semantic_first=True
    )
    assert result["succeeded"] and [row["payload"] for row in result["messages"]] == ["one", "two"]
    assert result["classification"] == {
        "stage": stage,
        "ranked": 128,
        "initially_rejected": invalid,
        "strict": calls,
    }
    assert len(tried) == 128 and checked == tried[:calls]


def test_semantic_first_preserves_missing_stream_failure(transport):
    sender, receiver = transport
    profile = _narrow_profile()
    sent = sender.encode_messages(
        ["one", "two"], _posts(32, "p"), profile=profile, options=SendOptions(max_frames_per_post=2)
    )
    missing = {frame["comment_id"] for frame in sent["frames"] if frame["stream_id"] == 1}
    for reply in _sender_replies(sent["posts"]):
        if reply["id"] in missing:
            reply["body"] = "[deleted]"
    receiver.decode.first_ranked_index = receiver.decode.decode
    result = receiver.run_messages(sent["posts"], "sender", profile=profile, semantic_first=True)
    assert not result["succeeded"] and result["unseen_streams"] == 1
    assert result["messages"][0]["payload"] == "one"
    assert result["classification"]["strict"] == 64
    assert result["rejections"] == {"missing_body": 64}


def test_compressed_multiframe_and_plain_companion_through_visible_replies(transport):
    sender, receiver = transport
    profile = TransportProfile(
        data_bytes=96,
        parity_bytes=32,
        stream_bits=1,
        sequence_bits=1,
        fragment_bits=4,
        addressing="roster",
    )
    messages = ["abcd\r\n" * 5000, "اختبار"]
    sent = sender.encode_messages(
        messages,
        _posts(128, "p"),
        profile=profile,
        options=SendOptions(max_frames_per_post=2, compress=True),
    )
    assert sent["emitted_frames"] == 512
    got = receiver.run_messages(sent["posts"][::-1], "sender", profile=profile)
    assert got["succeeded"]
    assert [m["payload"] for m in got["messages"]] == messages
    assert got["messages"][0]["compressed"]


def _wide_posts(count):
    posts = _posts(count, "p")
    for i, post in enumerate(posts):
        post["comments"] = [
            {"id": f"c{i}x{j}", "author": "reader", "body": "Interesting.", "replies": []}
            for j in range(63)
        ]
        post["angles"] = [
            {"source_quote": "One", "tangent": f"Topic {j}", "category": "test"} for j in range(128)
        ]
    return posts


def test_inline_automatic_recovery_across_post_loss_and_separate_sends(transport):
    sender, receiver = transport
    profile = TransportProfile(data_bytes=12, parity_bytes=4, stream_bits=1, sequence_bits=4)
    first = sender.encode_messages({0: "test"}, _wide_posts(16), profile=profile)
    both = sender.encode_messages({1: "also"}, first["posts"], profile=profile)
    feed = both["posts"][4:][::-1]
    for comment in _sender_replies(feed):
        comment["id"] = "arbitrary-platform-id"
        comment["created_utc"] = 0
    result = receiver.run_messages(feed, "sender", profile=profile)
    assert [row["payload"] for row in result["messages"]] == ["test", "also"]
    public = [{"id": p["id"], "comments": _sender_replies([p])} for p in feed]
    frozen = receiver.run_messages(public, "sender", profile=profile, source_posts=_wide_posts(16))
    assert frozen == result
    assert not receiver.run_messages(feed[1:], "sender", profile=profile)["succeeded"]
    assert not receiver.run_messages(feed, "other", profile=profile)["succeeded"]


def test_sender_failure_becomes_erasure_and_relocation_uses_another_post(transport):
    sender, receiver = transport
    profile = TransportProfile(data_bytes=12, parity_bytes=4, stream_bits=1, sequence_bits=4)

    def reject_one_post(bits, post, **kwargs):
        if post["id"] == "p0":
            return {"succeeded": False, "error": "validation rejected"}
        return _encode(bits, post)

    sender.encode_binary_selection_bits = reject_one_post
    posts = _wide_posts(17)
    partial = sender.encode_messages({0: "ok"}, posts, profile=profile)
    assert not partial["succeeded"] and partial["generation_failures"] == 1
    out = receiver.run_messages(partial["posts"], "sender", profile=profile)
    assert out["succeeded"] and out["messages"][0]["erased_bytes"] == 1
    sent = sender.encode_messages(
        {0: "ok"}, posts, profile=profile, options=SendOptions(placements=2)
    )
    assert sent["succeeded"] and len(sent["frames"][0]["attempts"]) == 2
    assert len({f["attempts"][-1]["post_id"] for f in sent["frames"]}) == 16
    assert receiver.run_messages(sent["posts"], "sender", profile=profile)["succeeded"]


def test_preflight_has_no_model_calls(transport, monkeypatch):
    sender, _ = transport
    sender.encode_binary_selection_bits = lambda **kwargs: pytest.fail("unexpected generation")
    with pytest.raises(ValueError, match="eligible"):
        sender.encode_messages({0: "hi"}, _posts(50, "p"))
    with pytest.raises(ValueError, match="distinct"):
        sender.encode_messages({0: "hi"}, _posts(1, "p") * 2)
    with pytest.raises(ValueError, match="identity"):
        sender.encode_messages({0: "hi"}, _posts(1, "p"), sender_user_id="")
    monkeypatch.setenv("WORKFLOW_CONTEXT_SAMPLER", "context_weighted_v2")
    with pytest.raises(ValueError, match="post-level"):
        sender.encode_messages({0: "hi"}, _posts(32, "p"))


def test_two_messages_in_mixed_feed(transport):
    sender, receiver = transport
    messages = ["first message", "رسالة ثانية"]
    runs = [
        sender.encode_payload_frames(message, _posts(24, str(i) + "p"))
        for i, message in enumerate(messages)
    ]
    posts = runs[0]["posts"] + runs[1]["posts"]
    random.Random(42).shuffle(posts)
    a, b = [run["ordered_frame_refs"] for run in runs]
    for refs, message in zip((a, b), messages, strict=True):
        assert _receive(receiver, posts, refs)["payload"] == message
    for bad in (a[:-1], a[::-1], a[:2] + a[1:], a[:8] + b[8:], a + b):
        assert not _receive(receiver, posts, bad)["succeeded"]


@pytest.mark.skipif(os.getenv("RUN_LARGE_TRANSPORT") != "1", reason="opt-in 32 KiB stress test")
def test_large_transport_with_25_percent_roster_erasure(transport):
    sender, receiver = transport
    profile = TransportProfile(
        stream_bits=1,
        sequence_bits=1,
        fragment_bits=4,
        addressing="roster",
        data_bytes=96,
        parity_bytes=32,
    )
    rng = random.Random(511)
    payload = "".join(rng.choices(string.ascii_letters + string.digits, k=32768))
    template = _posts(1, "p")[0]
    posts = [{**template, "id": f"p{i:05d}"} for i in range(43776)]
    sent = sender.encode_messages(
        {1: payload}, posts, profile=profile, options=SendOptions(max_frames_per_post=2)
    )
    assert sent["emitted_frames"] == sent["planned_frames"] == 87552
    feed = sent["posts"]
    for offset in range(0, len(feed), profile.block_bytes):
        for i in rng.sample(range(offset, offset + profile.block_bytes), 32):
            feed[i] = posts[i]
    rng.shuffle(feed)
    result = receiver.run_messages(feed, "sender", profile=profile)
    assert result["valid_packets"] == 65664
    assert result["messages"][0]["erased_bytes"] == 10944
    assert result["messages"][0]["payload"].encode() == payload.encode()


@pytest.mark.skipif(os.getenv("RUN_LARGE_TRANSPORT") != "1", reason="opt-in 32 KiB stress test")
def test_two_uncompressed_32k_messages_with_missing_posts(transport):
    """Same routing and parity as the live compressed transfer, with compression disabled."""
    sender, receiver = transport
    profile = TransportProfile(
        stream_bits=1,
        sequence_bits=1,
        addressing="roster",
        data_bytes=81,
        parity_bytes=47,
        interleave_depth=20,
    )
    rng = random.Random(32768)
    messages = [
        "".join(rng.choices(string.ascii_letters + string.digits, k=32768)) for _ in range(2)
    ]
    template = _posts(1, "p")[0]
    template["angles"] = [{"tangent": f"Topic {j}"} for j in range(128)]
    roster = [f"p{i:05d}" for i in range(26880)]
    posts = [{**template, "id": key} for key in roster]
    sent = sender.encode_messages(
        messages, posts, profile=profile, options=SendOptions(max_frames_per_post=2)
    )
    assert sent["emitted_frames"] == sent["planned_frames"] == 2 * 53760
    lost = set(rng.sample(roster, 2688))
    feed = [post for post in sent["posts"] if post["id"] not in lost]
    rng.shuffle(feed)
    got = receiver.run_messages(feed, "sender", profile=profile, post_roster=roster)
    assert got["succeeded"] and got["valid_packets"] == 96768
    assert [row["payload"] for row in got["messages"]] == messages
    assert all(row["erased_bytes"] == 5376 for row in got["messages"])


@pytest.mark.skipif(os.getenv("RUN_LARGE_TRANSPORT") != "1", reason="opt-in 32 KiB stress test")
def test_large_transport(transport):
    sender, receiver = transport
    payload = "".join(random.Random(42).choices(string.ascii_letters + string.digits, k=32768))
    run = sender.encode_payload_frames(payload, _posts(15000, "p"), max_frames_per_post=3)
    assert run["succeeded"]
    assert run["frame_count"] == 43711
    assert run["posts_used"] == 14571
    assert run["recovery_meta"]["stream_bit_length"] == 262263
    assert run["recovery_meta"]["protocol_overhead_bits"] == 118
    assert run["frames"][-1]["padding_bits"] == 3
    result = _receive(receiver, run["posts"][::-1], run["ordered_frame_refs"])
    assert result["succeeded"]
    assert result["payload"].encode() == payload.encode()
    assert result["frame_count"] == run["frame_count"]


@pytest.mark.skipif(os.getenv("RUN_SNAPSHOT_TRANSPORT") != "1", reason="requires saved snapshots")
def test_saved_snapshot_transport(transport):
    import json
    from pathlib import Path

    sender, receiver = transport
    ids = ("1lookwd", "1lqdcha", "1lsl81k", "1lvzr7o", "1lxhv54", "1lyx9g5")
    root = Path("metrics/benchmark/prepared_angles")
    posts = [json.loads((root / f"{key}.json").read_text(encoding="utf8")) for key in ids]
    run = sender.encode_payload_frames("test", posts, max_frames_per_post=1)
    assert run["succeeded"] and run["posts_used"] == 6
    result = _receive(receiver, run["posts"][::-1], run["ordered_frame_refs"])
    assert result["succeeded"] and result["payload"] == "test"
