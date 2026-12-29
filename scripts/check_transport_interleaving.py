"""Isolate byte ordering on the 32 KiB archive's fixed erasure pattern. CPU only."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from loguru import logger
from replay_transport_followups import SIZES, Archive, archive
from run_transport_eval import ROOT, write_json
from run_transport_replications import digest

from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.transport_codec import Packet, TransportProfile, encode_packets

Row = dict[str, Any]
Block = tuple[int, int]
DEPTHS = (2, 4, 5, 10, 20)
NAME = "thread-32k-live"


def _encode(trial: Archive, profile: TransportProfile) -> dict[int, list[Packet]]:
    return {
        i: encode_packets(text, i, profile, stream_count=len(trial.expected), compress=True)
        for i, text in trial.expected.items()
    }


def _verified_archive(source: Path) -> Archive:
    trial = archive(source)
    raw = json.loads((source / "sample-0000/result.json").read_bytes())
    original = _encode(trial, trial.profile)
    emitted = [f for f in raw["sender"]["frames"] if f["comment_id"] is not None]
    if trial.profile.interleave_depth != 20 or trial.profile.parts != 1:
        raise ValueError("Expected the archived whole-byte, depth-20 transfer")
    for frame, row in zip(emitted, trial.observed, strict=True):
        if frame["comment_id"] != row.comment_id:
            raise ValueError("Changed reply order")
        if row.packet and row.packet != original[frame["stream_id"]][frame["sequence"]]:
            raise ValueError("This check requires erasures only")
    if len(trial.observed) != 4612 or sum(o.packet is None for o in trial.observed) != 1:
        raise ValueError("Unexpected archived coverage")
    return trial


def remap(trial: Archive, depth: int) -> Archive:
    profile = TransportProfile.model_validate(
        {**trial.profile.model_dump(), "interleave_depth": depth}
    )
    before, after = _encode(trial, trial.profile), _encode(trial, profile)
    if any(len(before[i]) != len(after[i]) for i in before):
        raise ValueError("A different depth must preserve the frame counts")
    observations = []
    for row in trial.observed:
        if p := row.packet:
            if p != before[p.stream_id][p.sequence]:
                raise ValueError("Unexpected value in the input archive")
            row = row.model_copy(update={"packet": after[p.stream_id][p.sequence]})
        observations.append(row)
    return trial.model_copy(update={"observed": observations, "profile": profile})


def _addresses(trial: Archive) -> dict[Block, Block]:
    layout = trial.profile
    if layout.parts != 1:
        raise ValueError("Each observation must carry a whole byte")
    return {
        (i, layout.wire_byte(offset)): (i, offset // layout.block_bytes)
        for i, packets in _encode(trial, layout).items()
        for offset in range(len(packets))
    }


def windows(trial: Archive) -> list[int]:
    """Maximal removable prefix of each suffix, counting rejected replies in the span."""
    by_address = _addresses(trial)
    keys = [(p.stream_id, p.sequence) if (p := r.packet) else None for r in trial.observed]
    used = [key for key in keys if key is not None]
    if len(used) != len(set(used)) or not set(used) <= by_address.keys():
        raise ValueError("Nonunique or unexpected addresses")
    blocks = [by_address[key] if key is not None else None for key in keys]
    spare = Counter(blocks)
    for block in set(by_address.values()):
        spare[block] -= trial.profile.data_bytes
        if spare[block] < 0:
            raise ValueError("Already incomplete before extra losses")
    return longest_windows(blocks, spare)


def longest_windows(blocks: list[Block | None], spare: Counter[Block | None]) -> list[int]:
    """Expand a half-open interval until the next removal would exhaust a block."""
    left = spare.copy()
    lengths = []
    end = 0
    for start, first in enumerate(blocks):
        while end < len(blocks) and (blocks[end] is None or left[blocks[end]] > 0):
            left[blocks[end]] -= 1
            end += 1
        lengths.append(end - start)
        if end > start:
            left[first] += 1
        else:
            end += 1
    return lengths


def window_counts(lengths: list[int]) -> Row:
    n = len(lengths)
    first_failure = min(m + 1 for start, m in enumerate(lengths) if start + m < n)
    result = {}
    for pct in SIZES:
        drop = round(n * pct / 100)
        masks = n - drop + 1
        result[str(pct)] = {"masks": masks, "both_exact": sum(m >= drop for m in lengths[:masks])}
    return {
        "replies": n,
        "all_starts": first_failure - 1,
        "some_start": max(lengths),
        "fractions": result,
    }


def _exact(trial: Archive, rows: list[Observation]) -> bool:
    received = assemble_messages(rows, trial.profile, "plain")
    got = {r["stream_id"]: r["payload"] for r in received["messages"] if r["succeeded"]}
    if any(trial.expected.get(i) != value for i, value in got.items()):
        raise ValueError("Wrong release during boundary check")
    return got == trial.expected


def check_boundaries(trial: Archive, lengths: list[int], until: datetime) -> int:
    """Verify every last passing gap and every first failing gap with the real decoder."""
    checks = 0
    items = trial.observed
    if len(lengths) != len(items) or not _exact(trial, items):
        raise ValueError("No matching baseline")
    for start, size in enumerate(lengths):
        if datetime.now(UTC) >= until:
            raise SystemExit("Stopped before completing the current depth")
        end = start + size
        if not start <= end <= len(items) or not _exact(trial, items[:start] + items[end:]):
            raise ValueError(f"Expected success at {start=} {size=}")
        checks += 1
        if end < len(items):
            if _exact(trial, items[:start] + items[end + 1 :]):
                raise ValueError(f"Expected failure at {start=} {size + 1=}")
            checks += 1
    return checks


def _check_archive_replay(folder: Path, summary: Row) -> None:
    for pct, cell in summary["fractions"].items():
        original = json.loads((folder / f"burst-{int(pct):02}.json").read_bytes())
        if original["wrong"] or any(original[key] != value for key, value in cell.items()):
            raise ValueError("Boundaries disagree with the exhaustive archive replay")


def _pin(out: Path, source: Path, replay: Path) -> None:
    paths = [
        Path(__file__),
        ROOT / "scripts/replay_transport_followups.py",
        ROOT / "src/workflows/pipelines/transport.py",
        ROOT / "src/workflows/utils/transport_codec.py",
        source / "manifest.json",
        source / "sample-0000/result.json",
        source / "sample-0000/observations.json",
        source / "sample-0000/generation.jsonl",
        *[replay / f"burst-{pct:02}.json" for pct in SIZES],
    ]
    state = {"sha256": {p.name: digest(p) for p in paths}, "depths": list(DEPTHS)}
    out.mkdir(exist_ok=True, parents=True)
    file = out / "inputs.json"
    if file.exists() and json.loads(file.read_bytes()) != state:
        raise ValueError("Archive or code changed")
    write_json(file, state)


def run(root: Path, prior: Path, until: datetime) -> None:
    source, replay, out = prior / NAME, root / "followup-loss" / NAME, root / "interleaving"
    trial = _verified_archive(source)
    _pin(out, source, replay)
    log = logger.bind(component="TransportGaps", trace_id=uuid4().hex)
    for depth in reversed(DEPTHS):
        path = out / f"depth-{depth:02}.json"
        if path.exists():
            continue
        variant = remap(trial, depth)
        sizes = windows(variant)
        stats = window_counts(sizes)
        if depth == trial.profile.interleave_depth:
            _check_archive_replay(replay, stats)
        verified = check_boundaries(variant, sizes, until)
        write_json(path, {**stats, "depth": depth, "boundary_checks": verified})
        log.info("burst_boundaries_verified", depth=depth, checks=verified)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--prior-dir", type=Path, required=True)
    parser.add_argument("--until", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    if args.until.tzinfo is None:
        parser.error("Use an explicit UTC offset")
    run(args.root, args.prior_dir, args.until)
