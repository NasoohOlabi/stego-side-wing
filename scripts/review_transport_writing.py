"""Freeze a paired slate, then review anonymized texts with an independent local model."""

from __future__ import annotations

import argparse
import json
import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from fractions import Fraction
from itertools import product
from pathlib import Path
from typing import Any

import judge_transport_eval as judge
from analyze_transport_eval import read_json_lines
from pydantic import Field
from run_transport_eval import (
    LocalEvaluationLLM,
    TrialJournal,
    configure_local_eval,
    write_json,
)
from run_transport_replications import assignments, digest
from transport_validity_inputs import Panel, Reply, panel_inputs, public_replies

from workflows.utils.comment_overlap import CommentIndex
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.text_utils import flatten_comments

Row = dict[str, Any]
MODELS = {"qwen": "qwen/qwen3.5-9b", "mistral": "mistral-7b-instruct-v0.3"}
SEED = 27122505


class MatchedPair(judge.Pair):
    """Names and overlap flags stay in the local record, outside the rendered prompt."""

    batch: str
    domain: str
    root: bool
    generated_length: int = Field(ge=3)
    historical_length: int = Field(ge=3)
    whole_overlap: bool
    eight_overlap: bool
    historical_eight_overlap: bool


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def _closest(
    generated: list[Reply], historical: list[Reply], seed: str
) -> tuple[Reply, Reply] | None:
    options = []
    rng = random.Random(seed)
    for current, control in product(generated, historical):
        if current.post_id != control.post_id or current.parent_id != control.parent_id:
            continue
        low, high = sorted((word_count(current.body), word_count(control.body)))
        if low >= 3 and high <= 2 * low:
            options.append((Fraction(high, low), rng.random(), current, control))
    if not options:
        return None
    _, _, a, b = min(options, key=lambda x: x[:2])
    return a, b


def _pair(batch: str, domain: str, post: Row, current: Reply, control: Reply) -> MatchedPair:
    comments = {row["id"]: row["body"] for row in flatten_comments(post["comments"])}
    context = post["title"]
    if current.parent_id is not None:
        context += "\n\n" + comments[current.parent_id]
    index = CommentIndex(comments.values())
    match = index.match(current.body)
    return MatchedPair(
        batch=batch,
        domain=domain,
        root=current.parent_id is None,
        pair_id=stable_hash([batch, current.model_dump(), control.model_dump()]),
        post_id=post["id"],
        thread_context=context,
        generated=current.body,
        historical=control.body,
        generated_length=word_count(current.body),
        historical_length=word_count(control.body),
        whole_overlap=match.exact,
        eight_overlap=match.shared_eight_words,
        historical_eight_overlap=index.match(control.body).shared_eight_words,
    )


def matches(batch: str, domain: str, panel: Panel, replies: list[Reply]) -> list[MatchedPair]:
    active: dict[str, list[Reply]] = defaultdict(list)
    history: dict[str, list[Reply]] = defaultdict(list)
    for row in replies:
        active[row.post_id].append(row)
    for row in panel.controls(4):
        history[row.post_id].append(row)
    eligible = []
    for key in sorted(panel.posts):
        pair = _closest(active[key], history[key], f"{SEED}/ties/{key}")
        if pair:
            eligible.append(_pair(batch, domain, panel.posts[key], *pair))
    random.Random(f"{SEED}/{batch}").shuffle(eligible)
    return eligible


def choose(pools: dict[str, list[MatchedPair]]) -> list[MatchedPair]:
    """Take up to four pairs per batch, then fill the balance without replacement."""
    chosen = [p for k in sorted(pools) for p in pools[k][:4]]
    rest = [p for k in sorted(pools) for p in pools[k][4:]]
    rng = random.Random(SEED)
    rng.shuffle(rest)
    chosen = (chosen + rest)[:120]
    rng.shuffle(chosen)
    if not chosen or len({p.post_id for p in chosen}) != len(chosen):
        raise ValueError("Need one pair per distinct matched thread")
    return chosen


def _pin(path: Path, data: Row) -> None:
    if path.exists():
        if json.loads(path.read_bytes()) != data:
            raise ValueError(f"Existing review inputs differ at {path.name}")
        return
    write_json(path, data)


def prepare(root: Path, *, completed_only: bool = False) -> None:
    """Include every assigned batch, or every finished batch at a declared time cutoff."""
    pools = {}
    counts = {}
    for key, spec in assignments(root).items():
        if (
            completed_only
            and not (root / "replication" / key / "sample-0000/result.json").is_file()
        ):
            continue
        panel = panel_inputs(root, key, spec)
        replies = public_replies(root, key)
        pools[key] = matches(key, spec.domain, panel, replies)
        counts[key] = {
            "domain": spec.domain,
            "assigned": len(panel.posts),
            "emitting": len({r.post_id for r in replies}),
            "eligible": len(pools[key]),
            "feed_sha256": digest(root / "public" / f"{key}.json"),
        }
    slate = choose(pools)
    selected = Counter(pair.batch for pair in slate)
    for key in counts:
        counts[key]["selected"] = selected[key]
    _save_slate(root, counts, slate)


def _save_slate(root: Path, counts: Row, slate: list[MatchedPair]) -> None:
    out = root / "writing"
    out.mkdir(exist_ok=True)
    _pin(
        out / "slate.json",
        {
            "seed": SEED,
            "plan": digest(root / "panels/plan.json"),
            "batches": counts,
            "pairs": [p.model_dump() for p in slate],
        },
    )


def tasks(slate: Row, model: str) -> list[Row]:
    templates = {k: path.read_text(encoding="utf-8") for k, path in judge.TEMPLATES.items()}
    pairs = [MatchedPair.model_validate(p) for p in slate["pairs"]]
    result = [t for pair in pairs for t in judge.pair_tasks(pair, templates)]
    random.Random(f"review/{SEED}/{model}").shuffle(result)
    return result


def _review_code() -> dict[str, str]:
    return {
        Path(mod).name: digest(Path(mod))
        for mod in (
            __file__,
            judge.__file__,
            judge.pairwise.__file__,
            judge.pointwise.__file__,
            judge.ROOT / "src/services/evaluation_template.py",
            judge.ROOT / "src/workflows/adapters/llm.py",
            judge.ROOT / "scripts/run_transport_eval.py",
        )
    }


def _review_manifest(
    path: Path, model: str, slate: Path, workload: list[Row], workers: int
) -> None:
    templates = {key: digest(file) for key, file in judge.TEMPLATES.items()}
    _pin(
        path,
        {
            "model": model,
            "temperature": 0.0,
            "max_tokens": 192,
            "no_thinking": model == MODELS["qwen"],
            "slate_sha256": digest(slate),
            "templates": templates,
            "count": len(workload),
            "workers": workers,
            "task_hash": stable_hash(workload),
            "code": _review_code(),
        },
    )


def review_slice(out: Path, reviewer: str, until: datetime, workload: list[Row]) -> None:
    """Keep the adapter's process-wide prompt log and checkpoint private to this slice."""
    model = MODELS[reviewer]
    args = argparse.Namespace(model=model, run_dir=out, prompt_style="anchored", until=until)
    configure_local_eval(args)
    llm = LocalEvaluationLLM(
        out / "calls.jsonl", "judge", max_tokens=192, no_thinking=reviewer == "qwen"
    )
    journal = TrialJournal(args, out / "judgments.jsonl")
    for task in workload:
        if (out.parent / "STOP").is_file():
            raise SystemExit("Stopped before the next rating")
        judge.score_task(task, llm, model, journal)
    journal.check_complete()


def _slice_records(
    folder: Path, workload: list[Row], model: str
) -> list[tuple[Row, Row, Row | None]]:
    calls = read_json_lines(folder / "calls.jsonl")
    rows = read_json_lines(folder / "judgments.jsonl")
    turns = iter(read_json_lines(folder / "turns.jsonl"))
    joined = []
    for task, call, row in zip(workload, calls, rows, strict=True):
        if row["key"] != stable_hash([task, model, 192]) or call["model"] != model:
            raise ValueError("Wrong task or reviewer in a review slice")
        turn = next(turns, None) if call["success"] else None
        if call["success"] and (turn is None or turn["user_prompt"] != task["prompt"]):
            raise ValueError("Unmatched review prompt")
        if not call["success"] and row["value"] is not None:
            raise ValueError("Failed call with a nonmissing review")
        joined.append((row, call, turn))
    if next(turns, None) is not None:
        raise ValueError("Additional turns in a review slice")
    return joined


def _pin_lines(path: Path, rows: list[Row]) -> None:
    if path.exists():
        if read_json_lines(path) != rows:
            raise ValueError("Merged review changed")
        return
    temp = path.with_suffix(".partial")
    with temp.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    temp.replace(path)


def merge_slices(out: Path, workload: list[Row], model: str, workers: int) -> None:
    """Restore assignment order, preserving failed calls and their absent raw turns."""
    parts = [
        _slice_records(out / f"worker-{i}", workload[i::workers], model) for i in range(workers)
    ]
    ordered = [parts[j % workers][j // workers] for j in range(len(workload))]
    _pin_lines(out / "judgments.jsonl", [row for row, _, _ in ordered])
    _pin_lines(out / "calls.jsonl", [call for _, call, _ in ordered])
    _pin_lines(out / "turns.jsonl", [turn for _, _, turn in ordered if turn is not None])


def _parallel(out: Path, reviewer: str, until: datetime, workload: list[Row], workers: int) -> None:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [
            pool.submit(review_slice, out / f"worker-{i}", reviewer, until, workload[i::workers])
            for i in range(workers)
        ]
        for job in jobs:
            job.result()
    merge_slices(out, workload, MODELS[reviewer], workers)


def review(root: Path, reviewer: str, until: datetime, workers: int = 1) -> None:
    slate = root / "writing/slate.json"
    workload = tasks(json.loads(slate.read_bytes()), MODELS[reviewer])
    out = root / "writing" / reviewer
    out.mkdir(exist_ok=True, parents=True)
    if not 1 <= workers <= min(4, len(workload)):
        raise ValueError("Use one to four workers with at least one rating apiece")
    _review_manifest(out / "manifest.json", MODELS[reviewer], slate, workload, workers)
    if workers == 1:
        review_slice(out, reviewer, until, workload)
    else:
        _parallel(out, reviewer, until, workload, workers)
    rows = read_json_lines(out / "judgments.jsonl")
    write_json(
        out / "result.json",
        {
            "tasks": len(rows),
            "invalid": sum(row["value"] is None for row in rows),
            **{m: judge.paired_summary(rows, m) for m in judge.TEMPLATES},
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--phase", choices=("prepare", *MODELS), required=True)
    parser.add_argument(
        "--completed-only", action="store_true", help="At the deadline, use every finished batch"
    )
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args.root, completed_only=args.completed_only)
    elif args.completed_only:
        parser.error("--completed-only applies only to initial slate preparation")
    elif not args.until or args.until.tzinfo is None:
        parser.error("Provide an offset-aware end time for live review")
    else:
        review(args.root, args.phase, args.until, args.workers)


if __name__ == "__main__":
    main()
