"""Paired, exploratory transfer check on four overlapping high-capacity panels."""

from __future__ import annotations

import argparse
import json
import random
import shutil
import string
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from analyze_transport_eval import read_json_lines
from run_transport_eval import ROOT, write_json
from run_transport_replications import SENDER_MODEL, Assignment, assignments, digest, settings
from summarize_transport_validity import verify_calls

from workflows.pipelines.transport import Observation, assemble_messages
from workflows.utils.transport_codec import TransportProfile

Row = dict[str, Any]
SEED = 27122408
ORDERS = ((4, 8), (8, 4), (8, 4), (4, 8))


def panels(specs: dict[str, Assignment]) -> list[list[tuple[str, str]]]:
    rng = random.Random(SEED)
    groups: list[list[tuple[str, str]]] = [[] for _ in ORDERS]
    for domain, size in (("news", 16), ("javahelp", 12)):
        available = sorted(
            (key, name)
            for name, spec in specs.items()
            if spec.domain == domain
            for key, row in spec.posts.items()
            if row["capacity"] >= 9
        )
        if len(available) < size * len(groups):
            raise ValueError(f"Too few eligible posts in {domain}")
        rng.shuffle(available)
        for i, group in enumerate(groups):
            group.extend(available[i * size : (i + 1) * size])
    return groups


def _inputs(folder: Path, seed: int) -> list[str]:
    rng = random.Random(seed)
    hashes = []
    for i in range(2):
        data = "".join(rng.choices(string.ascii_letters + string.digits, k=8)).encode()
        target = folder / f"input-{i}.txt"
        if target.exists() and target.read_bytes() != data:
            raise ValueError("Mismatched paired files")
        target.write_bytes(data)
        hashes.append(digest(target))
    return hashes


def _copy_panel(
    root: Path, folder: Path, pairs: list[tuple[str, str]], specs: dict[str, Assignment]
) -> dict[str, str]:
    snapshots = {}
    for key, name in pairs:
        source = root / "panels" / name / "posts" / f"{key}.json"
        target = folder / "posts" / source.name
        if not target.exists():
            shutil.copyfile(source, target)
        if digest(target) != specs[name].posts[key]["prepared_sha256"]:
            raise ValueError("Changed source")
        snapshots[source.name] = digest(target)
    return snapshots


def prepare(root: Path) -> None:
    specs = assignments(root)
    plan = {}
    seen = {h for spec in specs.values() for h in spec.payloads}
    for i, pairs in enumerate(panels(specs)):
        folder = root / "matched" / f"panel-{i}"
        (folder / "posts").mkdir(exist_ok=True, parents=True)
        snapshots = _copy_panel(root, folder, pairs, specs)
        seed = SEED + 100 + i
        payloads = _inputs(folder, seed)
        if seen.intersection(payloads) or len(set(payloads)) != 2:
            raise ValueError("Repeated matched input")
        seen.update(payloads)
        plan[folder.name] = {
            "seed": seed,
            "posts": snapshots,
            "inputs": payloads,
            "order": list(ORDERS[i]),
        }
    write_json(root / "matched/plan.json", plan)


def arm_arguments(folder: Path, seed: int, width: int, until: datetime) -> list[str]:
    slots = 2 if width == 4 else 1
    args = [sys.executable, str(ROOT / "scripts/run_transport_eval.py")]
    args.extend(
        ["--run-dir", str(folder / f"width-{width}"), "--angles-dir", str(folder / "posts")]
    )
    args.extend(["--model", SENDER_MODEL, "--payload-bytes", "8", "--streams", "2"])
    for stream in (0, 1):
        args.extend(["--payload-file", str(folder / f"input-{stream}.txt")])
    args.extend(["--seed", str(seed), "--fragment-bits", str(width)])
    args.extend(["--roster-slot-bits", str(slots - 1), "--max-frames-per-post", str(slots)])
    args.extend(
        ["--placements", "1", "--max-retries", "0", "--data-bytes", "16", "--parity-bytes", "12"]
    )
    args.extend(["--structured-replies", "--no-thinking", "--ranked-validation"])
    return [*args, "--until", until.isoformat()]


def _check_inputs(folder: Path, plan: Row) -> None:
    inputs = [digest(folder / f"input-{i}.txt") for i in range(2)]
    posts = {p.name: digest(p) for p in (folder / "posts").glob("*.json")}
    if inputs != plan["inputs"] or posts != plan["posts"]:
        raise ValueError("Mismatched comparison panel")


def run(root: Path, indices: list[int], until: datetime) -> None:
    plans = json.loads((root / "matched/plan.json").read_bytes())
    for i in indices:
        folder = root / "matched" / f"panel-{i}"
        plan = plans[folder.name]
        _check_inputs(folder, plan)
        for width in plan["order"]:
            if (root / "STOP").is_file() or datetime.now(UTC) >= until:
                return
            subprocess.run(arm_arguments(folder, plan["seed"], width, until), check=True, cwd=ROOT)


def _check_manifest(folder: Path, width: int, plan: Row) -> TransportProfile:
    manifest = json.loads((folder / "manifest.json").read_bytes())
    slots = 2 if width == 4 else 1
    expected = {
        **settings(),
        "seed": plan["seed"],
        "fragment_bits": width,
        "max_frames_per_post": slots,
        "roster_slot_bits": slots - 1,
    }
    if manifest["settings"] != expected or manifest["snapshots"] != plan["posts"]:
        raise ValueError("Unexpected arm configuration")
    if manifest["payload_file_sha256"] != plan["inputs"]:
        raise ValueError("Unpaired file inputs")
    return TransportProfile.model_validate(manifest["profile"])


def _sender(sample: Path, profile: TransportProfile, frames: list[Row]) -> Row:
    placed = read_json_lines(sample / "generation.jsonl")
    emitted = {(f["stream_id"], f["sequence"]) for f in frames if f["comment_id"] is not None}
    if not len(placed) == len(frames) == 2 * profile.block_frames or len(emitted) != sum(
        r["succeeded"] for r in placed
    ):
        raise ValueError("Incomplete paired run")
    usable = [
        sum(
            all((s, j * profile.parts + k) in emitted for k in range(profile.parts))
            for j in range(profile.block_bytes)
        )
        for s in range(2)
    ]
    return {
        "planned": len(placed),
        "emitted": len(emitted),
        "usable_bytes": usable,
        "words": sum(len(r["stego_text"].split()) for r in placed if r["succeeded"]),
    }


def check_arm(panel: Path, width: int, plan: Row) -> Row:
    folder = panel / f"width-{width}"
    profile = _check_manifest(folder, width, plan)
    sample = folder / "sample-0000"
    raw = json.loads((sample / "result.json").read_bytes())
    rows = json.loads((sample / "observations.json").read_bytes())["observations"]
    receiver = assemble_messages(
        [Observation.model_validate(row) for row in rows], profile, "plain"
    )
    if receiver != raw["receiver"]:
        raise ValueError("Unreproducible receiver decision")
    released = {
        m["stream_id"]: m["payload"].encode() for m in receiver["messages"] if m["succeeded"]
    }
    got = {int(p.stem.split("-")[1]): p.read_bytes() for p in sample.glob("recovered-*.txt")}
    expected = {i: (panel / f"input-{i}.txt").read_bytes() for i in range(2)}
    if got != released or (got == expected) != raw["exact"]:
        raise ValueError("Unverified paired release")
    return {
        **_sender(sample, profile, raw["sender"]["frames"]),
        "both": got == expected,
        "files": [got.get(i) == v for i, v in expected.items()],
        "wrong": sum(expected.get(i) != v for i, v in got.items()),
        "requests": verify_calls(folder, sample),
    }


def summarize(root: Path) -> None:
    plans = json.loads((root / "matched/plan.json").read_bytes())
    results = {}
    for key, plan in plans.items():
        folder = root / "matched" / key
        _check_inputs(folder, plan)
        results[key] = {str(width): check_arm(folder, width, plan) for width in plan["order"]}
    write_json(root / "matched/summary.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--phase", choices=("prepare", "run", "summarize"), required=True)
    parser.add_argument("--panels", nargs="+", type=int, choices=range(4), default=list(range(4)))
    parser.add_argument("--until", type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args.root)
    elif args.phase == "summarize":
        summarize(args.root)
    elif args.until and args.until.tzinfo:
        run(args.root, args.panels, args.until)
    else:
        parser.error("Provide an offset-aware --until time for the local live runs")
