"""W4 acceptance-trace audit from saved senderAudit records and new full logs."""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, validate_call

SelectionPolicy = Literal[
    "first_draft",
    "seeded_random_draft",
    "all_exact_decodable",
    "existing_selected",
    "seeded_random_accepted",
]


class WrenDraftTrace(BaseModel):
    """One generated draft in generation order."""

    model_config = ConfigDict(frozen=True)
    order: int
    group_index: int
    candidate_index: int
    text: str
    exact_decode: bool | None = None
    accepted: bool | None = None
    rejection_reasons: list[str] = Field(default_factory=list)


class WrenAcceptanceSummary(BaseModel):
    """What saved historical traces can prove without the full pool."""

    n: int
    draft_n: int
    sharpen_n: int
    first_candidate_accepted_n: int
    later_candidate_accepted_n: int
    missing_full_pool_n: int
    candidate_index_counts: dict[str, int]
    group_index_counts: dict[str, int]


def _validation(source: dict[str, Any]) -> dict[str, Any]:
    embedding = source.get("embedding") or {}
    audit = embedding.get("senderAudit") or source.get("sender_audit") or {}
    raw = audit.get("candidate_validation") or {}
    return raw if isinstance(raw, dict) else {}


@validate_call
def accepted_position(source: dict[str, Any]) -> tuple[int | None, int | None, str]:
    raw = _validation(source)
    group = raw.get("group_index")
    candidate = raw.get("candidate_index")
    origin = str(raw.get("acceptance_source") or "")
    group_i = int(group) if isinstance(group, int) else None
    cand_i = int(candidate) if isinstance(candidate, int) else None
    return group_i, cand_i, origin


@validate_call
def summarize_saved_acceptances(sources: list[dict[str, Any]]) -> WrenAcceptanceSummary:
    indexes: Counter[str] = Counter()
    groups: Counter[str] = Counter()
    draft = sharpen = first = later = missing = 0
    for source in sources:
        group, candidate, origin = accepted_position(source)
        draft += int(origin == "draft")
        sharpen += int(origin == "context_sharpen")
        if candidate is None:
            missing += 1
            continue
        indexes[str(candidate)] += 1
        groups[str(group)] += 1
        first += int(candidate == 0 and group == 0)
        later += int(not (candidate == 0 and group == 0))
    return WrenAcceptanceSummary(
        n=len(sources),
        draft_n=draft,
        sharpen_n=sharpen,
        first_candidate_accepted_n=first,
        later_candidate_accepted_n=later,
        missing_full_pool_n=missing,
        candidate_index_counts=dict(indexes),
        group_index_counts=dict(groups),
    )


def select_by_policy(
    drafts: list[WrenDraftTrace],
    policy: SelectionPolicy,
    *,
    seed: int = 0,
) -> WrenDraftTrace | None:
    if not drafts:
        return None
    if policy == "first_draft":
        return drafts[0]
    if policy == "existing_selected":
        return next((item for item in drafts if item.accepted), drafts[0])
    if policy == "all_exact_decodable":
        return next((item for item in drafts if item.exact_decode), None)
    return _seeded_choice(drafts, policy, seed)


def _seeded_choice(drafts: list[WrenDraftTrace], policy: SelectionPolicy, seed: int) -> WrenDraftTrace:
    import random

    rng = random.Random(seed)
    pool = drafts
    if policy == "seeded_random_accepted":
        pool = [item for item in drafts if item.accepted] or drafts
    return rng.choice(pool)


def shared_parent_decode_text(reply: str, parent_body: str) -> str:
    """Same public parent for sender verifier and receiver. No extra sender-only context."""
    parent = " ".join(str(parent_body or "").split())
    text = " ".join(str(reply or "").split())
    if not parent:
        return text
    return f"Parent comment (public thread): {parent}\n\nReply: {text}"


def traces_from_evaluation(candidates: list[dict[str, Any]]) -> list[WrenDraftTrace]:
    traces: list[WrenDraftTrace] = []
    for order, row in enumerate(candidates):
        traces.append(
            WrenDraftTrace(
                order=order,
                group_index=int(row.get("group_index") or 0),
                candidate_index=int(row.get("candidate_index") or 0),
                text=str(row.get("text") or ""),
                exact_decode=row.get("distance_bucket") == "exact",
                accepted=bool(row.get("accepted")),
                rejection_reasons=[str(item) for item in (row.get("rejection_reasons") or [])],
            )
        )
    return traces
