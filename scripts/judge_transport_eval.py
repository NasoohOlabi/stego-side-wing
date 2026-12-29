"""Locally judge generated replies against historical siblings under the same parent.

Only public replies and frozen source posts enter the slate. The model sees
neither source labels nor message or frame metadata. A pair is judged in both
orders and each candidate gets independent relevance and writing scores.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from typing import Any

import run_human_likeness_judge as pairwise
import run_thread_quality_judge as pointwise
from analyze_transport_eval import is_usable_comment, observed_comments, read_json, read_json_lines
from pydantic import BaseModel
from run_transport_eval import (
    ROOT,
    LocalEvaluationLLM,
    TrialJournal,
    configure_local_eval,
    write_json,
)

from services.evaluation_template import render_evaluation_template
from workflows.utils.protocol_utils import stable_hash

Row = dict[str, Any]
TEMPLATES = {
    **pointwise.METRICS,
    "human_likeness": ROOT / "config/evaluation_prompts/human_likeness_pairwise_v1.txt",
}


class Pair(BaseModel):
    """Two sibling replies and the public context shared by both."""

    pair_id: str
    post_id: str
    thread_context: str
    generated: str
    historical: str


def _parent(row: Row, post_id: str) -> str:
    value = str(row.get("parent_id") or "")
    return "" if value in ("", post_id, f"t3_{post_id}") else value.removeprefix("t1_")


def _pairs(post: Row, replies: list[Row], rng: random.Random) -> list[Pair]:
    key = str(post["id"])
    context = "\n".join(str(post.get(k) or "") for k in ("title", "selftext")).strip()
    siblings: dict[str, list[Row]] = defaultdict(list)
    comments = observed_comments(post)
    parents = {str(c.get("id")).removeprefix("t1_"): c.get("body") for c in comments}
    for comment in comments:
        if is_usable_comment(comment):
            siblings[_parent(comment, key)].append(comment)
    rng.shuffle(replies)
    pairs: list[Pair] = []
    for row in replies:
        parent = _parent(row, key)
        if not siblings[parent] or (parent and not parents.get(parent)):
            continue
        control = siblings[parent].pop(rng.randrange(len(siblings[parent])))
        pairs.append(
            Pair(
                pair_id=stable_hash([key, parent, row["id"], control["id"]]),
                post_id=key,
                thread_context=context + ("\n\n" + str(parents[parent]) if parent else ""),
                generated=row["body"],
                historical=control["body"],
            )
        )
    return pairs


def _slate(source: Path, angles: Path, seed: int, limit: int) -> list[Pair]:
    manifest = read_json(source.parent / "manifest.json")
    replies: dict[str, list[Row]] = defaultdict(list)
    for row in read_json(source / "public_replies.json")["replies"]:
        replies[row["post_id"]].append(row)
    rng = random.Random(seed)
    pools: list[list[Pair]] = []
    for name, digest in manifest["snapshots"].items():
        raw = (angles / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Source snapshot changed: {name}")
        post = json.loads(raw)
        if post["id"] in replies:
            pools.append(_pairs(post, replies[post["id"]], rng))
    # Take one available pair per thread before sampling a second pair.
    rng.shuffle(pools)
    slate: list[Pair] = []
    while any(pools) and len(slate) < limit:
        slate.extend(pool.pop() for pool in pools if pool)
    return slate[:limit]


def pair_tasks(pair: Pair, templates: dict[str, str]) -> list[Row]:
    tasks: list[Row] = []
    for arm, other in (("generated", "historical"), ("historical", "generated")):
        fields = {
            "thread_context": pair.thread_context,
            "candidate": getattr(pair, arm),
            "candidate_a": getattr(pair, arm),
            "candidate_b": getattr(pair, other),
        }
        for metric, template in templates.items():
            tasks.append(
                {
                    "pair_id": pair.pair_id,
                    "post_id": pair.post_id,
                    "metric": metric,
                    "arm": arm,
                    "other": other,
                    "prompt": render_evaluation_template(template, fields),
                }
            )
    return tasks


def score_task(task: Row, llm: LocalEvaluationLLM, model: str, journal: TrialJournal) -> Row:
    key = stable_hash([task, model, llm.limit])
    if (cached := journal.previous(key)) is not None:
        return cached
    row = {k: v for k, v in task.items() if k != "prompt"}
    try:
        raw = llm.call_llm(task["prompt"], provider="lm_studio", model=model, temperature=0.0)
    except (RuntimeError, ValueError, OSError) as exc:
        row["error"] = type(exc).__name__
        raw = ""
    row["value"] = parse_score(task, raw)
    return journal.record(key, row)


def parse_score(task: Row, raw: str) -> str | int | None:
    if task["metric"] != "human_likeness":
        return pointwise.parse_result(raw)["score"]
    labels = {"method_a": task["arm"], "method_b": task["other"]}
    result = pairwise.parse_result(raw, labels)
    return "tie" if result["winner"] == "tie" else result["winning_method"]


def _rescore(args: argparse.Namespace, tasks: list[Row]) -> list[Row]:
    records = read_json_lines(args.run_dir / "judgments.jsonl")
    turns = read_json_lines(args.run_dir / "turns.jsonl")
    rows = []
    for record, turn, task in zip(records, turns, tasks, strict=True):
        if (
            record["key"] != stable_hash([task, args.model, 192])
            or turn["user_prompt"] != task["prompt"]
            or turn["model"] != args.model
        ):
            raise ValueError("A model turn does not match the recorded judgment")
        rows.append({**record, "value": parse_score(task, turn["response"])})
    return rows


def _live(args: argparse.Namespace, tasks: list[Row]) -> list[Row]:
    journal = TrialJournal(args, args.run_dir / "judgments.jsonl")
    llm = LocalEvaluationLLM(args.run_dir / "calls.jsonl", "judge", max_tokens=192)
    rows = [score_task(task, llm, args.model, journal) for task in tasks]
    if journal.position != len(journal.rows):
        raise ValueError("The previous journal contains extra judgments. Use a new directory.")
    return rows


def paired_summary(rows: list[Row], metric: str) -> Row:
    grouped: dict[str, Row] = defaultdict(dict)
    for row in rows:
        if row["metric"] == metric:
            grouped[row["pair_id"]][row["arm"]] = row["value"]
    valid = [
        g
        for g in grouped.values()
        if all(g.get(k) is not None for k in ("generated", "historical"))
    ]
    result: Row = {"pairs": len(grouped), "valid_pairs": len(valid)}
    if metric == "human_likeness":
        result["both_orders"] = dict(
            Counter(
                g["generated"] if g["generated"] == g["historical"] else "order_sensitive"
                for g in valid
            )
        )
    elif valid:
        for arm in ("generated", "historical"):
            values = [g[arm] for g in valid]
            result[arm] = {"median": median(values), "mean": mean(values)}
        result["mean_paired_difference"] = mean(g["generated"] - g["historical"] for g in valid)
    return result


def _run(args: argparse.Namespace) -> None:
    templates = {k: p.read_text(encoding="utf-8") for k, p in TEMPLATES.items()}
    slate = _slate(args.sample_dir, args.angles_dir, args.seed, args.max_pairs)
    if not slate:
        raise ValueError("No matching historical replies under the same parents")
    tasks = [task for pair in slate for task in pair_tasks(pair, templates)]
    random.Random(args.seed).shuffle(tasks)
    rows = _rescore(args, tasks) if args.rescore else _live(args, tasks)
    summary = {
        "model": args.model,
        "seed": args.seed,
        "pairs": len(slate),
        "posts": len({p.post_id for p in slate}),
        "template_sha256": {
            k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in TEMPLATES.items()
        },
        "invalid_answers": sum(row["value"] is None for row in rows),
        **{metric: paired_summary(rows, metric) for metric in templates},
    }
    write_json(args.run_dir / ("rescored.json" if args.rescore else "summary.json"), summary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-dir", required=True, type=Path)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument(
        "--angles-dir", type=Path, default=ROOT / "metrics/benchmark/prepared_angles"
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--seed", type=int, default=4161)
    parser.add_argument("--max-pairs", type=int, default=64)
    parser.add_argument(
        "--rescore", action="store_true", help="Reparse a complete local turn log offline"
    )
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.set_defaults(prompt_style="anchored")
    args = parser.parse_args()
    if args.max_pairs < 1 or (args.until and args.until.tzinfo is None):
        parser.error("Use a positive pair count and include a timezone with --until")
    if not args.rescore:
        configure_local_eval(args)
    _run(args)


if __name__ == "__main__":
    main()
