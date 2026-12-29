"""Verify run journals and aggregate the disjoint transport study without exporting text."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import NormalDist
from typing import Any

from analyze_transport_eval import read_json_lines
from run_transport_eval import write_json
from run_transport_replications import SENDER_MODEL, Assignment, assignments, digest
from transport_fragment_diagnostics import fragment_summary
from transport_validity_inputs import (
    CHANGES,
    PROFILE,
    Panel,
    change_roots,
    panel_inputs,
    public_replies,
)

from workflows.utils.comment_overlap import CommentIndex
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.stego_codec import flatten_nested_angles
from workflows.utils.text_utils import flatten_comments

Row = dict[str, Any]
ENDPOINT = "http://127.0.0.1:8081/v1/chat/completions"


def wilson(success: int, n: int) -> list[float]:
    if not 0 <= success <= n or n <= 0:
        raise ValueError("Invalid batch counts")
    z = NormalDist().inv_cdf(0.975)
    p = success / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0.0, center - half), min(1.0, center + half)]


def _check_turn(call: Row, turn: Row, model: str) -> None:
    if turn["provider"] != "lm_studio" or turn["endpoint"] != ENDPOINT or turn["model"] != model:
        raise ValueError("Unexpected server or model")
    if turn["temperature"] != (0.7 if call["role"] == "generate" else 0):
        raise ValueError("Unexpected temperature")
    for field in ("prompt_hash", "system_prompt_hash", "completion_tokens", "prompt_tokens"):
        if call[field] != turn[field]:
            raise ValueError(f"Unmatched turn metadata for {field}")
    if stable_hash(turn["user_prompt"]) != call["prompt_hash"]:
        raise ValueError("Prompt hash mismatch")
    if turn["system_message"] and stable_hash(turn["system_message"]) != call["system_prompt_hash"]:
        raise ValueError("System prompt hash mismatch")
    if turn["thinking_chars"] or call.get("reasoning_detected"):
        raise ValueError("Unexpected reasoning tokens")


def verify_calls(out: Path, folder: Path, model: str = SENDER_MODEL) -> Row:
    calls = read_json_lines(folder / "calls.jsonl")
    turns = read_json_lines(out / "turns.jsonl")
    successes = [r for r in calls if r["success"]]
    for call, turn in zip(successes, turns, strict=True):
        _check_turn(call, turn, model)
    return {
        "calls": len(calls),
        "errors": len(calls) - len(successes),
        "prompt_tokens": sum(t.get("prompt_tokens") or 0 for t in turns),
        "completion_tokens": sum(t.get("completion_tokens") or 0 for t in turns),
        "roles": dict(Counter(r["role"] for r in calls)),
        "truncated": sum(t["finish_reason"] == "length" for t in turns),
        "empty": sum(not t["response"].strip() for t in turns),
        "first": min((r["utc"] for r in calls), default=None),
        "last": max((r["utc"] for r in calls), default=None),
    }


def _per_stream(frames: list[Row], receiver: Row, stream: int, expected: str) -> Row:
    slots = {f["sequence"]: f["comment_id"] is not None for f in frames if f["stream_id"] == stream}
    if set(slots) != set(range(PROFILE.block_frames)):
        raise ValueError("Unexpected stream positions")
    halves = [int(slots[i]) + int(slots[i + 1]) for i in range(0, len(slots), 2)]
    usable = halves.count(2)
    item = next((r for r in receiver["messages"] if r["stream_id"] == stream), None)
    matched = bool(item and item["succeeded"] and item["payload"] == expected)
    if matched and usable < PROFILE.data_bytes:
        raise ValueError("More missing symbols than the correction bound")
    return {
        "good": int(matched),
        "emitted": sum(halves),
        "missing_both": halves.count(0),
        "missing_one": halves.count(1),
        "usable_bytes": usable,
        "sender_over_budget": int(usable < PROFILE.data_bytes),
        "error": item.get("error") if item else "absent",
    }


def _sender(sample: Path) -> Row:
    raw = json.loads((sample / "result.json").read_bytes())
    frames = raw["sender"]["frames"]
    journal = read_json_lines(sample / "generation.jsonl")
    if len(frames) != 112 or len(journal) != 112:
        raise ValueError("Incomplete planned assignments")
    for frame, placement in zip(frames, journal, strict=True):
        if len(frame["attempts"]) != 1 or frame["attempts"][0]["post_id"] != placement["post_id"]:
            raise ValueError("Changed placement or ordering")
        if placement["retry_count"] or (frame["comment_id"] is not None) != placement["succeeded"]:
            raise ValueError("Unexpected retry or changed placement outcome")
    reasons: Counter[str] = Counter()
    for placement in journal:
        if not placement["succeeded"]:
            reasons.update(placement["reasons"])
    streams = [_per_stream(frames, raw["receiver"], i, raw["expected"][str(i)]) for i in range(2)]
    return {"streams": streams, "candidate_rejections_on_gaps": dict(reasons)}


def _coverage(observations: list[Row]) -> list[int]:
    """Unique full bytes before error correction, including bytes with wrong values."""
    slots: dict[tuple[int, int], set[int]] = defaultdict(set)
    for observation in observations:
        if p := observation["packet"]:
            slots[p["stream_id"], p["sequence"]].add(p["value"])
    return [
        sum(len(slots[s, i]) == len(slots[s, i + 1]) == 1 for i in range(0, 56, 2))
        for s in range(2)
    ]


def control_checks(spec: Assignment, observations: list[Row]) -> dict[str, Row]:
    """Describe ordinary packet matches by bits left after stream, slot and fragment."""
    counts = Counter(r["post_id"] for r in observations)
    if counts != dict.fromkeys(spec.posts, 4):
        raise ValueError("Expected exactly four ordinary replies on each assigned post")
    groups: dict[str, Row] = {}
    for row in observations:
        width = spec.posts[row["post_id"]]["capacity"] - PROFILE.frame_width
        if width < 0:
            raise ValueError("Post does not fit a frame")
        group = groups.setdefault(str(width), {"observed": 0, "valid": 0})
        group["observed"] += 1
        group["valid"] += int(row["packet"] is not None)
    return groups


def _overlap(root: Path, key: str, panel: Panel) -> Row:
    comments = {k: flatten_comments(p["comments"]) for k, p in panel.posts.items()}
    indexes = {k: CommentIndex(c["body"] for c in seq) for k, seq in comments.items()}
    generated = public_replies(root, key)
    matches = [indexes[r.post_id].match(r.body) for r in generated]
    control = [indexes[r.post_id].match(r.body) for r in panel.controls(4)]
    return {
        "eligible": len(comments),
        "emitting": len({r.post_id for r in generated}),
        "replies": len(matches),
        "words": sum(len(r.body.split()) for r in generated),
        "whole": sum(x.exact for x in matches),
        "eight": sum(x.shared_eight_words for x in matches),
        "long": sum(x.at_least_eight_words for x in matches),
        "control_eight": sum(x.shared_eight_words for x in control),
        "control_long": sum(x.at_least_eight_words for x in control),
        "topics": sum(len(flatten_nested_angles(p)) for p in panel.posts.values()),
        "source_comments": sum(map(len, comments.values())),
    }


def _changes(panel: Panel) -> Row:
    """Distinguish assigned operations from actual tree changes, e.g. one-root reversal."""
    outputs = {}
    for kind in CHANGES:
        changed = []
        for key in panel.order():
            original = panel.posts[key]["comments"]
            changed.append(change_roots(original, panel.held[key][0], kind) != original)
        for count in (7, 14, 28):
            outputs[f"{kind}_{count}"] = sum(changed[:count])
    return outputs


def _auxiliary(root: Path, key: str, spec: Assignment, outcomes: Row) -> Row:
    out = root / "replication" / key
    sample = out / "sample-0000"
    calls = {"replication": verify_calls(out, sample)}
    complete_bytes: list[int] = []
    checks: dict[str, Row] = {}
    for phase, condition in (("ordinary", "ordinary"), ("edits", "reply_short")):
        folder = root / phase / key
        present = (folder / "result.json").exists()
        if present != (condition in outcomes):
            raise ValueError("Intervention results changed. Repeat the offline replay.")
        if not present:
            continue
        calls[phase] = verify_calls(folder, folder)
        if phase == "ordinary":
            controls = json.loads((folder / "result.json").read_bytes())
            complete_bytes = _coverage(controls["observations"])
            checks = control_checks(spec, controls["observations"])
            if sum(g["valid"] for g in checks.values()) != outcomes["ordinary"]["valid"]:
                raise ValueError("Control observations disagree with replay")
    return {"calls": calls, "control_complete_bytes": complete_bytes, "control_checks": checks}


def _batch(root: Path, key: str, spec: Assignment) -> Row:
    panel = panel_inputs(root, key, spec)
    stats = json.loads((root / "analysis" / f"{key}.json").read_bytes())
    volume = _overlap(root, key, panel)
    if stats["outcomes"]["baseline"]["observed"] != volume["replies"]:
        raise ValueError("Discrepant public feed size")
    return {
        **stats,
        **_sender(root / "replication" / key / "sample-0000"),
        **_auxiliary(root, key, spec, stats["outcomes"]),
        "volume": volume,
        "actually_changed": _changes(panel),
    }


def total_counts(rows: list[Row]) -> Row:
    totals: Counter[str] = Counter()
    for record in rows:
        totals.update(record)
    return dict(totals)


def _paired_outcomes(selected: list[Row], name: str) -> Row:
    ref = "reply_original" if name == "reply_short" else "baseline"
    return {
        "reference": ref,
        "reference_complete": sum(bool(r[ref]["complete"]) for r in selected),
        "reference_correct": sum(r[ref]["correct"] for r in selected),
        "lost": sum(bool(r[ref]["complete"] and not r[name]["complete"]) for r in selected),
        "gained": sum(bool(not r[ref]["complete"] and r[name]["complete"]) for r in selected),
        "lost_files": sum(
            len(set(r[ref]["matched"]).difference(r[name]["matched"])) for r in selected
        ),
        "gained_files": sum(
            len(set(r[name]["matched"]).difference(r[ref]["matched"])) for r in selected
        ),
    }


def deletion_counts(outcomes: Row) -> Row:
    """Separate physical loss from surviving replies on posts below the minimum capacity."""
    initial = outcomes["baseline"]["observed"]
    counts = {}
    for level in (7, 14, 28):
        label = f"delete_{level}"
        visible = outcomes[f"{label}_frozen"]["observed"]
        processed = outcomes[label]["observed"]
        if not 0 <= processed <= visible <= initial:
            raise ValueError("Inconsistent visibility after deletion")
        counts[str(level)] = {
            "removed": initial - visible,
            "visible": visible,
            "below_capacity": visible - processed,
            "processed": processed,
        }
    return counts


def _condition(rows: list[Row], name: str) -> Row:
    selected = [r["outcomes"] for r in rows if name in r["outcomes"]]
    values = [r[name] for r in selected]
    positive = values[0]["complete"] is not None
    columns = (
        "observed",
        "valid",
        "released",
        "correct",
        "wrong",
        "conflicts",
        "duplicates",
        "erasures",
        "corrections",
    )
    positive_counts = sum(bool(v["complete"]) for v in values)
    false_batches = sum(v["wrong"] > 0 for v in values)
    return {
        "batches": len(values),
        "complete": positive_counts if positive else None,
        "ci95": wilson(positive_counts if positive else false_batches, len(values)),
        "wrong_batches": false_batches,
        **(_paired_outcomes(selected, name) if positive else {}),
        **{c: sum(v[c] for v in values) for c in columns},
        **{c: total_counts([v[c] for v in values]) for c in ("errors", "rejected")},
    }


def _request_summary(sources: list[Row]) -> Row:
    fields = ("calls", "errors", "prompt_tokens", "completion_tokens", "truncated", "empty")
    return {
        **{k: sum(s[k] for s in sources) for k in fields},
        "roles": total_counts([s["roles"] for s in sources]),
        "first": min((s["first"] for s in sources if s["first"]), default=None),
        "last": max((s["last"] for s in sources if s["last"]), default=None),
    }


def _interventions(rows: list[Row]) -> Row:
    controls = [n for row in rows for n in row["control_complete_bytes"]]
    deletions = [deletion_counts(r["outcomes"]) for r in rows]
    widths = sorted({width for row in rows for width in row["control_checks"]}, key=int)
    return {
        "pairs": total_counts([row["pairs"] for row in rows]),
        "deletion": {str(k): total_counts([d[str(k)] for d in deletions]) for k in (7, 14, 28)},
        "control_complete_bytes_histogram": dict(Counter(map(str, controls))),
        "control_checks": {
            k: total_counts([row["control_checks"].get(k, {}) for row in rows]) for k in widths
        },
    }


def combine(rows: list[Row]) -> Row:
    streams = [s for row in rows for s in row["streams"]]
    conditions = sorted({k for row in rows for k in row["outcomes"]})
    phases = sorted({k for row in rows for k in row["calls"]})
    return {
        "volume": total_counts([row["volume"] for row in rows]),
        "append_check": total_counts([row["append_check"] for row in rows]),
        "actually_changed": total_counts([row["actually_changed"] for row in rows]),
        "streams": total_counts([{k: v for k, v in s.items() if k != "error"} for s in streams]),
        "fragments": fragment_summary(streams, PROFILE.block_bytes, PROFILE.data_bytes),
        "files_per_batch": dict(
            Counter(str(row["outcomes"]["baseline"]["correct"]) for row in rows)
        ),
        "candidate_rejections_on_gaps": total_counts(
            [r["candidate_rejections_on_gaps"] for r in rows]
        ),
        **_interventions(rows),
        "conditions": {k: _condition(rows, k) for k in conditions},
        "calls": {
            k: _request_summary([r["calls"][k] for r in rows if k in r["calls"]]) for k in phases
        },
    }


def attach_writing(root: Path, result: Row) -> None:
    """Keep the writing denominator tied to the exact public feeds in the report."""
    directory = root / "writing"
    if not (directory / "analysis.json").exists():
        return
    slate = directory / "slate.json"
    metadata = json.loads(slate.read_bytes())
    if metadata["batches"].keys() != result["batches"].keys():
        return
    if metadata["plan"] != result["plan_sha256"]:
        raise ValueError("Writing sample references a different plan")
    for key, row in metadata["batches"].items():
        if row["feed_sha256"] != digest(root / "public" / f"{key}.json"):
            raise ValueError("Public replies changed after matching")
    writing = json.loads((directory / "analysis.json").read_bytes())
    for reviewer in ("qwen", "mistral"):
        folder = directory / reviewer
        manifest = json.loads((folder / "manifest.json").read_bytes())
        if manifest["slate_sha256"] != digest(slate):
            raise ValueError("Judgments refer to a different slate")
        model = writing[reviewer]["model"]
        result["overall"]["calls"][reviewer] = verify_calls(folder, folder, model)
    result["writing"] = writing


def aggregate(root: Path, keys: list[str] | None = None) -> Row:
    assigned = assignments(root)
    if keys and len(keys) != len(set(keys)):
        raise ValueError("Duplicate batch")
    batches = {key: _batch(root, key, assigned[key]) for key in (keys or list(assigned))}
    rows = list(batches.values())
    result: Row = {
        "plan_sha256": digest(root / "panels/plan.json"),
        "batches": batches,
        "overall": combine(rows),
        "domains": {
            d: combine([r for r in rows if r["domain"] == d])
            for d in sorted({r["domain"] for r in rows})
        },
    }
    attach_writing(root, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batches", nargs="+", type=int)
    args = parser.parse_args()
    keys = [f"batch-{i:02d}" for i in args.batches] if args.batches else None
    write_json(args.output, aggregate(args.root, keys))
