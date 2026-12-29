"""Verify the additional archived 32 KiB receiver offline, including repeated public inputs."""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from analyze_transport_eval import public_replies_from_sender, read_json_lines
from analyze_transport_validity import summarize
from redeliver_transport import insert_public_replies
from run_transport_eval import public_input, write_json
from run_transport_replications import digest
from transport_batch_answers import answers

from workflows.errors import DecodeUnexpectedError
from workflows.pipelines.transport import Observation, assemble_messages, observe_messages
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.transport_codec import TransportProfile

Row = dict[str, Any]
SEED = 27123268


def question_groups(visible: list[Row]) -> list[list[int]]:
    """Rebuild the assignment from public post membership, preserving every occurrence."""
    by_post = defaultdict(list)
    for position, row in enumerate(visible):
        by_post[row["post_id"]].append(position)
    rng = random.Random(SEED)
    posts = sorted(by_post)
    rng.shuffle(posts)
    for key in posts:
        rng.shuffle(by_post[key])
    return [
        [pos for key in posts[i : i + 16] for pos in by_post[key]] for i in range(0, len(posts), 16)
    ]


def _offers(trial: Path) -> list[list[int]]:
    calls = read_json_lines(trial / "sample-0000/calls.jsonl")
    successful = (r for r in calls if r["success"])
    choices = []
    with (trial / "turns.jsonl").open(encoding="utf-8") as turns:
        for record, line in zip(successful, turns, strict=True):
            if record["role"] != "receive":
                continue
            turn = json.loads(line)
            system = turn["system_message"]
            if (
                stable_hash(system) != record["system_prompt_hash"]
                or stable_hash(turn["user_prompt"]) != record["prompt_hash"]
            ):
                raise ValueError("Archived receiver turn changed")
            choices.append([t["idx"] for t in json.loads(system.partition("\n\n")[2])])
    return choices


def _choices(
    root: Path, trial: Path, visible: list[Row], reference: list[Row]
) -> tuple[list[Row], Row]:
    offers = _offers(trial)
    if not len(offers) == len(reference) == len(visible):
        raise ValueError("Inconsistent question counts")
    selected = {}
    seen = defaultdict(set)
    counts = Counter()
    for i, group in enumerate(question_groups(visible)):
        responses = answers(root, f"long-{i:02d}")
        counts.update(requests=1)
        for pos, response in zip(group, responses, strict=True):
            key = reference[pos]["key"]
            meta = response.metadata
            if meta["position"] != pos or meta["key"] != key or meta["options"] != offers[pos]:
                raise ValueError("Different text, candidate set or reply position")
            selected[pos] = {"key": key, "index": response.value}
            seen[key].add(response.value)
            counts.update(
                agreement=int(response.value == reference[pos]["index"]),
                redacted=int(meta["redacted"]),
            )
    counts.update(distinct=len(seen), different_repeats=sum(len(v) > 1 for v in seen.values()))
    return [selected[i] for i in range(len(reference))], dict(counts)


def occurrence_feed(
    snapshots: Path, sample: Path, visible: list[Row], profile: TransportProfile, manifest: Row
) -> list[Row]:
    # Only public fields survive this export. The reader never sees the sender journal.
    sender = json.loads((sample / "result.json").read_bytes())["sender"]
    by_post = defaultdict(list)
    for row in public_replies_from_sender(sample, sender):
        by_post[row["post_id"]].append({k: row[k] for k in ("body", "author", "parent_id")})
    posts = {}
    for name, fingerprint in manifest["snapshots"].items():
        path = snapshots / name
        if name != Path(name).name or digest(path) != fingerprint:
            raise ValueError("Changed source snapshot")
        post = public_input(
            json.loads(path.read_bytes()), profile, manifest["settings"]["angle_limit"]
        )
        insert_public_replies(post, by_post.pop(post["id"], []))
        posts[post["id"]] = post
    if by_post or len(posts) != len(manifest["snapshots"]):
        raise ValueError("Post roster changed")
    order = list(dict.fromkeys(r["post_id"] for r in visible))
    return [posts[k] for k in order + sorted(posts.keys() - set(order))]


class OrderedReader:
    """Bind each occurrence to its actual classification even when text and topics repeat."""

    def __init__(self, records: list[Row]):
        self.records = records
        self.position = 0

    def __call__(self, *, stego_text: str, angles: list[Row], strict_mode: bool) -> int | None:
        key = stable_hash([stego_text, angles, strict_mode])
        if not strict_mode or self.position == len(self.records):
            raise ValueError("Unexpected reader request")
        decision = self.records[self.position]
        if decision["key"] != key:
            raise ValueError("Different input at this occurrence")
        self.position += 1
        if decision.get("decoder_error"):
            raise DecodeUnexpectedError("Saved reader error")
        return decision["index"]


def observe_ordered(
    feed: list[Row], profile: TransportProfile, records: list[Row]
) -> list[Observation]:
    reader = OrderedReader(records)
    observations = observe_messages(reader, feed, "sender", profile)
    if len(observations) != len(records) or reader.position != len(records):
        raise ValueError("Some replies were not classified")
    return observations


def reproduce_observations(
    feed: list[Row], profile: TransportProfile, reference: list[Row], visible: list[Row]
) -> list[Observation]:
    """Check every original occurrence before substituting the alternate decisions."""
    original = observe_ordered(feed, profile, reference)
    for old, new in zip(visible, original, strict=True):
        if new.model_dump(exclude={"comment_id"}) != {
            k: v for k, v in old.items() if k != "comment_id"
        }:
            raise ValueError("Original observations do not reproduce on the public feed")
    return original


def audit(root: Path, prior: Path, *, for_loss: Path | None = None) -> Row:
    trial = prior / "thread-32k-live"
    sample = trial / "sample-0000"
    manifest = json.loads((trial / "manifest.json").read_bytes())
    profile = TransportProfile.model_validate(manifest["profile"])
    reference = read_json_lines(sample / "reception.jsonl")
    visible = json.loads((sample / "observations.json").read_bytes())["observations"]
    votes, counts = _choices(root, trial, visible, reference)
    feed = occurrence_feed(prior / "thread-main/posts", sample, visible, profile, manifest)
    original = reproduce_observations(feed, profile, reference, visible)
    local = assemble_messages(original, profile, "plain")
    alternate = observe_ordered(feed, profile, votes)
    reread = assemble_messages(alternate, profile, "plain")
    saved = json.loads((sample / "result.json").read_bytes())
    if saved["receiver"] != local:
        raise ValueError("Original reconstruction differs on the public feed")
    expected = {int(i): text for i, text in saved["expected"].items()}
    if set(expected) != {0, 1} or any(len(text.encode()) != 32768 for text in expected.values()):
        raise ValueError("Expected two original 32 KiB inputs")
    if [stable_hash(expected[i]) for i in range(2)] != manifest["payload_file_sha256"]:
        raise ValueError("Target files changed")
    counts["unchanged_packet"] = sum(
        a.packet == b.packet for a, b in zip(original, alternate, strict=True)
    )
    if for_loss is not None:
        # Restore emission order only after blind assembly, using the original occurrence join.
        by_id = {
            entry["comment_id"]: observed
            for entry, observed in zip(visible, alternate, strict=True)
        }
        replies = public_replies_from_sender(sample, saved["sender"])
        if len(by_id) != len(visible) or set(by_id) != {r["id"] for r in replies}:
            raise ValueError("Ambiguous correspondence to published replies")
        ordered = [by_id[r["id"]] for r in replies]
        if any(o.post_id != r["post_id"] for o, r in zip(ordered, replies, strict=True)):
            raise ValueError("Public post changed while reconstructing emission order")
        if assemble_messages(ordered, profile, "plain") != reread:
            raise ValueError("Alternate assembly depends on reply order")
        write_json(for_loss, {"observations": [item.model_dump() for item in ordered]})
    return {
        "comparison": counts,
        "local": summarize(local, expected),
        "luna": summarize(reread, expected),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--prior-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--for-loss", type=Path, help="Local alternate decisions in emission order")
    args = parser.parse_args()
    write_json(args.output, audit(args.root, args.prior_dir, for_loss=args.for_loss))
