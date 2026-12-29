"""Replay post and reply losses on the archived unequal-size and 32 KiB transfers."""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from analyze_transport_eval import public_replies_from_sender
from loguru import logger
from pydantic import BaseModel
from run_transport_eval import write_json
from run_transport_replications import digest

from services.transport_evaluation import LossKind, surviving_observations
from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.transport_codec import TransportProfile

Row = dict[str, Any]
SIZES = (5, 10, 15, 20, 25, 30, 40)
TRANSFERS = ("thread-32k-live", "thread-mixed1024")
SEED = 27122404


class Archive(BaseModel):
    """Fixed strict receiver decisions in the actual emission order."""

    name: str
    observed: list[Observation]
    expected: dict[int, str]
    profile: TransportProfile


def archive(run: Path) -> Archive:
    folder = run / "sample-0000"
    manifest = json.loads((run / "manifest.json").read_bytes())
    profile = TransportProfile.model_validate(manifest["profile"])
    results = json.loads((folder / "result.json").read_bytes())
    expected = {int(k): v for k, v in results["expected"].items()}
    for key, text in expected.items():
        path = folder / f"recovered-{key}.txt"
        if (
            path.read_bytes() != text.encode()
            or digest(path) != manifest["payload_file_sha256"][key]
        ):
            raise ValueError("File does not match the recorded input")
    rows = json.loads((folder / "observations.json").read_bytes())["observations"]
    observations = [Observation.model_validate(r) for r in rows]
    if assemble_messages(observations, profile, "plain") != results["receiver"]:
        raise ValueError("Prior receiver output does not reproduce")
    by_id = {row.comment_id: row for row in observations}
    replies = public_replies_from_sender(folder, results["sender"])
    if (
        len(replies) != len(rows)
        or len(by_id) != len(rows)
        or set(by_id) != {r["id"] for r in replies}
    ):
        raise ValueError("Not a one-to-one correspondence")
    if any(by_id[r["id"]].post_id != r["post_id"] for r in replies):
        raise ValueError("Mismatched post")
    return Archive(
        name=run.name,
        expected=expected,
        observed=[by_id[r["id"]] for r in replies],
        profile=profile,
    )


def survivors(
    trial: Archive, kind: LossKind, percent: int, draws: int
) -> Iterator[list[Observation]]:
    rows = trial.observed
    if kind == "burst":
        n = round(len(rows) * percent / 100)
        for start in range(len(rows) - n + 1):
            yield rows[:start] + rows[start + n :]
    else:
        rng = random.Random(f"{SEED}/{trial.name}/{kind}/{percent}")
        for _ in range(draws):
            yield surviving_observations(rows, kind, percent, rng)


def point(trial: Archive, kind: LossKind, percent: int, until: datetime, draws: int = 1000) -> Row:
    count = exact = wrong = removed = 0
    per_file = [0 for _ in trial.expected]
    for remaining in survivors(trial, kind, percent, draws):
        if datetime.now(UTC) >= until:
            raise SystemExit("Stopped before completing the current point")
        result = assemble_messages(remaining, trial.profile, "plain")
        released = {m["stream_id"]: m["payload"] for m in result["messages"] if m["succeeded"]}
        count += 1
        exact += released == trial.expected
        removed += len(trial.observed) - len(remaining)
        wrong += sum(trial.expected.get(k) != s for k, s in released.items())
        for i, text in trial.expected.items():
            per_file[i] += released.get(i) == text
    return {
        "kind": kind,
        "percent": percent,
        "masks": count,
        "both_exact": exact,
        "files": per_file,
        "wrong": wrong,
        "removed_total": removed,
    }


def _manifest(trial: Archive, source: Path, output: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    files = [
        Path(__file__),
        root / "src/services/transport_evaluation.py",
        root / "src/workflows/pipelines/transport.py",
        root / "src/workflows/utils/transport_codec.py",
        source / "manifest.json",
        source / "sample-0000/observations.json",
        source / "sample-0000/result.json",
        source / "sample-0000/generation.jsonl",
    ]
    data = {
        "sha256": {p.name: digest(p) for p in files},
        "seed": SEED,
        "replies": len(trial.observed),
        "active_posts": len({r.post_id for r in trial.observed}),
        "name": trial.name,
    }
    path = output / "inputs.json"
    if path.exists() and json.loads(path.read_bytes()) != data:
        raise ValueError("Archived records or replay code changed")
    write_json(path, data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--until", required=True, type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.until.tzinfo is None:
        parser.error("Use an explicit UTC offset")
    log = logger.bind(component="FollowupLoss", trace_id=uuid4().hex)
    for name in TRANSFERS:
        source, out = args.prior_dir / name, args.out / name
        out.mkdir(exist_ok=True, parents=True)
        trial = archive(source)
        _manifest(trial, source, out)
        for kind in ("reply", "post", "burst"):
            for pct in SIZES:
                path = out / f"{kind}-{pct:02}.json"
                if not path.exists():
                    write_json(path, point(trial, kind, pct, args.until))
                    log.info("loss_cell_finished", trial=name, kind=kind, percent=pct)


if __name__ == "__main__":
    main()
