"""Run a bounded slice of the preassigned batches through the existing live evaluator."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import run_transport_eval as live
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, validate_call

Row = dict[str, Any]
SENDER_MODEL = "prism-ml/bonsai-27b"


class Assignment(BaseModel):
    """Pinned source and input digests for a single two-file transfer."""

    model_config = ConfigDict(extra="forbid")
    domain: str
    seed: int
    controls_sha256: str
    payloads: list[str] = Field(min_length=2, max_length=2)
    posts: dict[str, Row] = Field(min_length=28, max_length=28)

    def verify(self, panel: Path) -> None:
        files = {f"{i}.json": r["prepared_sha256"] for i, r in self.posts.items()}
        current = {p.name: digest(p) for p in (panel / "posts").glob("*.json")}
        inputs = [digest(panel / f"input-{i}.txt") for i in range(2)]
        if files != current or inputs != self.payloads:
            raise ValueError(f"Unmatched panel or payload at {panel.name}")
        if digest(panel / "controls.json") != self.controls_sha256:
            raise ValueError(f"Unmatched control set at {panel.name}")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assignments(root: Path) -> dict[str, Assignment]:
    panel = root / "panels"
    plan = json.loads((panel / "plan.json").read_bytes())
    if digest(panel / "exclusions.json") != plan["excluded_sha256"]:
        raise ValueError("Unmatched exclusion list")
    prior = set(json.loads((panel / "exclusions.json").read_bytes()))
    batches = {k: Assignment.model_validate(v) for k, v in plan["batches"].items()}
    if set(batches) != {f"batch-{i:02d}" for i in range(len(batches))}:
        raise ValueError("Batches must be contiguous and zero-based")
    names = {f"{k}.json" for batch in batches.values() for k in batch.posts}
    angles = {row["angle_hash"] for b in batches.values() for row in b.posts.values()}
    if len(names) != 28 * len(batches) or names & prior or len(angles) != len(names):
        raise ValueError("Overlapping posts or topic lists")
    if len({h for b in batches.values() for h in b.payloads}) != 2 * len(batches):
        raise ValueError("Repeated input")
    return batches


def settings() -> Row:
    return {
        "model": SENDER_MODEL,
        "payload_bytes": 8,
        "compress": False,
        "streams": 2,
        "data_bytes": 16,
        "parity_bytes": 12,
        "angle_limit": 0,
        "context_topic_bits": None,
        "post_limit": 0,
        "max_frames_per_post": 2,
        "placements": 1,
        "max_retries": 0,
        "ranked_validation": True,
        "reject_source_overlap": False,
        "structured_replies": True,
        "no_thinking": True,
        "interleave_depth": 1,
        "fragment_bits": 4,
        "roster_slot_bits": 1,
        "exclude_posts": [],
        "allow_reused_angles": False,
        "prompt_style": "anchored",
        "loss_trials": 100,
    }


def _arguments(root: Path, key: str, plan: Assignment, until: datetime) -> argparse.Namespace:
    panel = root / "panels" / key
    inputs = [panel / f"input-{i}.txt" for i in range(2)]
    return argparse.Namespace(
        run_dir=root / "replication" / key,
        angles_dir=panel / "posts",
        samples=1,
        seed=plan.seed,
        payload_file=inputs,
        file_payloads=[p.read_bytes().decode("utf-8") for p in inputs],
        until=until,
        **settings(),
    )


@validate_call
def replicate(root: Path, key: str, plan: Assignment, until: datetime) -> None:
    plan.verify(root / "panels" / key)
    args = _arguments(root, key, plan, until)
    if any(len(text.encode()) != 8 for text in args.file_payloads):
        raise ValueError("Expected two eight-byte files")
    live.configure_local_eval(args)
    profile = live.trial_profile(args)
    posts, hashes = live.load_trial_posts(args, profile)
    if set(hashes) != {f"{name}.json" for name in plan.posts}:
        raise ValueError("Some assigned snapshots are ineligible")
    live.pin_trial_manifest(args, profile, hashes)
    live.check_trial_stop(args)
    live.evaluate_sample(args, posts, profile, 0, recover_pending=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument(
        "--batches", nargs="+", required=True, help="Space-separated zero-based numbers", type=int
    )
    parser.add_argument("--until", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    plans = assignments(args.root)
    keys = [f"batch-{i:02d}" for i in args.batches]
    if not set(keys) <= plans.keys() or len(set(keys)) != len(keys) or args.until.tzinfo is None:
        parser.error("Provide unique assigned batches and an offset-aware end time")
    log = logger.bind(component="Replication", trace_id=uuid4().hex)
    for key in keys:
        if datetime.now(UTC) >= args.until or (args.root / "STOP").exists():
            break
        log.info("replication_start", batch=key)
        replicate(args.root, key, plans[key], args.until)
        log.info("replication_end", batch=key)


if __name__ == "__main__":
    main()
