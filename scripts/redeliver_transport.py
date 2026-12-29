"""Run a fresh receiver on exported public replies, with optional post loss.

The input contains the public post roster, angle and routing configuration,
and visible replies only. There are no frame references or expected payloads.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from run_transport_eval import (
    LocalEvaluationLLM,
    TrialJournal,
    configure_local_eval,
    evaluation_code_hashes,
    public_input,
    write_json,
)

from workflows.pipelines.decode import DecodePipeline
from workflows.pipelines.receiver import ReceiverPipeline
from workflows.pipelines.stego_comment_tree import append_comment_to_tree_with_flag
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.transport_codec import TransportProfile

Row = dict[str, Any]


class FreshReceiverLLM(LocalEvaluationLLM):
    """Resume only this receiver's own previously completed model turns."""

    def __init__(self, args: argparse.Namespace):
        super().__init__(args.run_dir / "calls.jsonl", "redelivery")
        self.journal = TrialJournal(args, args.run_dir / "receiver_turns.jsonl")

    def call_llm(self, *args: Any, **kwargs: Any) -> str:
        key = stable_hash([args, kwargs, self.limit])
        if (cached := self.journal.previous(key)) is not None:
            return cached["text"]
        text = super().call_llm(*args, **kwargs)
        self.journal.record(key, {"text": text})
        return text


def _source(directory: Path, name: str, digest: str, limit: int, profile: TransportProfile) -> Row:
    if name != Path(name).name or not name.endswith(".json"):
        raise ValueError("Invalid snapshot name")
    raw = (directory / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Snapshot changed: {name}")
    return public_input(json.loads(raw), profile, limit)


def insert_public_replies(post: Row, rows: list[Row]) -> None:
    for row in rows:
        # Keep the platform's parent link. Discard the original reply's ID,
        # time and all other fields before it reaches the live receiver.
        reply = {k: row[k] for k in ("author", "body", "parent_id")}
        reply["replies"] = []
        comments, ok = append_comment_to_tree_with_flag(
            post.get("comments") or [], reply, reply["parent_id"]
        )
        if not ok:
            raise ValueError("Historical parent not found")
        post["comments"] = comments


def _feed(args: argparse.Namespace, data: Row) -> tuple[list[Row], list[str]]:
    rng = random.Random(args.seed)
    profile = TransportProfile.model_validate(data["profile"])
    snapshot_ids = data.get("snapshot_ids", {})
    if args.omit_sources and (
        snapshot_ids.keys() != data["snapshots"].keys()
        or len(set(snapshot_ids.values())) != len(snapshot_ids)
    ):
        raise ValueError("Re-export the public replies with a complete snapshot ID index")
    by_post: dict[str, list[Row]] = defaultdict(list)
    for row in data["replies"]:
        by_post[row["post_id"]].append(row)
    dropped = sorted(rng.sample(sorted(by_post), args.drop_posts))
    excluded = set(dropped)
    posts = []
    for name, digest in sorted(data["snapshots"].items()):
        if args.omit_sources and snapshot_ids[name] in excluded:
            by_post.pop(snapshot_ids[name])
            continue
        post = _source(args.angles_dir, name, digest, data["angle_limit"], profile)
        if name in snapshot_ids and snapshot_ids[name] != post["id"]:
            raise ValueError("The snapshot ID index disagrees with a visible post")
        replies = by_post.pop(post["id"], [])
        if post["id"] not in excluded:
            rng.shuffle(replies)
            insert_public_replies(post, replies)
        posts.append(post)
    if by_post:
        raise ValueError("The feed contains unknown posts")
    rng.shuffle(posts)
    return posts, dropped


def _run(args: argparse.Namespace) -> None:
    data = json.loads(args.public_replies.read_bytes())
    profile = TransportProfile.model_validate(data["profile"])
    feed, dropped = _feed(args, data)
    post_roster = (
        list(data["snapshot_ids"].values())
        if args.omit_sources and profile.addressing == "roster"
        else None
    )
    semantic_first = getattr(args, "semantic_first", False)
    plan = {
        "feed_sha256": stable_hash(data),
        "dropped": dropped,
        "model": args.model,
        "seed": args.seed,
        "omit_sources": args.omit_sources,
        "sender": args.sender,
        "semantic_first": semantic_first,
        "code_sha256": evaluation_code_hashes(),
        "redelivery_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    path = args.run_dir / "redelivery.json"
    if path.exists() and json.loads(path.read_bytes()) != plan:
        raise ValueError("Inputs changed. Use a new run directory.")
    write_json(path, plan)
    adapter = FreshReceiverLLM(args)
    receiver = ReceiverPipeline(decode=DecodePipeline(llm=adapter))
    result = receiver.run_messages(
        feed,
        args.sender,
        profile=profile,
        payload_transform="plain",
        post_roster=post_roster,
        semantic_first=semantic_first,
    )
    adapter.journal.check_complete()
    for message in result["messages"]:
        if message["succeeded"]:
            text = message["payload"].encode()
            (args.run_dir / f"recovered-{message['stream_id']}.txt").write_bytes(text)
    write_json(args.run_dir / "receiver.json", result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-replies", type=Path, required=True)
    parser.add_argument("--angles-dir", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--sender", default="sender")
    parser.add_argument("--seed", type=int, default=4181)
    parser.add_argument(
        "--semantic-first",
        action="store_true",
        help="Try the semantic and lexical ranker before requesting strict classifications",
    )
    parser.add_argument(
        "--drop-posts", type=int, default=0, help="Omit the replies on N participating posts"
    )
    parser.add_argument(
        "--omit-sources",
        action="store_true",
        help="Skip the source snapshots too. Roster mode retains only their public IDs.",
    )
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.set_defaults(prompt_style="anchored")
    args = parser.parse_args()
    if args.drop_posts < 0 or (args.until and args.until.tzinfo is None):
        parser.error("Use a nonnegative post count and include a timezone with --until")
    data = json.loads(args.public_replies.read_bytes())
    args.context_topic_bits = TransportProfile.model_validate(data["profile"]).context_topic_bits
    configure_local_eval(args)
    _run(args)


if __name__ == "__main__":
    main()
