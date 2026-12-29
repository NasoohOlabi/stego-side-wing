"""Score completed local transport trials. Loss replays make no model calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from services.transport_evaluation import (  # noqa: E402
    BehaviorSample,
    behavior_summary,
    loss_sweep,
    telemetry_payload,
    thread_reuse,
)
from workflows.pipelines.transport import Observation, assemble_messages  # noqa: E402
from workflows.utils.transport_codec import (  # noqa: E402
    TransportProfile,
    encode_packets,
    transport_body,
)

Row = dict[str, Any]


def read_json(path: Path) -> Row:
    return json.loads(path.read_text(encoding="utf-8"))


def read_json_lines(path: Path) -> list[Row]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_json(path: Path, data: Row) -> None:
    temporary = path.with_suffix(".partial")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def public_replies_from_sender(sample: Path, sender: Row) -> list[Row]:
    emitted = [f for f in sender["frames"] if f["comment_id"] is not None]
    accepted = [row for row in read_json_lines(sample / "generation.jsonl") if row["succeeded"]]
    replies = []
    for frame, row in zip(emitted, accepted, strict=True):
        attempt = frame["attempts"][-1]
        if attempt["post_id"] != row["post_id"]:
            raise ValueError("Generation journal and public feed do not agree")
        replies.append(
            {
                "post_id": row["post_id"],
                "parent_id": attempt["parent_id"],
                "id": frame["comment_id"],
                "body": row["stego_text"],
                "created_utc": datetime.fromisoformat(row["utc"]).timestamp(),
                "author": sender["sender_user_id"],
                "replies": [],
            }
        )
    return replies


def _contextualize(post: Row, comment: Row, bodies: dict[str, str]) -> BehaviorSample:
    parent = str(comment.get("parent_id") or "")
    root = parent in {"", str(post["id"]), f"t3_{post['id']}"}
    title = str(post.get("title") or "")
    return BehaviorSample(
        post_id=str(post["id"]),
        body=comment["body"],
        title=title,
        parent_body=title if root else bodies.get(parent.removeprefix("t1_"), ""),
        is_root=root,
        created_utc=comment.get("created_utc"),
    )


def observed_comments(post: Row) -> list[Row]:
    """Some archives retain the tree but omit parent and author fields."""
    rows: list[Row] = []
    stack = [(node, f"t3_{post['id']}") for node in reversed(post.get("comments") or [])]
    while stack:
        node, parent = stack.pop()
        if not isinstance(node, dict):
            continue
        rows.append({**node, "parent_id": node.get("parent_id") or parent})
        key = str(node.get("id") or "").removeprefix("t1_")
        stack.extend((child, f"t1_{key}") for child in reversed(node.get("replies") or []))
    return rows


def is_usable_comment(comment: Row) -> bool:
    body = comment.get("body")
    return (
        isinstance(body, str)
        and bool(body.strip())
        and body.strip() not in {"[removed]", "[deleted]"}
        and comment.get("author") not in {"AutoModerator", "[deleted]"}
    )


def _controls(
    post: Row, rows: list[Row], rng: random.Random, histories: dict[str, list[BehaviorSample]]
) -> tuple[dict[str, BehaviorSample], list[BehaviorSample], Counter[str]]:
    comments = observed_comments(post)
    bodies = {
        str(c["id"]).removeprefix("t1_"): str(c.get("body") or "") for c in comments if c.get("id")
    }
    generated = {c["id"]: _contextualize(post, c, bodies) for c in rows}
    buckets: dict[bool, list[BehaviorSample]] = defaultdict(list)
    for c in comments:
        if not is_usable_comment(c):
            continue
        sample = _contextualize(post, c, bodies)
        buckets[sample.is_root].append(sample)
        account = c.get("author_fullname") or c.get("author")
        if account and sample.created_utc is not None:
            histories[str(account)].append(sample)
    matched: list[BehaviorSample] = []
    for root, n in Counter(c.is_root for c in generated.values()).items():
        matched.extend(rng.sample(buckets[root], min(n, len(buckets[root]))))
    reuse = thread_reuse([*buckets[True], *buckets[False]], list(generated.values()), matched)
    return generated, matched, reuse


def _account_controls(histories: dict[str, list[BehaviorSample]]) -> Row:
    values = [
        behavior_summary(sorted(rows, key=lambda r: r.created_utc or 0))
        for rows in histories.values()
        if len(rows) >= 5
    ]
    report: Row = {"accounts_with_at_least_five_comments": len(values)}
    for key in (
        "replies",
        "distinct_posts",
        "max_replies_per_post",
        "post_switch_fraction",
        "median_title_jaccard_on_switch",
        "median_interval_seconds",
        "median_words",
    ):
        observations = [row[key] for row in values if row[key] is not None]
        report[key] = median(observations) if observations else None
    return report


def _behavior(
    manifest: Row, angles_dir: Path, replies: list[Row], seed: int
) -> tuple[Row, dict[str, str]]:
    selected: dict[str, list[Row]] = defaultdict(list)
    for row in replies:
        selected[row["post_id"]].append(row)
    histories: dict[str, list[BehaviorSample]] = defaultdict(list)
    generated: dict[str, BehaviorSample] = {}
    controls: list[BehaviorSample] = []
    reuse: Counter[str] = Counter()
    snapshot_ids: dict[str, str] = {}
    rng = random.Random(seed)
    for name, digest in manifest["snapshots"].items():
        raw = (angles_dir / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Source snapshot changed: {name}")
        post = json.loads(raw)
        snapshot_ids[name] = str(post["id"])
        if post["id"] in selected:
            samples, matched, shared = _controls(post, selected[post["id"]], rng, histories)
            reuse.update(shared)
            generated.update(samples)
            controls.extend(matched)
    return {
        "generated": behavior_summary([generated[row["id"]] for row in replies]),
        "matched_post_and_root_status": behavior_summary(controls, chronological=False),
        "historical_account_medians": _account_controls(histories),
        "thread_reuse": dict(reuse),
    }, snapshot_ids


def _model_cost(rows: list[Row]) -> Row:
    return {
        "requests": len(rows),
        "by_role": dict(Counter(row["role"] for row in rows)),
        "failed_requests": sum(not row["success"] for row in rows),
        "length_finishes": sum(row["finish_reason"] == "length" for row in rows),
        "prompt_tokens": sum(row["prompt_tokens"] or 0 for row in rows),
        "completion_tokens": sum(row["completion_tokens"] or 0 for row in rows),
        "request_ms": sum(row["elapsed_ms"] or 0 for row in rows),
    }


def _frame_score(
    sent: Row, ordered: list[Observation], expected: dict[int, str], profile: TransportProfile
) -> Row:
    # Private plan joined only after receiver decisions, for scoring.
    reference = {
        key: encode_packets(
            text,
            key,
            profile,
            stream_count=sent.get("message_count", 1),
            compress=sent.get("compression_requested", False),
        )
        for key, text in expected.items()
    }
    generation = [f for f in sent["frames"] if f["comment_id"] is not None]
    correct = 0
    for frame, row in zip(generation, ordered, strict=True):
        packet = reference[frame["stream_id"]][frame["sequence"]]
        correct += int(row.packet == packet)
    return {
        "attempts": sum(len(frame["attempts"]) for frame in sent["frames"]),
        "planned": len(sent["frames"]),
        "emitted": len(ordered),
        "correct": correct,
        "misread": sum(row.packet is not None for row in ordered) - correct,
        "unreadable": sum(row.packet is None for row in ordered),
        "selection_bits": sum(f["attempts"][-1]["capacity"] for f in generation),
    }


def analyze_sample(sample: Path, angles_dir: Path, manifest: Row, trials: int) -> Row:
    result = read_json(sample / "result.json")
    profile = TransportProfile.model_validate(manifest["profile"])
    seed = int(manifest["settings"]["seed"]) + int(sample.name.split("-")[-1])
    expected = {int(k): v for k, v in result["expected"].items()}
    public = public_replies_from_sender(sample, result["sender"])
    observations = [
        Observation.model_validate(row)
        for row in read_json(sample / "observations.json")["observations"]
    ]
    if assemble_messages(observations, profile, "plain") != result["receiver"]:
        raise ValueError("Observation replay disagrees with the live receiver")
    by_id = {obs.comment_id: obs for obs in observations}
    ordered = [by_id[comment["id"]] for comment in public]
    if len(ordered) != len(observations) or len(by_id) != len(ordered):
        raise ValueError("Public replies and observations are not one-to-one")
    summary = _summary(result, sample, ordered, expected, profile)
    summary["behavior"], snapshot_ids = _behavior(manifest, angles_dir, public, seed)
    if profile.addressing == "roster" and len(snapshot_ids) != result["sender"]["eligible_posts"]:
        raise ValueError("The snapshot list does not match the eligible post roster")
    write_json(
        sample / "public_replies.json",
        {
            "profile": manifest["profile"],
            "snapshots": manifest["snapshots"],
            "snapshot_ids": snapshot_ids,
            "angle_limit": manifest["settings"]["angle_limit"],
            "replies": public,
        },
    )
    losses = loss_sweep(ordered, profile, expected, seed=seed, trials=trials)
    summary["loss"] = [p.model_dump() for p in losses]
    write_json(sample / "analysis.json", summary)
    return summary


def _sizes(
    expected: dict[int, str], observed: dict[int, str], profile: TransportProfile, compress: bool
) -> list[Row]:
    sizes: list[Row] = []
    for key, text in expected.items():
        raw = text.encode("utf-8")
        encoded, compressed = transport_body(text, profile, compress)
        sizes.append(
            {
                "stream_id": key,
                "source_bytes": len(raw),
                "body_bytes": len(encoded),
                "compressed": compressed,
                "planned_frames": profile.frame_count(len(encoded)),
                "frames_without_compression": profile.frame_count(len(raw)),
                "source_sha256": hashlib.sha256(raw).hexdigest(),
                "recovered_sha256": hashlib.sha256(observed[key].encode()).hexdigest()
                if key in observed
                else None,
            }
        )
    return sizes


def _summary(
    result: Row,
    sample: Path,
    ordered: list[Observation],
    expected: dict[int, str],
    profile: TransportProfile,
) -> Row:
    observed = {
        row["stream_id"]: row["payload"]
        for row in result["receiver"]["messages"]
        if row["succeeded"]
    }
    matched = [key for key, value in expected.items() if observed.get(key) == value]
    return {
        "sample": sample.name,
        "exact": expected == observed,
        "messages": len(expected),
        "exact_messages": len(matched),
        "silent_mismatches": sum(expected.get(k) != v for k, v in observed.items()),
        "recovered_bytes": sum(len(expected[k].encode()) for k in matched),
        "sizes": _sizes(
            expected, observed, profile, result["sender"].get("compression_requested", False)
        ),
        "frames": _frame_score(result["sender"], ordered, expected, profile),
        "cost": _model_cost(read_json_lines(sample / "calls.jsonl")),
        "streams": [
            {k: v for k, v in row.items() if k != "payload"}
            for row in result["receiver"]["messages"]
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument(
        "--angles-dir", type=Path, default=ROOT / "metrics/benchmark/prepared_angles"
    )
    parser.add_argument("--loss-trials", type=int)
    parser.add_argument(
        "--telemetry-bytes",
        type=int,
        help="Save a test payload of this many bytes from the start of each sample's request statistics",
    )
    args = parser.parse_args()
    manifest = read_json(args.run_dir / "manifest.json")
    trials = args.loss_trials or manifest["settings"]["loss_trials"]
    samples = [
        analyze_sample(p.parent, args.angles_dir, manifest, trials)
        for p in sorted(args.run_dir.glob("sample-*/result.json"))
    ]
    if not samples:
        raise SystemExit("No completed samples")
    if args.telemetry_bytes is not None:
        for item in samples:
            directory = args.run_dir / item["sample"]
            payload = telemetry_payload(
                read_json_lines(directory / "calls.jsonl"), args.telemetry_bytes
            )
            (directory / f"request-summary-{args.telemetry_bytes}.txt").write_bytes(payload)
    write_json(args.run_dir / "analysis.json", {"samples": samples})


if __name__ == "__main__":
    main()
