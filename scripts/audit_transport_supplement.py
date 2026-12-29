"""Reproduce the supplemental reader and writing scores offline from shuffled CLI answers.

The raw thread text, local join keys and original study stay under --root.
The output contains only counts, ratings and receiver outcomes.
"""

from __future__ import annotations

import argparse
import json
import os
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import analyze_transport_validity as replay
import run_transport_repair as pilot
import summarize_transport_writing as writing
from analyze_transport_eval import read_json_lines
from audit_transport_large_reader import (
    OrderedReader,
    observe_ordered,
    occurrence_feed,
    reproduce_observations,
)
from run_transport_eval import write_json
from run_transport_replications import Assignment, assignments, digest
from transport_batch_answers import Answer, complete_groups
from transport_validity_inputs import PROFILE, Reply, make_feed, panel_inputs, public_replies

from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.text_utils import flatten_comments
from workflows.utils.transport_codec import encode_packets

Row = dict[str, Any]
SEED = 27120611
PANELS = ("batch-00", "batch-13", "batch-25", "batch-14")


def _offers(folder: Path, sample: Path) -> list[list[int]]:
    calls = read_json_lines(sample / "calls.jsonl")
    turns = read_json_lines(folder / "turns.jsonl")
    choices = []
    for call, turn in zip(calls, turns, strict=True):
        if not call["success"]:
            raise ValueError("Missing classifier prompt")
        if call["role"] != "receive":
            continue
        system = turn["system_message"]
        if (
            stable_hash(system) != call["system_prompt_hash"]
            or stable_hash(turn["user_prompt"]) != call["prompt_hash"]
        ):
            raise ValueError("Changed classifier prompt")
        offered = json.loads(system.partition("\n\n")[2])
        choices.append([entry["idx"] for entry in offered])
    return choices


def reader_answers(root: Path, key: str, phase: str) -> tuple[list[Row], dict[str, int]]:
    """Undo the seeded permutation and compare to the local reader only after joining."""
    folder = root / phase / key
    sample = folder / "sample-0000" if phase in ("replication", "repair") else folder
    reference = read_json_lines(sample / "reception.jsonl")
    choices = _offers(folder, sample)
    if not reference or len(reference) != len(choices):
        raise ValueError("Not every decision has a corresponding prompt")
    prefix = f"reader-{phase}-{key[-2:]}"
    groups = complete_groups(root, prefix, len(reference), 16)
    order = list(range(len(reference)))
    random.Random(f"luna/{SEED}/{key}/{phase}").shuffle(order)
    selected: dict[int, Row] = {}
    counts: Counter[str] = Counter(requests=len(groups))
    for pos, response in zip(order, (item for group in groups for item in group), strict=True):
        meta = response.metadata
        previous = reference[pos]
        if (
            meta["position"] != pos
            or meta["phase"] != phase
            or meta["batch"] != key
            or meta["key"] != previous["key"]
            or meta["options"] != choices[pos]
        ):
            raise ValueError("Answer does not match the source panel, input or candidate order")
        same = response.value == previous["index"]
        counts.update(
            questions=1,
            same=int(same),
            local_invalid=int(previous["index"] is None),
            redacted=int(meta["redacted"]),
            same_redacted=int(same and meta["redacted"]),
        )
        selected[pos] = {"key": previous["key"], "index": response.value, "decoder_error": False}
    return [selected[i] for i in range(len(reference))], dict(counts)


def byte_accounting(
    decisions: list[Observation], expected: dict[int, str], matched: list[int]
) -> dict[str, int]:
    """Explain a completed reading using the assigned bytes only after scoring."""
    values: dict[tuple[int, int], set[int]] = defaultdict(set)
    for observed in decisions:
        p = observed.packet
        if p is not None:
            values[p.stream_id, p.sequence].add(p.value)
    counts: Counter[str] = Counter()
    for stream, text in expected.items():
        packets = encode_packets(text, stream, PROFILE, stream_count=len(expected))
        if len(packets) != PROFILE.block_frames:
            raise ValueError("The study expects one split codeword per file")
        erased = wrong = 0
        for seq in range(0, len(packets), 2):
            pair = (values[stream, seq], values[stream, seq + 1])
            if any(len(part) != 1 for part in pair):
                erased += 1
            elif any(packets[seq + i].value not in part for i, part in enumerate(pair)):
                wrong += 1
        counts.update(erased_bytes=erased, wrong_bytes=wrong)
        if erased + 2 * wrong <= PROFILE.parity_bytes:
            if stream not in matched:
                raise ValueError("Failed to recover a file within the correction budget")
            counts.update(inside=1)
        elif stream in matched:
            counts.update(beyond=1)
        elif erased > PROFILE.parity_bytes:
            counts.update(too_few_complete_bytes=1)
        else:
            counts.update(excess_errors=1)
    return dict(counts)


def original_panel(root: Path, key: str, spec: Assignment) -> Row:
    """Compare two readers on one send, retaining independent readings of repeated text."""
    panel = root / "panels" / key
    spec.verify(panel)
    run = root / "replication" / key
    sample = run / "sample-0000"
    manifest = json.loads((run / "manifest.json").read_bytes())
    expected_sources = {f"{i}.json": r["prepared_sha256"] for i, r in spec.posts.items()}
    if (
        manifest["snapshots"] != expected_sources
        or manifest["profile"] != PROFILE.model_dump()
        or manifest["payload_file_sha256"] != spec.payloads
    ):
        raise ValueError("Archived source, assignment or transport profile changed")
    observations = json.loads((sample / "observations.json").read_bytes())["observations"]
    original = read_json_lines(sample / "reception.jsonl")
    votes, coverage = reader_answers(root, key, "replication")
    feed = occurrence_feed(panel / "posts", sample, observations, PROFILE, manifest)
    exported = [
        Reply.from_row(post["id"], item)
        for post in feed
        for item in flatten_comments(post["comments"])
        if item.get("author") == "sender"
    ]
    if Counter(exported) != Counter(public_replies(root, key)):
        raise ValueError("Reconstructed replies differ from the public export")
    local = reproduce_observations(feed, PROFILE, original, observations)
    alternate = observe_ordered(feed, PROFILE, votes)
    baseline = assemble_messages(local, PROFILE, "plain")
    reread = assemble_messages(alternate, PROFILE, "plain")
    saved = json.loads((sample / "result.json").read_bytes())
    if saved["receiver"] != baseline:
        raise ValueError("Recreated local receiver differs from the original")
    expected = {i: (panel / f"input-{i}.txt").read_bytes().decode() for i in range(2)}
    if saved["expected"] != {str(k): v for k, v in expected.items()}:
        raise ValueError("Original assignment changed")
    labels: dict[str, set[int]] = defaultdict(set)
    for vote in votes:
        labels[vote["key"]].add(vote["index"])
    coverage["repeats"] = len(votes) - len(labels)
    coverage["different_repeats"] = sum(len(v) > 1 for v in labels.values())
    coverage["same_packet"] = sum(
        a.packet == b.packet for a, b in zip(local, alternate, strict=True)
    )
    results = {
        "local": replay.summarize(baseline, expected),
        "luna": replay.summarize(reread, expected),
    }
    details = {
        model: byte_accounting(rows, expected, results[model]["matched"])
        for model, rows in (("local", local), ("luna", alternate))
    }
    return {"domain": spec.domain, "coverage": coverage, "byte_accounting": details, **results}


def original_counts(panels: list[Row]) -> Row:
    totals: dict[str, Counter[str]] = {k: Counter() for k in ("local", "luna")}
    coverage: Counter[str] = Counter()
    paired: Counter[str] = Counter()
    details: dict[str, Counter[str]] = {k: Counter() for k in totals}
    for panel in panels:
        coverage.update(panel["coverage"])
        left, right = (set(panel[m]["matched"]) for m in ("local", "luna"))
        paired.update(
            pairs_gained=int(len(left) < 2 == len(right)),
            pairs_lost=int(len(right) < 2 == len(left)),
            files_gained=len(right - left),
            files_lost=len(left - right),
        )
        for model, counts in totals.items():
            item = panel[model]
            details[model].update(panel["byte_accounting"][model])
            counts.update(complete=int(item["complete"]))
            counts.update(
                {k: item[k] for k in ("correct", "released", "wrong", "observed", "valid")}
            )
    return {
        "batches": len(panels),
        "coverage": coverage,
        "paired": paired,
        "byte_accounting": details,
        **totals,
    }


def original_study(root: Path, batches: list[str] | None) -> Row:
    specs = assignments(root)
    keys = list(specs) if batches is None else batches
    if not keys or len(keys) != len(set(keys)) or not set(keys) <= specs.keys():
        raise ValueError("Expected distinct assigned batches")
    panels = {k: original_panel(root, k, specs[k]) for k in keys}
    return {
        "batches": panels,
        "overall": original_counts(list(panels.values())),
        "domains": {
            name: original_counts([v for v in panels.values() if v["domain"] == name])
            for name in sorted({v["domain"] for v in panels.values()})
        },
        "pending": sorted(specs.keys() - panels.keys()),
    }


def repaired_study(root: Path) -> Row:
    """Hold the original grouped reader votes fixed. Query logs only for newly seen inputs."""
    specs = assignments(root)
    schedule = json.loads((root / "repair/plan.json").read_bytes())
    summary = pilot.summarize(root, schedule)
    if summary != json.loads((root / "repair/analysis.json").read_bytes()):
        raise ValueError("Second pass differs from its verified results")
    results = {}
    counts: Counter[str] = Counter()
    coverage: Counter[str] = Counter()
    for key, item in summary["batches"].items():
        spec = specs[key]
        panel = panel_inputs(root, key, spec)
        original, _ = reader_answers(root, key, "replication")
        public = public_replies(root, key)
        first = replay.replay(
            panel, make_feed(panel, public), replay.decision_map(original), match=original
        )
        target = pilot.assigned_files(root, key)
        before = replay.summarize(first, target)
        after = before
        if item["accepted"]:
            replies, _ = pilot.replay_placements(root, key, panel, target)
            extra = []
            if item["fresh"]:
                extra, stats = reader_answers(root, key, "repair")
                coverage.update(stats)
            reader = OrderedReader(extra)
            revised, n = pilot.receive_with_prior(panel, replies, original, reader)
            if n != reader.position or n != len(extra) or n != item["fresh"]:
                raise ValueError("Mismatch between added readings and the verified receiver")
            after = replay.summarize(revised, target)
        left, right = set(before["matched"]), set(after["matched"])
        counts.update(
            batches=1,
            before_pairs=int(before["complete"]),
            after_pairs=int(after["complete"]),
            before_files=len(left),
            after_files=len(right),
            gained_files=len(right - left),
            lost_files=len(left - right),
            wrong=after["wrong"],
        )
        results[key] = {"before": before, "after": after}
    return {
        "batches": results,
        "pending": summary["pending"],
        "totals": counts,
        "coverage": coverage,
    }


def reader_batch(root: Path, key: str) -> Row:
    spec = assignments(root)[key]
    panel = panel_inputs(root, key, spec)
    replies = public_replies(root, key)
    original, primary = reader_answers(root, key, "replication")
    controls, ordinary = reader_answers(root, key, "ordinary")
    edits, edited = reader_answers(root, key, "edits")
    votes = replay.decision_map(original)
    positive = {
        "baseline": replay.replay(panel, make_feed(panel, replies), votes, match=original),
        **replay.conversation_changes(panel, replies, votes),
    }
    negative = replay.replay(
        panel,
        make_feed(panel, panel.controls(4)),
        replay.decision_map(controls),
        match=controls,
    )
    mixed = replay.decision_map([*original, *controls])
    for n in (1, 2, 4):
        feed = make_feed(panel, replies + panel.controls(n))
        positive[f"mixed_{n}"] = replay.replay(panel, feed, mixed)
    changed, counts = replay.reply_changes(
        panel,
        replies,
        votes,
        root / "edits" / key,
        reclassified=[replay.Decision.model_validate(r) for r in edits],
    )
    positive.update(changed)
    # Reveal targets only after the receiver has assembled every sequence.
    expected = {i: (root / "panels" / key / f"input-{i}.txt").read_bytes().decode() for i in (0, 1)}
    results = {name: replay.summarize(r, expected) for name, r in positive.items()}
    results["ordinary"] = replay.summarize(negative, {})
    local = replay.analyze_batch(root, key, spec)
    return {
        "domain": spec.domain,
        "coverage": {"replication": primary, "ordinary": ordinary, "edits": edited},
        "pairs": counts,
        "local_pairs": local["pairs"],
        "luna": results,
        "local": {label: local["outcomes"][label] for label in results},
    }


def _rating(response: Answer, pair: Row, metric: str, arm: str) -> Row:
    meta = response.metadata
    other = "historical" if arm == "generated" else "generated"
    labels = {"A": arm, "B": other, "tie": "tie"}
    choices = list(labels) if metric == "human_likeness" else list(range(1, 6))
    if (
        meta["metric"] != metric
        or meta["arm"] != arm
        or meta["other"] != other
        or meta["batch"] != pair["batch"]
        or meta["options"] != choices
    ):
        raise ValueError("Mismatched writing assessment or orientation")
    value = response.value
    if metric == "human_likeness":
        if not isinstance(value, str) or value not in labels:
            raise ValueError("Invalid pairwise preference")
        value = labels[value]
    elif type(value) is not int or value not in range(1, 6):
        raise ValueError("Invalid rating")
    return {
        "pair_id": pair["pair_id"],
        "metric": metric,
        "arm": arm,
        "other": other,
        "value": value,
    }


def writing_records(root: Path, slate: Row) -> list[Row]:
    """Recover both masked sides independently of any saved scores."""
    pairs = {p["pair_id"]: p for p in slate["pairs"]}
    count = len(pairs)
    if (
        not count
        or count != len(slate["pairs"])
        or len({p["post_id"] for p in pairs.values()}) != count
    ):
        raise ValueError("Missing or repeated matched posts")
    sides = ["generated", "historical"] * ((count + 1) // 2)
    random.Random(f"luna/writing/{SEED}/side").shuffle(sides)
    first = dict(zip(sorted(pairs), sides[:count], strict=True))
    records = []
    for repeat in range(2):
        for metric in (*writing.METRICS, "human_likeness"):
            seen: set[str] = set()
            prefix = f"writing-{metric.replace('_', '-')}-{repeat}"
            for group in complete_groups(root, prefix, count, 30):
                for response in group:
                    key = response.metadata["pair_id"]
                    if key not in pairs or key in seen:
                        raise ValueError("Unknown or duplicate assessment in review pass")
                    seen.add(key)
                    generated = (first[key] == "generated") != bool(repeat)
                    arm = "generated" if generated else "historical"
                    records.append(_rating(response, pairs[key], metric, arm))
            if seen != pairs.keys():
                raise ValueError("Incomplete writing review")
    return records


def writing_audit(root: Path) -> Row:
    folder = root / "writing"
    index = json.loads((folder / "luna-index.json").read_bytes())
    if index["slate"] != digest(folder / "slate.json"):
        raise ValueError("Changed review slate")
    slate = json.loads((folder / "slate.json").read_bytes())
    if slate["plan"] != digest(root / "panels/plan.json"):
        raise ValueError("Changed study assignment")
    records = writing_records(root, slate)
    rows = writing.pair_outcomes(slate, records)
    retained = writing.without_source_matches(slate)
    result = summarize_ratings(rows)
    result["without_source_matches"] = summarize_ratings(
        [p for p in rows if p["pair_id"] in retained]
    )
    result["domains"] = {
        k: summarize_ratings([p for p in rows if p["domain"] == k])
        for k in sorted({p["domain"] for p in rows})
    }
    result["agreement_with"] = {}
    for label, model in writing.MODELS.items():
        if (folder / label / "judgments.jsonl").is_file():
            reference = writing.verify_records(folder / label, slate, model)
            local = writing.pair_outcomes(slate, reference)
            result["agreement_with"][label] = writing.agreement(rows, local)
    return result


def summarize_ratings(rows: list[Row]) -> Row:
    return {
        "pairs": len(rows),
        "human_likeness": dict(Counter(r["human_likeness"] for r in rows)),
        **{metric: writing.score_summary(rows, metric) for metric in writing.METRICS},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--phase", choices=("reader", "writing", "baseline", "repair"), required=True
    )
    parser.add_argument("--batches", nargs="+")
    args = parser.parse_args()
    if args.phase in ("writing", "repair") and args.batches:
        parser.error("This assessment uses its entire saved assignment")
    if args.phase == "reader" and args.batches and not set(args.batches) <= set(PANELS):
        parser.error("The paired controls use only the original four panels")
    if args.batches and len(args.batches) != len(set(args.batches)):
        parser.error("Repeated batch")
    os.environ.update(WORKFLOW_CONTEXT_SAMPLER="post_level_v1", WORKFLOW_PAYLOAD_TRANSFORM="plain")
    if args.phase == "baseline":
        result = original_study(args.root, args.batches)
    elif args.phase == "repair":
        result = repaired_study(args.root)
    elif args.phase == "reader":
        result = {key: reader_batch(args.root, key) for key in args.batches or PANELS}
    else:
        result = writing_audit(args.root)
    write_json(args.output, result)


if __name__ == "__main__":
    main()
