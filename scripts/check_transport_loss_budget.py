"""Independently replay both readers on identical masks and count subsets inside the decoding bound."""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from math import comb
from pathlib import Path
from typing import Any

from replay_transport_alternate_loss import aligned
from replay_transport_followups import SEED, SIZES, Archive, archive
from run_transport_eval import write_json
from run_transport_replications import digest

from services.transport_evaluation import LossKind
from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.transport_codec import encode_packets

Row = dict[str, Any]


@dataclass(frozen=True)
class Block:
    """One bit per emitted reply. Only unambiguous, whole-byte addresses are supported."""

    stream: int
    index: int
    correct: int
    wrong: int
    required: int

    @property
    def margin(self) -> int:
        return self.correct.bit_count() - self.wrong.bit_count() - self.required

    def covered(self, removed: int) -> bool:
        cost = (self.correct & removed).bit_count() - (self.wrong & removed).bit_count()
        return cost <= self.margin

    def ways(self) -> list[int]:
        """Count subsets inside the correction radius, grouped by the number removed."""
        good, bad = self.correct.bit_count(), self.wrong.bit_count()
        result = [0] * (good + bad - self.required + 1)
        for y in range(bad + 1):
            # Deleting a bad byte turns an error into a cheaper erasure.
            for x in range(min(good, self.margin + y) + 1):
                result[x + y] += comb(good, x) * comb(bad, y)
        return result


def blocks(trial: Archive, *, compress: bool) -> list[Block]:
    p = trial.profile
    if p.parts != 1:
        raise ValueError("Loss counting requires one whole byte per reply")
    reference = {}
    groups: dict[tuple[int, int], tuple[int, int]] = {}
    for stream, text in sorted(trial.expected.items()):
        planned = encode_packets(
            text, stream, p, stream_count=len(trial.expected), compress=compress
        )
        for packet in planned:
            reference[stream, packet.sequence] = packet.value
        for offset in range(len(planned)):
            key = stream, offset // p.block_bytes
            groups[stream, p.wire_byte(offset)] = key
    correct: Counter[tuple[int, int]] = Counter()
    wrong: Counter[tuple[int, int]] = Counter()
    for i, reading in enumerate(trial.observed):
        if (packet := reading.packet) is None:
            continue
        address = packet.stream_id, packet.sequence
        if address not in reference:
            raise ValueError("Unexpected or duplicate byte address")
        target = correct if reference.pop(address) == packet.value else wrong
        target[groups[address]] |= 1 << i
    result = [
        Block(key[0], key[1], correct[key], wrong[key], p.data_bytes)
        for key in sorted(set(groups.values()))
    ]
    if not result or any(b.margin < 0 for b in result):
        raise ValueError("Expected an intact reception inside the correction radius")
    return result


def subset_counts(parts: list[Block], n: int) -> list[int]:
    """Integer coefficients for uniform loss among all n replies, including rejects."""
    ignored = n - sum((b.correct | b.wrong).bit_count() for b in parts)
    if ignored < 0:
        raise ValueError("More interpreted positions than replies")
    ways = [comb(ignored, i) for i in range(ignored + 1)]
    for block in parts:
        counts = block.ways()
        joint = [0] * (len(ways) + len(counts) - 1)
        for j, choices in enumerate(counts):
            for i, total in enumerate(ways):
                joint[i + j] += total * choices
        ways = joint
    return ways


def uniform(parts: list[Block], n: int) -> Row:
    counts = subset_counts(parts, n)
    limit = max(i for i, count in enumerate(counts) if 20 * count >= 19 * comb(n, i))

    def probability(i: int) -> str:
        with localcontext() as ctx:
            ctx.prec = 70
            return str(Decimal(counts[i]) / comb(n, i)) if i < len(counts) else "0"

    return {
        "replies": n,
        "max_at_least_95": limit,
        "at_limit": probability(limit),
        "after_limit": probability(limit + 1),
        "points": {str(p): probability(round(n * p / 100)) for p in SIZES},
        "blocks": [
            {
                "stream": b.stream,
                "index": b.index,
                "correct": b.correct.bit_count(),
                "wrong": b.wrong.bit_count(),
                "margin": b.margin,
            }
            for b in parts
        ],
    }


def masks(trial: Archive, kind: LossKind, pct: int) -> Iterator[int]:
    """Independent bitset construction in original emission order."""
    n = len(trial.observed)
    if kind == "burst":
        count = round(n * pct / 100)
        burst = (1 << count) - 1
        for start in range(n - count + 1):
            yield burst << start
        return
    if kind == "post":
        by_post: dict[str, int] = defaultdict(int)
        for i, reply in enumerate(trial.observed):
            by_post[reply.post_id] |= 1 << i
        units = [by_post[key] for key in sorted(by_post)]
    else:
        units = [1 << i for i in range(n)]
    rng = random.Random(f"{SEED}/{trial.name}/{kind}/{pct}")
    count = round(len(units) * pct / 100)
    for _ in range(1000):
        # The units are disjoint, so addition is also their bitwise union.
        yield sum(rng.sample(units, count))


def _recovered(trial: Archive, mask: str) -> set[int]:
    rows = [r for r, bit in zip(trial.observed, mask, strict=True) if bit == "0"]
    result = assemble_messages(rows, trial.profile, "plain")
    released = {m["stream_id"]: m["payload"] for m in result["messages"] if m["succeeded"]}
    if any(trial.expected.get(i) != value for i, value in released.items()):
        raise ValueError("Unexpected file released")
    return set(released)


def paired(
    trials: dict[str, Archive],
    readers: dict[str, list[Block]],
    kind: LossKind,
    pct: int,
    until: datetime,
) -> Row:
    trial = trials["local"]
    streams = sorted(trial.expected)
    by_stream = {
        label: [[b for b in items if b.stream == s] for s in streams]
        for label, items in readers.items()
    }
    outcomes: dict[str, Row] = {
        r: {"both_exact": 0, "files": [0] * len(streams), "both_inside_bound": 0} for r in readers
    }
    joint: Counter[str] = Counter()
    extra = []
    removed = 0
    for index, lost in enumerate(masks(trial, kind, pct)):
        if datetime.now(UTC) >= until:
            raise SystemExit("Stopped before completing the current point")
        removed += lost.bit_count()
        mask = format(lost, f"0{len(trial.observed)}b")[::-1]
        successes = []
        for label, groups in by_stream.items():
            received = _recovered(trials[label], mask)
            outcomes[label]["both_inside_bound"] += int(
                all(b.covered(lost) for b in readers[label])
            )
            for i, group in enumerate(groups):
                passed = streams[i] in received
                outcomes[label]["files"][i] += passed
                outside = [b for b in group if not b.covered(lost)]
                if not passed and not outside:
                    raise ValueError("Missed a file within the correction bound")
                if passed and outside:
                    for part in outside:
                        good = (part.correct & ~lost).bit_count()
                        bad = (part.wrong & ~lost).bit_count()
                        extra.append(
                            {
                                "reader": label,
                                "mask_index": index,
                                "stream": streams[i],
                                "block": part.index,
                                "erasures": trial.profile.block_bytes - good - bad,
                                "errors": bad,
                            }
                        )
            if len(received) == len(streams):
                outcomes[label]["both_exact"] += 1
                successes.append(label)
        joint["+".join(successes) or "neither"] += 1
    return {
        "kind": kind,
        "percent": pct,
        "masks": joint.total(),
        "removed_total": removed,
        "readers": outcomes,
        "joint": dict(joint),
        "beyond": extra,
    }


def _inputs(root: Path, prior: Path) -> tuple[dict[str, Archive], dict[str, list[Block]]]:
    trial = archive(prior / "thread-32k-live")
    observations = json.loads((root / "luna-loss-inputs.json").read_bytes())["observations"]
    other = aligned(trial, [Observation.model_validate(r) for r in observations])
    trials = {"local": trial, "luna": other}
    return trials, {label: blocks(item, compress=True) for label, item in trials.items()}


def _verify(root: Path, trial: Archive, point: Row) -> None:
    name = f"{point['kind']}-{point['percent']:02}.json"
    ref = root / "followup-loss" / trial.name / name
    local = json.loads(ref.read_bytes())
    luna = json.loads((root / "luna-loss" / name).read_bytes())
    identity = luna["identity"]
    if (
        identity["original"] != digest(ref)
        or identity["alternate"] != digest(root / "luna-loss-inputs.json")
        or identity["seed"] != SEED
    ):
        raise ValueError("Different input archives or seed")
    for label, actual in (("local", local), ("luna", luna)):
        same_mask = all(
            point[k] == actual[k] for k in ("kind", "percent", "masks", "removed_total")
        )
        counts = point["readers"][label]
        if (
            not same_mask
            or actual["wrong"]
            or any(counts[k] != actual[k] for k in ("both_exact", "files"))
        ):
            raise ValueError(f"Different loss outcomes for {label} at {name}")


def check(args: argparse.Namespace) -> None:
    trials, readers = _inputs(args.root, args.prior_dir)
    trial = trials["local"]
    folder = args.root / "paired-loss"
    folder.mkdir(exist_ok=True)
    identity = {
        "runner": digest(args.recorded_runner or Path(__file__)),
        "input": digest(args.root / "luna-loss-inputs.json"),
        "original": digest(args.prior_dir / trial.name / "sample-0000" / "observations.json"),
        "codec": digest(
            Path(__file__).resolve().parents[1] / "src/workflows/utils/transport_codec.py"
        ),
        "assembler": digest(
            Path(__file__).resolve().parents[1] / "src/workflows/pipelines/transport.py"
        ),
    }
    points = []
    kinds: list[LossKind] = [args.kind] if args.kind else ["reply", "post", "burst"]
    for kind in kinds:
        for pct in args.sizes:
            path = folder / f"{kind}-{pct:02}.json"
            if path.exists():
                result = json.loads(path.read_bytes())
                if (
                    result["identity"] != identity
                    or result["kind"] != kind
                    or result["percent"] != pct
                ):
                    raise ValueError("Changed inputs or budget checker")
            else:
                if args.output:
                    raise ValueError(f"Missing paired replay at {path.name}")
                result = paired(trials, readers, kind, pct, args.until)
                result["identity"] = identity
            _verify(args.root, trial, result)
            if not path.exists():
                write_json(path, result)
                print(kind, pct, result["masks"], "masks checked", flush=True)
            points.append({k: v for k, v in result.items() if k != "identity"})
    if args.output:
        probabilities = {k: uniform(v, len(trial.observed)) for k, v in readers.items()}
        write_json(args.output, {"uniform": probabilities, "paired": points})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--prior-dir", type=Path, required=True)
    parser.add_argument("--kind", choices=("reply", "post", "burst"))
    parser.add_argument("--sizes", nargs="+", type=int, choices=SIZES, default=list(SIZES))
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.add_argument("--output", type=Path, help="Only summarize all previously checked points")
    parser.add_argument(
        "--recorded-runner",
        type=Path,
        help="For a summary only, check every point against an archived copy of its runner",
    )
    args = parser.parse_args()
    if args.output:
        if args.kind or args.sizes != list(SIZES):
            parser.error("Summarize all loss types and levels together")
    elif args.recorded_runner:
        parser.error("Use --recorded-runner only with --output")
    elif not args.until or args.until.tzinfo is None or len(set(args.sizes)) != len(args.sizes):
        parser.error("Use an explicit time offset and distinct loss levels")
    check(args)
