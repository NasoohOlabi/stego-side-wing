"""WREN-3 read-only parent-fit labels, quota capacity, and codebook parity."""

from __future__ import annotations

from services.wren_parent_fit import (
    build_parent_fit_item,
    concatenated_comment_corpus,
    consume_quota_bits,
    freeze_parent_codebook,
    conversational_parent_codebook,
    lexical_overlap,
    lucid_candidates_from_raw,
    pair_enumeration_capacity,
    parent_body_from_post,
    parent_quota_capacity,
    parent_specific_codebook,
    post_with_parent_codebook,
    select_stratified_post_ids,
    selected_parent_from_chain,
    shared_parent_codebook_hash,
    useful_bits_same_carrier,
)
from workflows.utils.lucid_tangent_db import LucidTangentCandidate, parent_context_text


def _candidate(tangent_id: str, subject: str, cue: str) -> LucidTangentCandidate:
    return LucidTangentCandidate(
        tangent_id=tangent_id,
        subject=subject,
        relation="is happening",
        thread_cue=cue,
        source_quote=cue,
    )


def test_lucid_candidates_from_raw_accepts_cue_alias() -> None:
    items = lucid_candidates_from_raw(
        [{"tangent_id": "t0", "subject": "river", "relation": "is delayed", "cue": "cleanup"}]
    )
    assert len(items) == 1
    assert items[0].thread_cue == "cleanup"


def test_consume_quota_bits_uses_floor_log2() -> None:
    parent_idx, angle_idx, parent_bits, angle_bits = consume_quota_bits("1110001", 5, 8)
    assert parent_bits == 2
    assert angle_bits == 3
    assert parent_idx == 3
    assert angle_idx == 4
    assert parent_quota_capacity(5, 8) == 2 + 3
    assert parent_quota_capacity(8, 16) == 3 + 4
    assert parent_quota_capacity(1, 8) == 0 + 3
    assert pair_enumeration_capacity(20) == 4
    bits = useful_bits_same_carrier(10, 32)
    assert bits["recoverable_bits"] == 3 + 5
    assert bits["parent_bits"] + bits["angle_bits"] == bits["recoverable_bits"]


def test_underfull_parent_fails_eligibility() -> None:
    parent_body = "Nearby residents worry about the river cleanup delay."
    post = "A city council delayed the river cleanup after flood damage."
    frozen = freeze_parent_codebook(
        post_id="p1",
        parent_id="c1",
        parent_body=parent_body,
        post_context=post,
        candidates=[_candidate("one", "river cleanup", "residents worry")],
        quota=8,
    )
    assert frozen.eligible is False
    assert frozen.ineligible_reason == "underfull_parent"
    assert frozen.content_hash == ""


def test_parent_specific_codebook_returns_quota_angles() -> None:
    parent_body = "Nearby residents worry about the river cleanup delay after flood damage."
    post = "A city council delayed the river cleanup after flood damage."
    candidates = [
        _candidate(f"t{i:02d}", subject, cue)
        for i, (subject, cue) in enumerate(
            [
                ("river cleanup", "residents worry"),
                ("flood damage", "river cleanup delay"),
                ("cleanup delay", "nearby residents"),
                ("nearby residents", "flood damage"),
                ("river delay", "residents worry"),
                ("flood delay", "cleanup damage"),
                ("residents delay", "river flood"),
                ("cleanup damage", "nearby residents"),
                ("extra leftover", "unrelated school lunch"),
            ]
        )
    ]
    artifact, angles = parent_specific_codebook(
        "p1", "c1", parent_body, post, candidates, 8
    )
    assert artifact.eligible is True
    assert len(angles) == 8
    mutated = post_with_parent_codebook(
        {"title": "t", "angles": [{"tangent": "old"}], "comments": [{"id": "x", "body": "y"}]},
        parent_id="c1",
        parent_body=parent_body,
        angles=angles,
    )
    assert mutated["angles"] == angles
    assert mutated["comments"][0]["id"] == "c1"


def test_sender_and_receiver_reconstruct_the_same_parent_codebook() -> None:
    parent_body = "Nearby residents worry about the river cleanup delay after flood damage."
    post = "A city council delayed the river cleanup after flood damage."
    candidates = [
            _candidate(f"t{i:02d}", subject, cue)
            for i, (subject, cue) in enumerate(
                [
                    ("river cleanup", "residents worry"),
                    ("flood damage", "river cleanup delay"),
                    ("cleanup delay", "nearby residents"),
                    ("nearby residents", "flood damage"),
                    ("river delay", "residents worry"),
                    ("flood delay", "cleanup damage"),
                    ("residents delay", "river flood"),
                    ("cleanup damage", "nearby residents"),
                    ("extra leftover", "unrelated school lunch"),
                ]
            )
        ]
    sender = shared_parent_codebook_hash("p1", "c1", parent_body, post, candidates, 8)
    receiver = shared_parent_codebook_hash("p1", "c1", parent_body, post, candidates, 8)
    assert sender
    assert sender == receiver
    different_parent = shared_parent_codebook_hash(
        "p1", "c2", "A school lunch menu changed this week.", post, candidates, 8
    )
    assert different_parent != sender


def test_conversational_codebook_uses_sibling_replies_not_instruction_verbs() -> None:
    replies = [
        {"id": "r0", "body": "Yeah the tents and heat are still the real problem here."},
        {"id": "r1", "body": "FEMA money never showed up after the storm last year."},
        {"id": "r2", "body": "The mosquito joke is tired but Florida summers are brutal."},
        {"id": "r3", "body": "Why are inspectors being blocked at the gate tonight?"},
        {"id": "r4", "body": "Wrong, the county already published the water levels."},
        {"id": "r5", "body": "Exactly that ventilation plan is what saved the last site."},
        {"id": "r6", "body": "lol the lord of the rings bit actually landed for once."},
        {"id": "r7", "body": "Records from Uvalde still have not been released either."},
        {"id": "rx", "body": "Analyze the policy outcomes and evaluate the leadership."},
    ]
    post = {
        "id": "p1",
        "title": "Detention",
        "comments": [{"id": "parent", "body": "Where 21 people were murdered", "replies": replies}],
    }
    artifact, angles = conversational_parent_codebook(post, post_id="p1", parent_id="parent", quota=8)
    assert artifact.eligible is True
    assert len(angles) == 8
    assert [item["idx"] for item in angles] == list(range(8))
    assert artifact.content_hash
    replay, replay_angles = conversational_parent_codebook(
        post, post_id="p1", parent_id="parent", quota=8
    )
    assert replay.content_hash == artifact.content_hash
    assert [item["lucid_tangent_id"] for item in angles] == [
        item["lucid_tangent_id"] for item in replay_angles
    ]
    joined = " ".join(str(item.get("tangent") or "") for item in angles).lower()
    assert "analyze" not in joined
    assert "evaluate" not in joined
    underfull, empty = conversational_parent_codebook(post, post_id="p1", parent_id="parent", quota=32)
    assert underfull.eligible is False
    assert empty == []
    flat = {
        "id": "p1",
        "comments": [
            {"id": "parent", "body": "Where 21 people were murdered"},
            *[
                {"id": item["id"], "parent_id": "parent", "body": item["body"]}
                for item in replies
                if item["id"] != "rx"
            ],
        ],
    }
    flat_artifact, flat_angles = conversational_parent_codebook(
        flat, post_id="p1", parent_id="parent", quota=8
    )
    assert flat_artifact.eligible is True
    assert len(flat_angles) == 8


def test_audit_item_uses_selected_parent_not_concatenated_corpus() -> None:
    post = {
        "title": "Detention center",
        "selftext": "Officials opened a new site.",
        "comments": [
            {"id": "a", "body": "Tents and heat are the issue.", "replies": []},
            {"id": "b", "body": "Lord of the Rings mosquito joke.", "replies": []},
        ],
    }
    parent_id, parent_body = selected_parent_from_chain(
        [{"id": "b", "body": "Lord of the Rings mosquito joke."}]
    )
    item = build_parent_fit_item(
        post_id="1moamim",
        parent_id=parent_id,
        parent_body=parent_body,
        post_title=str(post["title"]),
        post_body=str(post["selftext"]),
        angle={"tangent": "recommend ventilation and hygiene", "lucid_intent": {}},
        audit_id="x",
    )
    assert item.parent_body == "Lord of the Rings mosquito joke."
    assert "Tents" not in item.parent_body
    assert concatenated_comment_corpus(post) != item.parent_body
    assert parent_context_text(post) == concatenated_comment_corpus(post)
    assert item.lexical_parent_overlap == lexical_overlap(item.angle_tangent, item.parent_body)
    recovered = parent_body_from_post(post, "b")
    assert recovered == "Lord of the Rings mosquito joke."
    assert parent_body_from_post(post, "missing") == ""
    empty_last_id, filled = selected_parent_from_chain(
        [
            {"id": "a", "body": "Tents and heat are the issue."},
            {"id": "b", "body": ""},
        ]
    )
    assert empty_last_id == "b"
    assert filled == "Tents and heat are the issue."


def test_stratified_dev_sample_is_deterministic() -> None:
    cells = {f"p{i}": (i % 2 == 0, i % 3 == 0) for i in range(40)}
    first = select_stratified_post_ids(cells, per_cell=3)
    second = select_stratified_post_ids(cells, per_cell=3)
    assert first == second
    assert len(first) == len(set(first))
