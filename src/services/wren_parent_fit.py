"""Read-only WREN-3 parent-fit audit and parent-quota capacity accounting."""

from __future__ import annotations

import json
import random
from typing import Any, Literal

from pydantic import BaseModel, Field, validate_call

from services.wren_experiment import floor_log2
from workflows.utils.lucid_tangent_db import (
    LucidTangentCandidate,
    LucidTangentDbArtifact,
    build_lucid_tangents_db,
)
from workflows.utils.naturalness_gate import tokenize_content_words
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.text_utils import flatten_comments

PARENT_QUOTAS = (8, 16, 32)
AUDIT_SEED = 20260919
AUDIT_PER_CELL = 20


class ParentFitAuditItem(BaseModel):
    """Blind annotator view: actual selected parent, not the concatenated comment corpus."""

    audit_id: str
    post_id: str
    parent_id: str | None = None
    parent_body: str
    post_title: str = ""
    post_body: str = ""
    angle_subject: str = ""
    angle_relation: str = ""
    angle_cue: str = ""
    angle_tangent: str = ""
    lexical_post_overlap: float
    lexical_parent_overlap: float
    post_relevant: bool | None = None
    parent_relevant: bool | None = None
    ordinary_reply_expressible: bool | None = None


class ParentFitSealedKey(BaseModel):
    """Outcome labels kept off the annotator packet."""

    audit_id: str
    post_id: str
    pair_id: str
    method: str
    j1_detected: bool | None = None


class ParentCodebookArtifact(BaseModel):
    """Frozen parent-specific codebook with sender/receiver-shared hashes."""

    post_id: str
    parent_id: str
    parent_body_hash: str
    quota: int
    eligible: bool
    selected_tangent_ids: list[str] = Field(default_factory=list)
    content_hash: str = ""
    ineligible_reason: str = ""


def lexical_overlap(query: str, context: str) -> float:
    intent = set(tokenize_content_words(query))
    support = set(tokenize_content_words(context))
    return len(intent & support) / len(intent) if intent else 0.0


def _intent_fields(angle: dict[str, Any]) -> dict[str, str]:
    raw = angle.get("lucid_intent")
    if not isinstance(raw, dict):
        return {}
    return {
        "subject": str(raw.get("subject") or ""),
        "relation": str(raw.get("relation") or ""),
        "thread_cue": str(raw.get("thread_cue") or ""),
    }


def _angle_text(angle: dict[str, Any]) -> str:
    intent = _intent_fields(angle)
    parts = [
        intent.get("subject", ""),
        intent.get("relation", ""),
        intent.get("thread_cue", ""),
        str(angle.get("tangent") or ""),
        str(angle.get("source_quote") or ""),
    ]
    return " ".join(part for part in parts if part.strip())


def selected_parent_from_chain(chain: Any) -> tuple[str | None, str]:
    if not isinstance(chain, list) or not chain:
        return None, ""
    last = chain[-1] if isinstance(chain[-1], dict) else {}
    parent_id = str(last.get("id") or last.get("name") or "") or None
    body = str(last.get("body") or "")
    if body.strip():
        return parent_id, body
    for item in reversed(chain[:-1]):
        if not isinstance(item, dict):
            continue
        earlier = str(item.get("body") or "")
        if earlier.strip():
            return parent_id, earlier
    return parent_id, ""


def parent_body_from_post(post: dict[str, Any], parent_id: str | None) -> str:
    if not parent_id:
        return ""
    for comment in flatten_comments(post.get("comments")):
        if str(comment.get("id") or "") == parent_id or str(comment.get("name") or "") == parent_id:
            return str(comment.get("body") or "")
    return ""


@validate_call
def build_parent_fit_item(
    post_id: str,
    parent_id: str | None,
    parent_body: str,
    post_title: str,
    post_body: str,
    angle: dict[str, Any],
    audit_id: str,
) -> ParentFitAuditItem:
    angle_text = _angle_text(angle)
    intent = _intent_fields(angle)
    return ParentFitAuditItem(
        audit_id=audit_id,
        post_id=post_id,
        parent_id=parent_id,
        parent_body=parent_body,
        post_title=post_title,
        post_body=post_body,
        angle_subject=intent.get("subject", ""),
        angle_relation=intent.get("relation", ""),
        angle_cue=intent.get("thread_cue", ""),
        angle_tangent=str(angle.get("tangent") or ""),
        lexical_post_overlap=lexical_overlap(angle_text, f"{post_title} {post_body}"),
        lexical_parent_overlap=lexical_overlap(angle_text, parent_body),
    )


def parent_quota_capacity(eligible_parents: int, quota: int) -> int:
    """Recoverable bits: floor(log2(C)) + floor(log2(K)) for a fixed per-parent quota."""
    if quota not in PARENT_QUOTAS:
        raise ValueError(f"quota must be one of {PARENT_QUOTAS}")
    return floor_log2(eligible_parents) + floor_log2(quota)


def consume_quota_bits(bits: str, eligible_parents: int, quota: int) -> tuple[int, int, int, int]:
    """Pick parent and angle indices from payload bits after eligibility is frozen."""
    parent_bits = floor_log2(eligible_parents)
    angle_bits = floor_log2(quota)
    parent_used = bits[:parent_bits]
    angle_used = bits[parent_bits : parent_bits + angle_bits]
    parent_idx = int(parent_used, 2) if parent_used else 0
    angle_idx = int(angle_used, 2) if angle_used else 0
    if eligible_parents:
        parent_idx %= eligible_parents
    if quota:
        angle_idx %= quota
    return parent_idx, angle_idx, parent_bits, angle_bits


def parent_is_eligible(accepted_angle_count: int, quota: int) -> bool:
    return accepted_angle_count >= quota


def _ineligible(post_id: str, parent_id: str, parent_hash: str, quota: int, reason: str) -> ParentCodebookArtifact:
    return ParentCodebookArtifact(
        post_id=post_id,
        parent_id=parent_id,
        parent_body_hash=parent_hash,
        quota=quota,
        eligible=False,
        ineligible_reason=reason,
    )


@validate_call
def freeze_parent_codebook(
    post_id: str,
    parent_id: str,
    parent_body: str,
    post_context: str,
    candidates: list[LucidTangentCandidate],
    quota: Literal[8, 16, 32],
) -> ParentCodebookArtifact:
    artifact, _angles = parent_specific_codebook(
        post_id, parent_id, parent_body, post_context, candidates, quota
    )
    return artifact


@validate_call
def parent_specific_codebook(
    post_id: str,
    parent_id: str,
    parent_body: str,
    post_context: str,
    candidates: list[LucidTangentCandidate],
    quota: Literal[8, 16, 32],
) -> tuple[ParentCodebookArtifact, list[dict[str, Any]]]:
    """Freeze a parent-specific K-angle codebook before payload bits are consumed."""
    parent_hash = stable_hash(parent_body)
    result = build_lucid_tangents_db(
        post_id=post_id,
        post_context=post_context,
        parent_context=parent_body,
        candidates=candidates,
        size=quota,
    )
    if not parent_is_eligible(len(result.selected), quota):
        return _ineligible(post_id, parent_id, parent_hash, quota, "underfull_parent"), []
    artifact = _eligible_artifact(post_id, parent_id, parent_hash, quota, result.artifact)
    return artifact, [item.to_angle() for item in result.selected]


def post_with_parent_codebook(
    post: dict[str, Any],
    *,
    parent_id: str,
    parent_body: str,
    angles: list[dict[str, Any]],
) -> dict[str, Any]:
    """Reply target is the frozen parent; angles are the parent-specific codebook only."""
    mutated = json.loads(json.dumps(post))
    mutated["angles"] = angles
    mutated["comments"] = [
        {
            "id": parent_id,
            "name": parent_id,
            "body": parent_body,
            "replies": [],
        }
    ]
    return mutated


def _eligible_artifact(
    post_id: str,
    parent_id: str,
    parent_hash: str,
    quota: int,
    artifact: LucidTangentDbArtifact,
) -> ParentCodebookArtifact:
    return ParentCodebookArtifact(
        post_id=post_id,
        parent_id=parent_id,
        parent_body_hash=parent_hash,
        quota=quota,
        eligible=True,
        selected_tangent_ids=list(artifact.selected_tangent_ids),
        content_hash=artifact.content_hash,
    )


def shared_parent_codebook_hash(
    post_id: str,
    parent_id: str,
    parent_body: str,
    post_context: str,
    candidates: list[LucidTangentCandidate],
    quota: Literal[8, 16, 32],
) -> str:
    frozen = freeze_parent_codebook(
        post_id, parent_id, parent_body, post_context, candidates, quota
    )
    return frozen.content_hash


def pair_enumeration_capacity(valid_pair_count: int) -> int:
    """Separate codec: floor(log2(M)) over enumerated parent-angle pairs. Do not mix with quota bits."""
    return floor_log2(valid_pair_count)


def concatenated_comment_corpus(post: dict[str, Any]) -> str:
    comments = post.get("comments")
    if not isinstance(comments, list):
        return ""
    bodies = [
        " ".join(str(item.get("body") or "").split())
        for item in comments
        if isinstance(item, dict) and str(item.get("body") or "").strip()
    ]
    return " ".join(bodies)


def recover_parent_body(
    post: dict[str, Any],
    parent_id: str | None,
    parent_body: str,
) -> tuple[str, str]:
    if str(parent_body or "").strip():
        return parent_body, "provided"
    looked_up = parent_body_from_post(post, parent_id)
    if looked_up.strip():
        return looked_up, "post_lookup"
    return str(post.get("selftext") or post.get("title") or ""), "post_as_parent"


def _cell_key(our_hit: bool, zlg_hit: bool) -> tuple[bool, bool]:
    return our_hit, zlg_hit


def select_stratified_post_ids(
    cells: dict[str, tuple[bool, bool]],
    per_cell: int = AUDIT_PER_CELL,
    seed: int = AUDIT_SEED,
) -> list[str]:
    grouped: dict[tuple[bool, bool], list[str]] = {}
    for post_id, cell in sorted(cells.items()):
        grouped.setdefault(_cell_key(*cell), []).append(post_id)
    selected: list[str] = []
    rng = random.Random(seed)
    for cell in ((True, False), (True, True), (False, False), (False, True)):
        pool = grouped.get(cell, [])
        take = min(per_cell, len(pool))
        selected.extend(rng.sample(pool, take) if take else [])
    return selected


def lucid_candidates_from_raw(raws: list[Any]) -> list[LucidTangentCandidate]:
    """Coerce a saved LUCID candidate list into the freeze-helper model."""
    out: list[LucidTangentCandidate] = []
    for index, raw in enumerate(raws):
        if not isinstance(raw, dict):
            continue
        payload = {
            "tangent_id": str(raw.get("tangent_id") or f"t{index:03d}"),
            "subject": str(raw.get("subject") or ""),
            "relation": str(raw.get("relation") or ""),
            "thread_cue": str(raw.get("thread_cue") or raw.get("cue") or ""),
            "source_quote": str(raw.get("source_quote") or ""),
            "source_document": int(raw.get("source_document") or 0),
            "category": str(raw.get("category") or ""),
        }
        try:
            out.append(LucidTangentCandidate.model_validate(payload))
        except (ValueError, TypeError):
            continue
    return out


def useful_bits_same_carrier(eligible_parents: int, quota: int) -> dict[str, int]:
    return {
        "eligible_parents": eligible_parents,
        "angles_per_parent": quota,
        "recoverable_bits": parent_quota_capacity(eligible_parents, quota),
        "parent_bits": floor_log2(eligible_parents),
        "angle_bits": floor_log2(quota),
    }


INSTRUCTION_VERBS = frozenset(
    {
        "analyze",
        "explore",
        "evaluate",
        "identify",
        "assess",
        "examine",
        "discuss",
        "consider",
        "investigate",
    }
)


def _comment_id(comment: dict[str, Any]) -> str:
    return str(comment.get("id") or comment.get("name") or "")


def _direct_replies(comments: Any, parent_id: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(item: dict[str, Any]) -> None:
        reply_id = _comment_id(item)
        if not reply_id or reply_id == parent_id or reply_id in seen:
            return
        seen.add(reply_id)
        found.append(item)

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if _comment_id(node) == parent_id:
            replies = node.get("replies") or []
            if isinstance(replies, list):
                for item in replies:
                    if isinstance(item, dict):
                        add(item)
            return
        replies = node.get("replies") or []
        if isinstance(replies, list):
            for child in replies:
                walk(child)

    if isinstance(comments, list):
        for top in comments:
            walk(top)
        for comment in flatten_comments(comments):
            pid = str(comment.get("parent_id") or comment.get("parentId") or "")
            if pid == parent_id:
                add(comment)
    return found


def _conversational_relation(body: str) -> str:
    lowered = body.lower()
    if "?" in body:
        return "questions"
    if any(token in lowered for token in ("lol", "lmao", "😂", "joke")):
        return "jokes"
    if lowered.startswith(("yeah", "exactly", "this", "true", "agreed")):
        return "agrees"
    if lowered.startswith(("no ", "nope", "wrong", "actually")):
        return "corrects"
    return "replies"


def _uses_instruction_verb(text: str) -> bool:
    tokens = set(tokenize_content_words(text))
    return bool(tokens & INSTRUCTION_VERBS)


def conversational_distinction_from_reply(reply: dict[str, Any]) -> LucidTangentCandidate | None:
    """One observable sibling reply, not an instruction-sliced LUCID intent."""
    body = " ".join(str(reply.get("body") or "").split())
    reply_id = _comment_id(reply)
    words = tokenize_content_words(body)
    if not reply_id or len(words) < 4 or _uses_instruction_verb(body):
        return None
    subject = " ".join(words[:3])
    cue = " ".join(words[3:8]) or " ".join(words[:3])
    relation = _conversational_relation(body)
    if _uses_instruction_verb(f"{subject} {relation} {cue}"):
        return None
    return LucidTangentCandidate(
        tangent_id=reply_id,
        subject=subject,
        relation=relation,
        thread_cue=cue,
        source_quote=body,
        category="conversation",
    )


def conversational_parent_codebook(
    post: dict[str, Any],
    *,
    post_id: str,
    parent_id: str,
    quota: Literal[8, 16, 32],
) -> tuple[ParentCodebookArtifact, list[dict[str, Any]]]:
    """Freeze K sibling-reply distinctions before payload bits. Reconstructable from the public tree."""
    parent_body = parent_body_from_post(post, parent_id)
    parent_hash = stable_hash(parent_body)
    replies = _direct_replies(post.get("comments"), parent_id)
    seen: set[tuple[str, ...]] = set()
    selected: list[LucidTangentCandidate] = []
    for reply in sorted(replies, key=_comment_id):
        item = conversational_distinction_from_reply(reply)
        if item is None:
            continue
        signature = tuple(sorted(tokenize_content_words(item.source_quote)))
        if signature in seen:
            continue
        seen.add(signature)
        selected.append(item)
        if len(selected) >= quota:
            break
    if len(selected) < quota:
        return _ineligible(post_id, parent_id, parent_hash, quota, "underfull_parent"), []
    tangent_ids = [item.tangent_id for item in selected]
    content_hash = stable_hash(
        {
            "kind": "conversational_sibling_replies",
            "post_id": post_id,
            "parent_id": parent_id,
            "quota": quota,
            "tangent_ids": tangent_ids,
        }
    )
    artifact = ParentCodebookArtifact(
        post_id=post_id,
        parent_id=parent_id,
        parent_body_hash=parent_hash,
        quota=quota,
        eligible=True,
        selected_tangent_ids=tangent_ids,
        content_hash=content_hash,
    )
    angles: list[dict[str, Any]] = []
    for idx, item in enumerate(selected):
        angle = item.to_angle()
        angle["idx"] = idx
        angles.append(angle)
    return artifact, angles
