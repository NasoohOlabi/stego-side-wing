"""Pure comment-tree helpers used while assembling a stego encode artifact.

Split out of ``stego.py`` (plan step 3.2): none of these depend on ``StegoPipeline``
state, an LLM, or the backend -- they only shape/read the ``comments`` tree and the
``post_augmentation`` selection-embedding result.
"""

import json
from typing import Any

from workflows.contracts import PostAugmentation


def clone_post(post: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(post))


def append_comment_to_tree(
    comments: list[dict[str, Any]],
    comment: dict[str, Any],
    parent_id: str | None,
) -> list[dict[str, Any]]:
    updated, _ = append_comment_to_tree_with_flag(comments, comment, parent_id)
    return updated


def append_comment_to_tree_with_flag(
    comments: list[dict[str, Any]],
    comment: dict[str, Any],
    parent_id: str | None,
) -> tuple[list[dict[str, Any]], bool]:
    if not parent_id:
        return [*comments, comment], True
    updated = _with_reply(comments, comment, parent_id.removeprefix("t1_"))
    return (updated, True) if updated is not None else (list(comments), False)


def _with_reply(
    comments: list[dict[str, Any]], comment: dict[str, Any], target: str
) -> list[dict[str, Any]] | None:
    """Copy the matching path once, leaving the input tree untouched."""
    for i, node in enumerate(comments):
        replies = node.get("replies") or []
        if target and str(node.get("id") or "").removeprefix("t1_") == target:
            children = [*replies, comment]
        elif replies:
            children = _with_reply(replies, comment, target)
            if children is None:
                continue
        else:
            continue
        updated = comments.copy()
        updated[i] = {**node, "replies": children}
        return updated
    return None


def planned_parent_id(post_augmentation: PostAugmentation) -> str | None:
    chain = post_augmentation.get("commentEmbedding", {}).get("pickedCommentChain", [])
    if not isinstance(chain, list) or not chain:
        return None
    parent_id = chain[-1].get("id")
    return str(parent_id) if isinstance(parent_id, str) and parent_id else None


def author_matches(comment: dict[str, Any], sender_user_id: str) -> bool:
    uid = sender_user_id.strip()
    if not uid:
        return False
    author = comment.get("author")
    if isinstance(author, str) and author.strip() == uid:
        return True
    author_id = comment.get("author_id")
    return bool(isinstance(author_id, str) and author_id.strip() == uid)


def build_pre_sender_post_all(post: dict[str, Any], sender_user_id: str) -> dict[str, Any]:
    clone = dict(post)
    clone["comments"] = _remove_sender_comments(post.get("comments", []), sender_user_id)
    return clone


def _remove_sender_comments(comments: Any, sender_user_id: str) -> list[dict[str, Any]]:
    if not isinstance(comments, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in comments:
        if not isinstance(raw, dict):
            continue
        if author_matches(raw, sender_user_id):
            continue
        node = dict(raw)
        node["replies"] = _remove_sender_comments(raw.get("replies", []), sender_user_id)
        out.append(node)
    return out
