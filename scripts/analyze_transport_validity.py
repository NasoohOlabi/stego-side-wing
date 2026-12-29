"""Replay the matching receiver inputs, then compare releases against the assigned files.

The model is never contacted here. Unknown or ambiguous decisions fail
closed, so paired counterfactuals cannot silently substitute a classifier.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import uuid4

from analyze_transport_eval import read_json_lines
from loguru import logger
from pydantic import BaseModel, ConfigDict
from run_transport_eval import write_json
from run_transport_interventions import edit_cases
from run_transport_replications import Assignment, assignments, settings
from transport_validity_inputs import (
    CHANGES,
    PROFILE,
    Panel,
    Reply,
    make_feed,
    panel_inputs,
    public_replies,
    shortened,
)

from workflows.errors import DecodeUnexpectedError
from workflows.pipelines.transport import assemble_messages, observe_messages
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.stego_codec import (
    flatten_nested_angles,
    recoverable_selection_channel_capacity,
)
from workflows.utils.text_utils import flatten_comments

Row = dict[str, Any]


class Decision(BaseModel):
    """Minimal replay record for one validated strict classifier input."""

    model_config = ConfigDict(frozen=True)
    key: str
    index: int | None
    decoder_error: bool = False


def decision_map(records: Iterable[Row]) -> dict[str, Decision]:
    seen: dict[str, Decision] = {}
    for record in records:
        vote = Decision.model_validate(record)
        if seen.setdefault(vote.key, vote) != vote:
            raise ValueError("Identical classifier inputs have conflicting recorded decisions")
    return seen


class StrictReplay:
    """Return only the model decision for the exact text, topic list and strict flag."""

    def __init__(self, votes: dict[str, Decision]):
        self.log = logger.bind(component="StrictReplay")
        self.votes = votes
        self.seen: Counter[str] = Counter()

    def __call__(self, *, stego_text: str, angles: list[Row], strict_mode: bool) -> int | None:
        key = stable_hash([stego_text, angles, strict_mode])
        if not strict_mode or key not in self.votes:
            raise ValueError("No matching strict decision")
        vote = self.votes[key]
        self.seen[key] += 1
        if vote.decoder_error:
            raise DecodeUnexpectedError("Previously recorded decoder error")
        return vote.index


def replay(
    panel: Panel,
    feed: list[Row],
    votes: dict[str, Decision],
    *,
    frozen: bool = False,
    match: list[Row] | None = None,
) -> Row:
    classifier = StrictReplay(votes)
    observed = observe_messages(
        classifier,
        feed,
        "sender",
        PROFILE,
        post_roster=sorted(panel.posts),
        source_posts=list(panel.posts.values()) if frozen else None,
    )
    if match is not None and classifier.seen != Counter(row["key"] for row in match):
        raise ValueError("A replay did not use every recorded classifier decision exactly once")
    return assemble_messages(observed, PROFILE, "plain")


def summarize(result: Row, expected: dict[int, str]) -> Row:
    """Check individual releases even if the overall batch is incomplete."""
    messages = result["messages"]
    released = {m["stream_id"]: m["payload"] for m in messages if m["succeeded"]}
    matched = sorted(k for k, v in released.items() if expected.get(k) == v)
    return {
        "observed": result["observed_replies"],
        "valid": result["valid_packets"],
        "released": len(released),
        "correct": len(matched),
        "matched": matched,
        "wrong": len(released) - len(matched),
        "complete": released == expected if expected else None,
        "conflicts": sum(m["conflicting_frames"] for m in messages),
        "duplicates": sum(m["duplicate_frames"] for m in messages),
        "erasures": sum(m["erased_bytes"] for m in messages),
        "corrections": sum(m["corrected_bytes"] for m in messages),
        "errors": dict(Counter(m["error"] for m in messages if m["error"])),
        "rejected": result["rejections"],
    }


def conversation_changes(
    panel: Panel, replies: list[Reply], votes: dict[str, Decision]
) -> dict[str, Row]:
    outcomes = {}
    for kind in CHANGES:
        for count in (7, 14, 28):
            feed = make_feed(panel, replies, change=kind, affected=count)
            label = f"{kind}_{count}"
            live = replay(panel, feed, votes)
            frozen = replay(panel, feed, votes, frozen=True)
            visible = sum(
                row.get("author") == "sender"
                for post in feed
                for row in flatten_comments(post["comments"])
            )
            if frozen["observed_replies"] != visible or live["observed_replies"] > visible:
                raise ValueError("Receiver coverage disagrees with visible replies")
            outcomes[label] = live
            outcomes[f"{label}_frozen"] = frozen
    return outcomes


def wider_parents(panel: Panel) -> set[str]:
    """Find source trees in which appending the held root adds a parent-selection bit."""
    grown: set[str] = set()
    for key, post in panel.posts.items():
        changed = {**post, "comments": [*post["comments"], panel.held[key][0]]}
        if recoverable_selection_channel_capacity(changed) > recoverable_selection_channel_capacity(
            post
        ):
            grown.add(key)
    return grown


def append_diagnostic(
    panel: Panel, replies: list[Reply], votes: dict[str, Decision], outcomes: dict[str, Row]
) -> Row:
    """Split the append condition by whether a thread crosses a selection-width boundary."""
    grown = wider_parents(panel)
    original = make_feed(panel, replies)
    appended = make_feed(panel, replies, change="append", affected=len(panel.posts))
    changed = {p["id"]: p for p in appended}
    narrow_only = [p if p["id"] in grown else changed[p["id"]] for p in original]
    wide_only = [changed[p["id"]] if p["id"] in grown else p for p in original]
    return {
        "wider_posts": len(grown),
        "wider_replies": sum(reply.post_id in grown for reply in replies),
        "stable_only_matches_baseline": int(
            replay(panel, narrow_only, votes) == outcomes["baseline"]
        ),
        "wider_only_matches_append": int(replay(panel, wide_only, votes) == outcomes["append_28"]),
    }


def ordinary_activity(
    panel: Panel, replies: list[Reply], original: list[Row], directory: Path
) -> tuple[dict[str, Row], dict[str, Row]]:
    records = read_json_lines(directory / "reception.jsonl")
    ordinary = make_feed(panel, panel.controls(4))
    control = replay(panel, ordinary, decision_map(records), match=records)
    if control != json.loads((directory / "result.json").read_bytes())["receiver"]:
        raise ValueError("Fresh negative control disagrees with its replay")
    mixed = {}
    for count in (1, 2, 4):
        feed = make_feed(panel, replies + panel.controls(count))
        mixed[f"mixed_{count}"] = replay(panel, feed, decision_map([*original, *records]))
    return {"ordinary": control}, mixed


def _verify_pairs(directory: Path, panel: Panel, replies: list[Reply]) -> list[Row]:
    fresh = json.loads((directory / "result.json").read_bytes())["pairs"]
    votes = read_json_lines(directory / "reception.jsonl")
    for case, record, vote in zip(edit_cases(panel, replies), fresh, votes, strict=True):
        angles = flatten_nested_angles(panel.posts[case.post_id])
        expected = stable_hash([case.text, angles, True])
        if record["pair"] != case.pair or record["arm"] != case.arm or record["key"] != expected:
            raise ValueError("Wrong pairing or changed classifier text")
        if Decision.model_validate(record) != Decision.model_validate(vote):
            raise ValueError("Edited classification does not match the live journal")
    return fresh


def _paired_changes(pairs: list[Row], original: dict[str, Decision]) -> Row:
    before = {r["pair"]: r for r in pairs if r["arm"] == "original"}
    after = {r["pair"]: r for r in pairs if r["arm"] == "short"}
    if before.keys() != after.keys() or 2 * len(before) != len(pairs):
        raise ValueError("Unpaired classifications")
    counts: Counter[str] = Counter()
    for i, row in before.items():
        first, second = row["index"], after[i]["index"]
        counts["pairs"] += 1
        counts["repeat_changed"] += original[row["key"]].index != first
        counts["both_valid"] += first is not None and second is not None
        counts["changed"] += first != second
        counts["numeric_switch"] += first is not None and second is not None and first != second
        counts["unclassified_before"] += first is None
        counts["unclassified_after"] += second is None
    return dict(counts)


def reply_changes(
    panel: Panel,
    replies: list[Reply],
    original: dict[str, Decision],
    directory: Path,
    *,
    reclassified: list[Decision] | None = None,
) -> tuple[dict[str, Row], Row]:
    """Keep the original pairing fixed when scoring a second reader on the same edits."""
    fresh = _verify_pairs(directory, panel, replies)
    if reclassified is not None:
        for record, vote in zip(fresh, reclassified, strict=True):
            if record["key"] != vote.key:
                raise ValueError("Alternate reader received different classifier inputs")
            record.update(vote.model_dump())
    outcomes = {}
    for arm in ("original", "short"):
        votes = decision_map(r for r in fresh if r["arm"] == arm)
        changed = list(replies)
        if arm == "short":
            for i in {r["pair"] for r in fresh}:
                changed[i] = replies[i].model_copy(update={"body": shortened(replies[i].body)})
        outcomes[f"reply_{arm}"] = replay(panel, make_feed(panel, changed), {**original, **votes})
    return outcomes, _paired_changes(fresh, original)


def _check_baseline(
    directory: Path, spec: Assignment, baseline: Row, expected: dict[int, str]
) -> None:
    manifest = json.loads((directory.parent / "manifest.json").read_bytes())
    original = json.loads((directory / "result.json").read_bytes())
    if manifest["profile"] != PROFILE.model_dump() or manifest["settings"] != {
        **settings(),
        "seed": spec.seed,
    }:
        raise ValueError("Baseline batch was run with other settings")
    if manifest["snapshots"] != {k + ".json": v["prepared_sha256"] for k, v in spec.posts.items()}:
        raise ValueError("Baseline used other posts")
    if original["receiver"] != baseline:
        raise ValueError("Public replay disagrees with the original receiver")
    if {int(k): v for k, v in original["expected"].items()} != expected:
        raise ValueError("Unexpected assigned files")
    if original["exact"] != summarize(baseline, expected)["complete"]:
        raise ValueError("File verification disagrees with receiver")
    released = {
        f"recovered-{m['stream_id']}.txt": m["payload"].encode()
        for m in baseline["messages"]
        if m["succeeded"]
    }
    if {p.name: p.read_bytes() for p in directory.glob("recovered-*.txt")} != released:
        raise ValueError("Released files disagree with the receiver record")


def analyze_batch(root: Path, key: str, spec: Assignment) -> Row:
    panel = panel_inputs(root, key, spec)
    replies = public_replies(root, key)
    directory = root / "replication" / key / "sample-0000"
    records = read_json_lines(directory / "reception.jsonl")
    votes = decision_map(records)
    baseline = replay(panel, make_feed(panel, replies), votes, match=records)
    expected = {
        i: (root / "panels" / key / f"input-{i}.txt").read_bytes().decode() for i in range(2)
    }
    _check_baseline(directory, spec, baseline, expected)
    positive = {"baseline": baseline, **conversation_changes(panel, replies, votes)}
    negative = {"empty": replay(panel, make_feed(panel, []), {})}
    pairs = {}
    if (root / "ordinary" / key / "result.json").exists():
        control, mixed = ordinary_activity(panel, replies, records, root / "ordinary" / key)
        positive.update(mixed)
        negative.update(control)
    if (root / "edits" / key / "result.json").exists():
        edited, pairs = reply_changes(panel, replies, votes, root / "edits" / key)
        positive.update(edited)
    return {
        "domain": spec.domain,
        "pairs": pairs,
        "append_check": append_diagnostic(panel, replies, votes, positive),
        "outcomes": {
            **{k: summarize(v, expected) for k, v in positive.items()},
            **{k: summarize(v, {}) for k, v in negative.items()},
        },
    }


def main() -> None:
    os.environ.update(WORKFLOW_CONTEXT_SAMPLER="post_level_v1", WORKFLOW_PAYLOAD_TRANSFORM="plain")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--batches", nargs="+", type=int)
    args = parser.parse_args()
    specs = assignments(args.root)
    keys = [f"batch-{i:02d}" for i in args.batches] if args.batches else list(specs)
    out = args.root / "analysis"
    out.mkdir(exist_ok=True)
    log = logger.bind(component="TransportValidity", trace_id=uuid4().hex)
    for key in keys:
        result = analyze_batch(args.root, key, specs[key])
        write_json(out / f"{key}.json", result)
        log.info("public_replay_graded", batch=key)


if __name__ == "__main__":
    main()
