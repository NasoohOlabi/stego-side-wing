"""Verify blinded turns and summarize paired differences with a whole-batch bootstrap."""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any

import judge_transport_eval as judge
from analyze_transport_eval import read_json_lines
from review_transport_writing import MODELS, SEED, tasks
from run_transport_eval import write_json
from run_transport_replications import digest

from workflows.utils.comment_overlap import CommentIndex
from workflows.utils.protocol_utils import stable_hash

Row = dict[str, Any]
METRICS = ("thread_relevance", "writing_quality")


def paired_interval(data: dict[str, list[int]], draws: int = 10000) -> list[float]:
    """Resample assigned batches, keeping sibling pairs intact within each draw."""
    grouped = [(sum(values), len(values)) for _, values in sorted(data.items()) if values]
    if not grouped:
        raise ValueError("No complete score pairs")
    rng = random.Random(SEED)
    estimates: list[float] = []
    for _ in range(draws):
        sample = rng.choices(grouped, k=len(grouped))
        estimates.append(sum(v for v, _n in sample) / sum(n for _v, n in sample))
    estimates.sort()
    return [estimates[int(p * (draws - 1))] for p in (0.025, 0.975)]


def score_summary(rows: list[Row], metric: str) -> Row:
    pairs = [r for r in rows if isinstance(r[metric], dict)]
    if not pairs:
        return {"valid": 0}
    differences: dict[str, list[int]] = defaultdict(list)
    for row in pairs:
        differences[row["batch"]].append(row[metric]["generated"] - row[metric]["historical"])
    result = {"valid": len(pairs), "batches": len(differences)}
    values = [value for entries in differences.values() for value in entries]
    return {
        **result,
        **{arm: mean(r[metric][arm] for r in pairs) for arm in ("generated", "historical")},
        "mean_difference": mean(values),
        "ci95": paired_interval(differences),
        "generated_higher": sum(v > 0 for v in values),
        "equal": values.count(0),
        "historical_higher": sum(v < 0 for v in values),
    }


def preference(outcomes: Row) -> str:
    first, second = outcomes.get("generated"), outcomes.get("historical")
    if first is None or second is None:
        return "invalid"
    if first == second:
        return first
    if "tie" in (first, second):
        return "tie_in_one_order"
    return "always_first" if first == "generated" else "always_second"


def _prompt_check(record: Row, turn: Row, task: Row, model: str) -> None:
    if record["key"] != stable_hash([task, model, 192]) or turn["user_prompt"] != task["prompt"]:
        raise ValueError("Review order or prompt differs from the frozen slate")
    if turn["model"] != model or turn["temperature"] != 0 or turn["max_tokens"] != 192:
        raise ValueError("Review model or sampling settings changed")
    if any(record[k] != task[k] for k in ("pair_id", "post_id", "metric", "arm", "other")):
        raise ValueError("Incorrect pair or arm in judgment")
    if record["value"] != judge.parse_score(task, turn["response"]):
        raise ValueError("Recorded judgment does not reproduce from the raw response")


def verify_records(folder: Path, slate: Row, model: str) -> list[Row]:
    workload = tasks(slate, model)
    header = json.loads((folder / "manifest.json").read_bytes())
    if header["slate_sha256"] != digest(folder.parent / "slate.json") or header[
        "task_hash"
    ] != stable_hash(workload):
        raise ValueError("Changed prompts or assignments in the review")
    rows = read_json_lines(folder / "judgments.jsonl")
    turns = read_json_lines(folder / "turns.jsonl")
    calls = read_json_lines(folder / "calls.jsonl")
    if not len(workload) == len(rows) == len(calls):
        raise ValueError(
            "Incomplete review or additional attempts. Reconcile calls before analysis."
        )
    answers = iter(turns)
    for record, call, task in zip(rows, calls, workload, strict=True):
        if call["success"]:
            _prompt_check(record, next(answers), task, model)
        elif record["value"] is not None or record["key"] != stable_hash([task, model, 192]):
            raise ValueError("Failed review did not remain missing")
    if next(answers, None) is not None:
        raise ValueError("Unmatched review turns")
    return rows


def pair_outcomes(slate: Row, records: list[Row]) -> list[Row]:
    by_pair: dict[str, dict[str, Row]] = defaultdict(lambda: defaultdict(dict))
    for row in records:
        votes = by_pair[row["pair_id"]][row["metric"]]
        if row["arm"] in votes:
            raise ValueError("Duplicate review task")
        votes[row["arm"]] = row["value"]
    out = []
    for pair in slate["pairs"]:
        votes = by_pair[pair["pair_id"]]
        entry = {
            k: pair[k] for k in ("pair_id", "batch", "domain", "whole_overlap", "eight_overlap")
        }
        for metric in METRICS:
            arms = votes[metric]
            valid = all(arms.get(k) is not None for k in ("generated", "historical"))
            entry[metric] = arms if valid else None
        entry["human_likeness"] = preference(votes["human_likeness"])
        out.append(entry)
    return out


def agreement(a: list[Row], b: list[Row]) -> Row:
    ordered = list(zip(a, b, strict=True))
    if any(left["pair_id"] != right["pair_id"] for left, right in ordered):
        raise ValueError("Reviewers judged different pairs")
    key = "human_likeness"
    valid = [(i[key], j[key]) for i, j in ordered if "invalid" not in (i[key], j[key])]
    stable = {"generated", "historical", "tie"}
    both = [(i, j) for i, j in valid if i in stable and j in stable]
    return {
        "common_valid": len(valid),
        "both_stable": len(both),
        "stable_agreement": sum(i == j for i, j in both),
        "both_historical": both.count(("historical", "historical")),
        "both_generated": both.count(("generated", "generated")),
        "joint_outcomes": dict(Counter(f"{i}/{j}" for i, j in valid)),
    }


def _outcomes(rows: list[Row]) -> Row:
    return {
        "pairs": len(rows),
        "human_likeness": dict(Counter(d["human_likeness"] for d in rows)),
        **{metric: score_summary(rows, metric) for metric in METRICS},
    }


def _sample(slate: Row) -> Row:
    pairs = slate["pairs"]
    return {
        "assigned": sum(s["assigned"] for s in slate["batches"].values()),
        "emitting": sum(s["emitting"] for s in slate["batches"].values()),
        "eligible": sum(s["eligible"] for s in slate["batches"].values()),
        "selected": len(pairs),
        "domains": dict(Counter(p["domain"] for p in pairs)),
        "batches": len({p["batch"] for p in pairs}),
        "root": sum(p["root"] for p in pairs),
        "whole_overlap": sum(p["whole_overlap"] for p in pairs),
        "eight_overlap": sum(p["eight_overlap"] for p in pairs),
        "historical_eight_overlap": sum(p["historical_eight_overlap"] for p in pairs),
        "generated_median_words": median(p["generated_length"] for p in pairs),
        "historical_median_words": median(p["historical_length"] for p in pairs),
    }


def without_source_matches(slate: Row) -> set[str]:
    """Keep the original matches but omit observed overlap on either side for a sensitivity check."""
    return {
        p["pair_id"]
        for p in slate["pairs"]
        if not (
            p["whole_overlap"]
            or p["eight_overlap"]
            or p["historical_eight_overlap"]
            or CommentIndex([p["historical"]]).match(p["generated"]).exact
        )
    }


def summarize(root: Path) -> Row:
    folder = root / "writing"
    slate = json.loads((folder / "slate.json").read_bytes())
    out: Row = {"sample": _sample(slate)}
    retained = without_source_matches(slate)
    paired = []
    for reviewer, model in MODELS.items():
        records = verify_records(folder / reviewer, slate, model)
        rows = pair_outcomes(slate, records)
        paired.append(rows)
        out[reviewer] = {
            "model": model,
            "invalid_calls": sum(r["value"] is None for r in records),
            "calls": len(records),
            **_outcomes(rows),
            "without_source_matches": _outcomes([r for r in rows if r["pair_id"] in retained]),
            "domains": {
                d: _outcomes([r for r in rows if r["domain"] == d])
                for d in sorted({r["domain"] for r in rows})
            },
        }
    out["agreement"] = agreement(*paired)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    write_json(args.root / "writing/analysis.json", summarize(args.root))
