"""Apply the earlier reply, post and burst masks to the second large-file reader offline."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from replay_transport_followups import SEED, SIZES, Archive, archive, point
from run_transport_eval import write_json
from run_transport_replications import digest

from services.transport_evaluation import LossKind
from workflows.pipelines.transport import Observation, assemble_messages

Row = dict[str, Any]


def aligned(original: Archive, alternate: list[Observation]) -> Archive:
    """Hold the order, eligible posts, messages, profile and randomization unit fixed."""
    if [r.post_id for r in alternate] != [r.post_id for r in original.observed]:
        raise ValueError("Loss masks would cover different public posts or occurrences")
    result = assemble_messages(alternate, original.profile, "plain")
    released = {m["stream_id"]: m["payload"] for m in result["messages"] if m["succeeded"]}
    if released != original.expected:
        raise ValueError("Unmodified alternate reception must match both assigned files")
    return original.model_copy(update={"observed": alternate})


def evaluate(root: Path, prior: Path, kind: LossKind, sizes: list[int], until: datetime) -> None:
    name = "thread-32k-live"
    path = root / "luna-loss-inputs.json"
    original = archive(prior / name)
    rows = json.loads(path.read_bytes())["observations"]
    trial = aligned(original, [Observation.model_validate(row) for row in rows])
    out = root / "luna-loss"
    out.mkdir(exist_ok=True)
    for pct in sizes:
        dest = out / f"{kind}-{pct:02}.json"
        reference = root / "followup-loss" / name / dest.name
        first = json.loads(reference.read_bytes())
        identity = {
            "seed": SEED,
            "original": digest(reference),
            "alternate": digest(path),
            "runner": digest(Path(__file__)),
            "masks": digest(Path(__file__).with_name("replay_transport_followups.py")),
        }
        if dest.exists():
            if json.loads(dest.read_bytes())["identity"] != identity:
                raise ValueError("Loss replay inputs changed")
            continue
        result = point(trial, kind, pct, until)
        if any(result[k] != first[k] for k in ("kind", "percent", "masks", "removed_total")):
            raise ValueError("Trial counts or loss coverage differ")
        write_json(dest, {**result, "identity": identity})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--prior-dir", type=Path, required=True)
    parser.add_argument("--kind", choices=("reply", "post", "burst"), required=True)
    parser.add_argument("--sizes", nargs="+", type=int, choices=SIZES, default=list(SIZES))
    parser.add_argument("--until", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    if args.until.tzinfo is None or len(set(args.sizes)) != len(args.sizes):
        parser.error("Use an explicit time offset and distinct loss levels")
    evaluate(args.root, args.prior_dir, args.kind, args.sizes, args.until)
