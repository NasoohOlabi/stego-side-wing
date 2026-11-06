"""Deterministic, blinded task slates for offline Codex judgments."""

from __future__ import annotations

import hashlib
import random
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, validate_call


class JudgeTask(BaseModel):
    task_id: str
    pair_id: str
    post_id: str
    metric: str
    method: str
    prompt_fields: dict[str, Any]
    answer: dict[str, Any]
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    slate_seed: str = ""
    repeat_id: str = "r0"
    carrier_text: str = ""


class StandoutTask(JudgeTask):
    pass


class WeakLinkTask(JudgeTask):
    pass


class PointwiseTask(JudgeTask):
    pass


class AttributionTask(JudgeTask):
    pass


class RegisterTask(JudgeTask):
    pass


def slate_seed_key(metric: str, post_id: str, pair_id: str, variant: str = "") -> str:
    base = f"{metric}:{post_id}:{pair_id}"
    return f"{base}:{variant}" if variant else base


def _seed(metric: str, post_id: str, pair_id: str) -> int:
    return int(hashlib.sha256(slate_seed_key(metric, post_id, pair_id).encode()).hexdigest()[:8], 16)


def _candidate_records(items: list[str]) -> list[dict[str, Any]]:
    return [{"index": index, "text": text} for index, text in enumerate(items, 1)]


def _clean_comments(post: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(text for text in _walk(post.get("comments")) if _valid(text)))


def _walk(items: Any) -> list[str]:
    result: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                body = item.get("body")
                if isinstance(body, str):
                    result.append(" ".join(body.split()))
                result.extend(_walk(item.get("replies")))
    return result


def _valid(text: str) -> bool:
    return (
        text.lower() not in {"[deleted]", "[removed]"}
        and len(text) >= 15
        and len(text.split()) <= 200
    )


def load_post_comments(dataset_dir: Path, post_id: str) -> tuple[dict[str, Any], list[str]]:
    post = __import__("json").loads((dataset_dir / f"{post_id}.json").read_text(encoding="utf-8"))
    return post, _clean_comments(post) if isinstance(post, dict) else []


def _base(
    metric: str,
    pair: dict[str, dict[str, Any]],
    method: str,
    fields: dict[str, Any],
    answer: dict[str, Any],
) -> dict[str, Any]:
    row = pair.get(method, pair["our_method"])
    return {
        "task_id": hashlib.sha256(f"{metric}:{row['pair_id']}:{method}".encode()).hexdigest(),
        "pair_id": str(row["pair_id"]),
        "post_id": str(row["post_id"]),
        "metric": metric,
        "method": method,
        "prompt_fields": fields,
        "answer": answer,
        "carrier_text": str(row.get("stegotext") or "").strip(),
    }


def _post_fields(post: dict[str, Any]) -> dict[str, str]:
    return {
        "subreddit": str(post.get("subreddit") or post.get("subreddit_name") or "unknown"),
        "post_title": str(post.get("title") or ""),
        "post_body": str(post.get("selftext") or ""),
    }


@validate_call
def build_standout(
    pair: dict[str, dict[str, Any]], post: dict[str, Any], comments: list[str]
) -> list[StandoutTask]:
    row = pair["our_method"]
    post_id, pair_id = str(row["post_id"]), str(row["pair_id"])
    rng = random.Random(_seed("standout", post_id, pair_id))
    humans = _standout_humans(pair, comments)
    distractors = rng.sample(humans, k=min(9, len(humans)))
    slot = rng.randrange(len(distractors) + 1)
    seed_key = slate_seed_key("standout", post_id, pair_id)
    return _standout_pair_tasks(pair, post, distractors, slot, seed_key)


def _standout_rng(post_id: str, pair_id: str, slate_id: str) -> random.Random:
    return random.Random(_seed("standout", post_id, f"{pair_id}:{slate_id}"))


@validate_call
def build_standout_variant(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    comments: list[str],
    slate_id: str,
    slot_shift: int = 0,
) -> list[StandoutTask]:
    """Independent paired distractors and a counterbalanced insertion slot."""
    row = pair["our_method"]
    post_id, pair_id = str(row["post_id"]), str(row["pair_id"])
    rng = _standout_rng(post_id, pair_id, slate_id)
    humans = _standout_humans(pair, comments)
    distractors = rng.sample(humans, k=min(9, len(humans)))
    slot = (rng.randrange(len(distractors) + 1) + slot_shift) % (len(distractors) + 1)
    seed_key = slate_seed_key("standout", post_id, f"{pair_id}:{slate_id}:s{slot_shift}")
    return _standout_pair_tasks(pair, post, distractors, slot, seed_key)


def _standout_humans(pair: dict[str, dict[str, Any]], comments: list[str]) -> list[str]:
    blocked = {
        " ".join(str(pair[method].get("stegotext") or "").split())
        for method in ("our_method", "zlg")
    }
    return [text for text in comments if text not in blocked]


def _standout_pair_tasks(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    distractors: list[str],
    slot: int,
    seed_key: str,
) -> list[StandoutTask]:
    tasks: list[StandoutTask] = []
    for method in ("our_method", "zlg"):
        slate = distractors.copy()
        slate.insert(slot, str(pair[method].get("stegotext") or "").strip())
        tasks.append(_one_standout(pair, post, method, slate, slot, seed_key))
    return tasks


def _one_standout(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    method: str,
    slate: list[str],
    slot: int,
    seed_key: str,
) -> StandoutTask:
    return StandoutTask(
        **_base(
            "standout",
            pair,
            method,
            {**_post_fields(post), "numbered_comments": _numbered(slate)},
            {"inserted_index": slot + 1},
        ),
        candidates=_candidate_records(slate),
        slate_seed=seed_key,
    )


def _numbered(items: list[str]) -> str:
    return "\n".join(f"{i}. {text}" for i, text in enumerate(items, 1))


def _parent_snip(text: str, limit: int = 400) -> str:
    cleaned = " ".join(str(text or "").split())
    return cleaned[:limit] if cleaned else ""


def comment_ancestry(post: dict[str, Any]) -> list[tuple[str, str]]:
    """Reply body plus the actual Reddit parent (or original post) for every comment."""
    title = str(post.get("title") or "original post")
    post_parent = f"[original post] {title}"
    records: list[tuple[str, str]] = []

    def walk(items: Any, parent_text: str) -> None:
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            body = item.get("body")
            reply = " ".join(body.split()) if isinstance(body, str) else ""
            parent = _parent_snip(parent_text) or post_parent
            if reply and _valid(reply) and parent.strip():
                records.append((reply, parent))
            next_parent = reply if reply and _valid(reply) else parent
            walk(item.get("replies"), next_parent if next_parent.strip() else post_parent)

    walk(post.get("comments"), post_parent)
    return records


def _numbered_with_parents(items: list[tuple[str, str]]) -> str:
    lines = []
    for index, (text, parent) in enumerate(items, 1):
        lines.append(f"{index}. Reply: {text}\n   Parent: {_parent_snip(parent)}")
    return "\n".join(lines)


def _standout_human_ancestry(
    pair: dict[str, dict[str, Any]], ancestry: list[tuple[str, str]]
) -> list[tuple[str, str]]:
    blocked = {
        " ".join(str(pair[method].get("stegotext") or "").split())
        for method in ("our_method", "zlg")
        if method in pair
    }
    return [
        (text, parent)
        for text, parent in ancestry
        if text not in blocked and parent.strip()
    ]


@validate_call
def build_standout_parent_aware(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    ancestry: list[tuple[str, str]],
    insert_parents: dict[str, str],
) -> list[StandoutTask]:
    """Original-slate sampling, but every candidate including humans has a parent."""
    row = pair["our_method"]
    post_id, pair_id = str(row["post_id"]), str(row["pair_id"])
    rng = random.Random(_seed("standout", post_id, pair_id))
    humans = _standout_human_ancestry(pair, ancestry)
    distractors = rng.sample(humans, k=min(9, len(humans)))
    slot = rng.randrange(len(distractors) + 1)
    seed_key = slate_seed_key("standout", post_id, pair_id, "parent_aware")
    tasks: list[StandoutTask] = []
    for method in ("our_method", "zlg"):
        if method not in pair:
            continue
        texts = [text for text, _parent in distractors]
        parents = [parent for _text, parent in distractors]
        carrier = str(pair[method].get("stegotext") or "").strip()
        parent = _parent_snip(insert_parents.get(method) or "")
        if not parent:
            raise ValueError(f"parent-aware insert has no ancestry for {method}")
        texts.insert(slot, carrier)
        parents.insert(slot, parent)
        numbered = _numbered_with_parents(list(zip(texts, parents, strict=True)))
        tasks.append(
            StandoutTask(
                **_base(
                    "standout",
                    pair,
                    method,
                    {**_post_fields(post), "numbered_comments": numbered},
                    {"inserted_index": slot + 1},
                ),
                candidates=_candidate_records(texts),
                slate_seed=seed_key,
            )
        )
    return tasks


def build_standout_from_slot(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    method: str,
    distractors: list[str],
    slot: int,
    seed_key: str,
) -> StandoutTask:
    slate = distractors.copy()
    slate.insert(slot, str(pair[method].get("stegotext") or "").strip())
    return _one_standout(pair, post, method, slate, slot, seed_key)


@validate_call
def build_pointwise(
    metric: str, pair: dict[str, dict[str, Any]], post: dict[str, Any], comments: list[str]
) -> list[PointwiseTask]:
    row = pair["our_method"]
    rng = random.Random(_seed(metric, str(row["post_id"]), str(row["pair_id"])))
    human = rng.choice(comments)
    context = [x for x in comments if x != human][:5]
    fields = {**_post_fields(post), "numbered_context_comments": _numbered(context)}
    out = []
    for method, candidate in [
        ("our_method", pair["our_method"]["stegotext"]),
        ("zlg", pair["zlg"]["stegotext"]),
        ("human", human),
    ]:
        out.append(
            PointwiseTask(
                **_base(
                    metric,
                    pair,
                    method,
                    {**fields, "candidate": str(candidate)},
                    {"human": method == "human"},
                )
            )
        )
    return out


@validate_call
def build_weak_link(
    pair: dict[str, dict[str, Any]], post: dict[str, Any], comments: list[str]
) -> WeakLinkTask:
    row = pair["our_method"]
    rng = random.Random(_seed("weak_link", str(row["post_id"]), str(row["pair_id"])))
    human = rng.choice(comments)
    candidates = [
        ("human", human),
        ("our_method", pair["our_method"]["stegotext"]),
        ("zlg", pair["zlg"]["stegotext"]),
    ]
    rng.shuffle(candidates)
    fields = {
        **_post_fields(post),
        "numbered_context_comments": _numbered([x for x in comments if x != human][:5]),
    }
    fields.update({f"candidate_{i}": str(value) for i, (_, value) in enumerate(candidates, 1)})
    return WeakLinkTask(
        **_base("weak_link", pair, "paired", fields, {"methods": [x[0] for x in candidates]})
    )


@validate_call
def build_register(
    pair: dict[str, dict[str, Any]], post: dict[str, Any], comments: list[str]
) -> list[RegisterTask]:
    return [
        RegisterTask(**item.model_dump())
        for item in build_pointwise("register", pair, post, comments)
    ]


@validate_call
def build_attribution(
    pair: dict[str, dict[str, Any]],
    post: dict[str, Any],
    comments: list[str],
    corpus: list[dict[str, Any]],
) -> list[AttributionTask]:
    row = pair["our_method"]
    rng = random.Random(_seed("attribution", str(row["post_id"]), str(row["pair_id"])))
    alternatives = [x for x in corpus if str(x.get("post_id")) != str(row["post_id"])]
    same_sub = [
        x for x in alternatives if _post_fields(x)["subreddit"] == _post_fields(post)["subreddit"]
    ]
    pool = same_sub if len(same_sub) >= 3 else alternatives
    slate = [*rng.sample(pool, k=min(3, len(pool))), post]
    rng.shuffle(slate)
    true_index = slate.index(post) + 1
    fields = {f"sub_{i}": _post_fields(item)["subreddit"] for i, item in enumerate(slate, 1)}
    fields.update(
        {f"title_{i}": _post_fields(item)["post_title"] for i, item in enumerate(slate, 1)}
    )
    fields.update(
        {f"snippet_{i}": _post_fields(item)["post_body"][:700] for i, item in enumerate(slate, 1)}
    )
    return [
        AttributionTask(
            **_base(
                "attribution",
                pair,
                method,
                {**fields, "candidate": str(candidate)},
                {"thread_index": true_index},
            )
        )
        for method, candidate in [
            ("our_method", pair["our_method"]["stegotext"]),
            ("zlg", pair["zlg"]["stegotext"]),
            ("human", rng.choice(comments)),
        ]
    ]


# Public experiment interfaces; retain legacy helper names for compatibility.
standout_humans = _standout_humans
standout_pair_tasks = _standout_pair_tasks
task_base = _base
numbered = _numbered
post_fields = _post_fields
task_seed = _seed
