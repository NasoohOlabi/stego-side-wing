"""Freeze independent local transport batches and four untouched controls per post.

The controls are withheld before topic extraction. One is a complete root
without its descendants, three are leaves from outside that root's subtree.
All published aggregate counts can be reproduced without a network service.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import string
from collections import Counter
from pathlib import Path
from typing import Any

import prepare_transport_posts as prep
from pydantic import BaseModel, Field, validate_call

from workflows.utils.text_utils import flatten_comments

Row = dict[str, Any]
ROOT = Path(__file__).resolve().parents[1]
SEED = 27122026
BATCH_SIZE = 28


class Candidate(BaseModel):
    """An eligible snapshot and its disjoint archived replies, before assignment."""

    post: Row
    withheld: list[Row] = Field(min_length=4, max_length=4)
    source_sha256: str
    angle_hash: str
    capacity: int


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _eligible(row: Row, counts: Counter[str]) -> bool:
    text = _words(row["body"])
    return 3 <= len(text.split()) <= 150 and counts[text] == 1


def _remove(nodes: list[Row], excluded: set[str]) -> list[Row]:
    return [
        {**row, "replies": _remove(row.get("replies") or [], excluded)}
        for row in nodes
        if row["id"] not in excluded
    ]


def _holdouts(roots: list[Row], seed: str) -> list[Row]:
    """Withhold only replies whose original parent still exists in the source."""
    comments = flatten_comments(roots)
    counts = Counter(_words(row["body"]) for row in comments)
    rng = random.Random(seed)
    options = [r for r in roots if _eligible(r, counts)]
    rng.shuffle(options)
    for root in sorted(options, key=lambda x: len(flatten_comments([x]))):
        outside = flatten_comments([r for r in roots if r is not root])
        if len(outside) < 10:
            break
        leaves = [r for r in outside if not r.get("replies") and _eligible(r, counts)]
        if len(leaves) >= 3:
            return [{**c, "replies": []} for c in [root, *rng.sample(leaves, 3)]]
    return []


def excluded_files(prior: Path) -> set[str]:
    """Exclude the earlier transport panels, older benchmark sources and fresh pairs."""
    excluded: set[str] = set()
    for path in prior.glob("thread-*/panel.json"):
        excluded.update(json.loads(path.read_bytes())["files"])
    if not excluded or not (prior / "thread-32k-live/manifest.json").is_file():
        raise ValueError("Missing previous trial panels")
    for path in prior.glob("*/manifest.json"):
        excluded.update(json.loads(path.read_bytes()).get("snapshots", {}))
    for folder in (
        "metrics/benchmark/prepared_angles",
        "metrics/benchmark/arctic_shift_recovery_pilot_20260926/prepared_angles",
        "datasets/news_angles",
        "datasets/news_researched",
        "datasets/news_url_fetched",
    ):
        excluded.update(p.name for p in (ROOT / folder).glob("*.json"))
    for path in (ROOT / "metrics/zlg_comparison_runs").glob(
        "*fresh*/comparison_dataset/paired_rows.jsonl"
    ):
        with path.open(encoding="utf-8") as source:
            excluded.update(json.loads(line)["post_id"] + ".json" for line in source)
    return excluded


def _candidate(path: Path, pipeline: prep.GenAnglesPipeline) -> Candidate | None:
    raw = path.read_bytes()
    source = json.loads(raw)
    if source.get("id") != path.stem or not source.get("title"):
        return None
    prepared = prep.bounded_thread(source, 127)
    holds = _holdouts(prepared["comments"], f"{SEED}/{path.stem}")
    if not holds:
        return None
    prepared["comments"] = _remove(prepared["comments"], {c["id"] for c in holds})
    post = pipeline.preview_post(prepared)["post"]
    capacity = prep.selection_channel_capacity_report(post)
    if capacity["recoverable_capacity_bits"] < 6 or capacity["tangent_choices"] < 2:
        return None
    signature = [prep.angle_signature(a) for a in prep.flatten_nested_angles(post)]
    return Candidate(
        post=post,
        withheld=holds,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        angle_hash=prep.stable_hash(signature),
        capacity=capacity["recoverable_capacity_bits"],
    )


def _sources(name: str, excluded: set[str]) -> list[Path]:
    paths = sorted(p for p in (ROOT / "datasets" / name).glob("*.json") if p.name not in excluded)
    random.Random(f"{SEED}/{name}").shuffle(paths)
    return paths


def _select(
    name: str, requested: int, used: set[str], angles: set[str], titles: set[str]
) -> list[Candidate]:
    pipeline = prep.GenAnglesPipeline()
    selected = []
    for path in _sources(name, used):
        if name == "javahelp_cleaned" and path.stat().st_size < 7000:
            continue
        row = _candidate(path, pipeline)
        if not row or row.angle_hash in angles or _words(row.post["title"]) in titles:
            continue
        selected.append(row)
        used.add(path.name)
        angles.add(row.angle_hash)
        titles.add(_words(row.post["title"]))
        if len(selected) == requested:
            break
    return selected


def _save(path: Path, data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _batch(destination: Path, rows: list[Candidate], seed: int) -> Row:
    (destination / "posts").mkdir(parents=True)
    records = {}
    controls = {}
    for row in rows:
        key = str(row.post["id"])
        digest = _save(destination / "posts" / f"{key}.json", row.post)
        records[key] = {**row.model_dump(exclude={"post", "withheld"}), "prepared_sha256": digest}
        controls[key] = row.withheld
    rng = random.Random(seed)
    payloads = ["".join(rng.choices(string.ascii_letters + string.digits, k=8)) for _ in range(2)]
    for slot, text in enumerate(payloads):
        (destination / f"input-{slot}.txt").write_bytes(text.encode())
    return {
        "seed": seed,
        "posts": records,
        "payloads": [hashlib.sha256(t.encode()).hexdigest() for t in payloads],
        "controls_sha256": _save(destination / "controls.json", controls),
    }


@validate_call
def freeze(prior: Path, out: Path, *, batches: int = 30, news_limit: int = 15) -> None:
    """Assign whole panels by source availability before seeing any model outputs."""
    if not 0 < news_limit < batches or out.exists():
        raise ValueError("Use a new directory and positive quotas for both archives")
    prep.configure_preparation(32)
    used = excluded_files(prior)
    angles = {
        x["angle_hash"]
        for f in prior.glob("thread-*/panel.json")
        for x in json.loads(f.read_bytes())["files"].values()
    }
    titles: set[str] = set()
    out.mkdir(parents=True)
    exclusions = _save(out / "exclusions.json", sorted(used))
    news = _select("news_cleaned", news_limit * BATCH_SIZE, used, angles, titles)
    n = len(news) // BATCH_SIZE
    java = _select("javahelp_cleaned", (batches - n) * BATCH_SIZE, used, angles, titles)
    if not n or len(java) != (batches - n) * BATCH_SIZE:
        raise ValueError(f"Too few sources (news={len(news)}, java={len(java)})")
    plan = _assign(out, news, java)
    _save(out / "plan.json", {"seed": SEED, "excluded_sha256": exclusions, "batches": plan})


def _assign(out: Path, news: list[Candidate], java: list[Candidate]) -> dict[str, Row]:
    panels = [
        (domain, rows[start : start + BATCH_SIZE])
        for domain, rows in (("news", news), ("javahelp", java))
        for start in range(0, len(rows) - BATCH_SIZE + 1, BATCH_SIZE)
    ]
    random.Random(SEED).shuffle(panels)
    plan = {}
    for i, (domain, batch) in enumerate(panels):
        name = f"batch-{i:02d}"
        plan[name] = {**_batch(out / name, batch, SEED + 100 + i), "domain": domain}
    if len({v for r in plan.values() for v in r["payloads"]}) != 2 * len(plan):
        raise ValueError("Duplicate payload")
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    freeze(args.prior_dir, args.out)
