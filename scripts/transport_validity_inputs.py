"""Public views for matched experiments. Keep the sender's private records out of reception."""

from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

from analyze_transport_eval import public_replies_from_sender
from pydantic import BaseModel, ConfigDict, Field
from redeliver_transport import insert_public_replies
from run_transport_eval import write_json
from run_transport_replications import Assignment

from workflows.utils.comment_overlap import CommentIndex
from workflows.utils.stego_codec import flatten_nested_angles
from workflows.utils.text_utils import flatten_comments
from workflows.utils.transport_codec import TransportProfile

Row = dict[str, Any]
Change = Literal["none", "append", "prepend", "reverse", "edit_source", "delete"]
CHANGES: tuple[Change, ...] = ("append", "prepend", "reverse", "edit_source", "delete")
PROFILE = TransportProfile(
    data_bytes=16,
    parity_bytes=12,
    addressing="roster",
    sequence_bits=1,
    stream_bits=1,
    fragment_bits=4,
)


class Reply(BaseModel):
    """Visible text and routing information without a sender audit or unique reply ID."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    post_id: str = Field(min_length=1)
    parent_id: str | None
    body: str = Field(min_length=1)

    @classmethod
    def from_row(cls, post_id: str, row: Row) -> Reply:
        parent = row.get("parent_id")
        if parent in ("", post_id, f"t3_{post_id}"):
            parent = None
        if parent:
            parent = parent.removeprefix("t1_")
        return cls(post_id=post_id, parent_id=parent, body=row["body"])


class Panel(BaseModel):
    """An agreed snapshot and historical controls, with no message or target fields."""

    posts: dict[str, Row]
    held: dict[str, list[Row]]
    seed: int

    def order(self) -> list[str]:
        ids = sorted(self.posts)
        random.Random(f"changes/{self.seed}").shuffle(ids)
        return ids

    def controls(self, count: int) -> list[Reply]:
        if not 0 <= count <= 4:
            raise ValueError("Invalid number of ordinary replies")
        result = []
        for key in sorted(self.posts):
            held = list(self.held[key])
            random.Random(f"control/{self.seed}/{key}").shuffle(held)
            result.extend(Reply.from_row(key, r) for r in held[:count])
        return result


def _normalized(text: str) -> str:
    return " ".join(text.casefold().split())


def check_holdouts(post: Row, holds: list[Row]) -> None:
    key = post["id"]
    comments = flatten_comments(post["comments"])
    ids = {f"t1_{c['id']}" for c in comments} | {f"t3_{key}"}
    if (
        len(holds) != 4
        or len({c["id"] for c in holds}) != 4
        or holds[0]["parent_id"] != f"t3_{key}"
    ):
        raise ValueError("Need four distinct controls, including one root")
    if any(c["parent_id"] not in ids or f"t1_{c['id']}" in ids or c.get("replies") for c in holds):
        raise ValueError("A held-out reply or its parent is misplaced")
    bodies = [_normalized(c["body"]) for c in comments]
    index = CommentIndex(bodies)
    if any(index.match(h["body"]).exact for h in holds):
        raise ValueError("Held-out text duplicates the source")
    for topic in flatten_nested_angles(post):
        quote = _normalized(topic["source_quote"])
        if not quote or not any(quote in body for body in bodies):
            raise ValueError("Topic has no source quote in the retained tree")


def panel_inputs(root: Path, key: str, spec: Assignment) -> Panel:
    panel = root / "panels" / key
    spec.verify(panel)
    held = json.loads((panel / "controls.json").read_bytes())
    posts = {k: json.loads((panel / "posts" / f"{k}.json").read_bytes()) for k in spec.posts}
    if posts.keys() != held.keys() or any(k != row["id"] for k, row in posts.items()):
        raise ValueError("Snapshot IDs disagree")
    for post_id, post in posts.items():
        check_holdouts(post, held[post_id])
    return Panel(posts=posts, held=held, seed=spec.seed)


def export_replies(root: Path, key: str, spec: Assignment) -> list[Reply]:
    """The only sender-side join. Shuffle and strip all non-public fields before export."""
    sample = root / "replication" / key / "sample-0000"
    sender = json.loads((sample / "result.json").read_bytes())["sender"]
    if sender["profile"] != PROFILE.model_dump() or sender["planned_frames"] != 112:
        raise ValueError("Different transport profile or planned workload")
    rows = [Reply.from_row(r["post_id"], r) for r in public_replies_from_sender(sample, sender)]
    if len(rows) != sender["emitted_frames"] or any(row.post_id not in spec.posts for row in rows):
        raise ValueError("Public reply count or post IDs disagree")
    random.Random(f"export/{spec.seed}").shuffle(rows)
    out = root / "public" / f"{key}.json"
    out.parent.mkdir(exist_ok=True)
    data = {"replies": [r.model_dump() for r in rows]}
    if out.exists() and json.loads(out.read_bytes()) != data:
        raise ValueError("Public replies changed")
    if not out.exists():
        write_json(out, data)
    return rows


def public_replies(root: Path, key: str) -> list[Reply]:
    raw = json.loads((root / "public" / f"{key}.json").read_bytes())
    return [Reply.model_validate(c) for c in raw["replies"]]


def shortened(text: str) -> str:
    words = text.split()
    return " ".join(words[: max(1, len(words) // 2)])


def change_roots(roots: list[Row], hold: Row, change: Change) -> list[Row]:
    """Apply one change to the source before reinserting surviving public replies."""
    match change:
        case "none":
            return roots
        case "append":
            return [*roots, hold]
        case "prepend":
            return [hold, *roots]
        case "reverse":
            return list(reversed(roots))
        case "edit_source":
            return [{**roots[0], "body": shortened(roots[0]["body"])}, *roots[1:]]
        case "delete":
            return roots[1:]
        case _:
            raise ValueError("Unknown conversation change")


def make_feed(
    panel: Panel, replies: list[Reply], *, change: Change = "none", affected: int = 0
) -> list[Row]:
    changed = set(panel.order()[:affected])
    by_post: dict[str, list[Row]] = defaultdict(list)
    for reply in replies:
        if reply.post_id not in panel.posts:
            raise ValueError("Unknown public post")
        by_post[reply.post_id].append({**reply.model_dump(), "author": "sender"})
    feed = []
    rng = random.Random(f"public/{panel.seed}")
    for key in sorted(panel.posts):
        post = panel.posts[key]
        active = change if key in changed else "none"
        roots = change_roots(post["comments"], panel.held[key][0], active)
        live = {**post, "comments": roots}
        keep = {None, *(c["id"] for c in flatten_comments(roots))}
        visible = [r for r in by_post[key] if r["parent_id"] in keep]
        if active != "delete" and len(visible) != len(by_post[key]):
            raise ValueError("A public reply is missing its original parent")
        rng.shuffle(visible)
        insert_public_replies(live, visible)
        feed.append(live)
    rng.shuffle(feed)
    return feed
