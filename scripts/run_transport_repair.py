"""Replay the frozen first pass and measure bounded extra placements on deficient codewords."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import analyze_transport_validity as analysis
import run_transport_eval as live
from analyze_transport_eval import read_json_lines
from run_transport_replications import SENDER_MODEL, Assignment, assignments, digest, settings
from summarize_transport_validity import verify_calls
from transport_validity_inputs import PROFILE, Panel, Reply, make_feed, panel_inputs, public_replies

from workflows.pipelines.transport import (
    SendOptions,
    assemble_messages,
    observe_messages,
    send_messages,
)
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.text_utils import flatten_comments

Row = dict[str, Any]
OPTIONS = SendOptions(max_frames_per_post=2, ranked_validation=True, repair_attempts_per_byte=2)


def _pin(path: Path, data: Row) -> None:
    if path.exists():
        if json.loads(path.read_bytes()) != data:
            raise ValueError(f"Trial identity changed at {path.name}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    live.write_json(path, data)


class FirstPass:
    """Consume the exact archived prefix before allowing any new model request."""

    def __init__(self, past: list[Row], extra: Callable[..., Row]):
        if len(past) != 112:
            raise ValueError("Incomplete original pass")
        self.past = deque(past)
        self.extra = extra
        self.attempts = 0

    def __call__(self, **kwargs: Any) -> Row:
        if self.past:
            row = self.past.popleft()
            if row["key"] != live.generation_key(**kwargs):
                raise ValueError("Original placement changed")
            return row
        self.attempts += 1
        return self.extra(**kwargs)


def _visible(sent: Row) -> list[Reply]:
    return [
        Reply.from_row(post["id"], item)
        for post in sent["posts"]
        for item in flatten_comments(post["comments"])
        if item.get("author") == "sender"
    ]


def _send(
    root: Path, key: str, panel: Panel, expected: dict[int, str], extra: Callable[..., Row]
) -> tuple[list[Reply], Row]:
    folder = root / "replication" / key / "sample-0000"
    prefix = FirstPass(read_json_lines(folder / "generation.jsonl"), extra)
    sent = send_messages(prefix, expected, list(panel.posts.values()), "sender", PROFILE, OPTIONS)
    report = sent["repair"]
    if prefix.past or report["attempts"] != prefix.attempts:
        raise ValueError("Unexpected number of original or supplemental attempts")
    visible = _visible(sent)
    original = public_replies(root, key)
    if Counter(original) - Counter(visible) or len(visible) != len(original) + report["accepted"]:
        raise ValueError("Public replies changed outside the added placements")
    for frame in sent["frames"]:
        attempts = frame["attempts"]
        if len(attempts) > 1:
            if len(attempts) != 2 or not attempts[0]["error"]:
                raise ValueError("Repeated a successful slot or tried it twice")
            for field in ("post_id", "parent_id", "capacity"):
                if attempts[0][field] != attempts[1][field]:
                    raise ValueError("Changed the routing of an original slot")
    return visible, {**report, "after": sent["erasure_budget"]}


def receive_with_prior(
    panel: Panel, replies: list[Reply], old: list[Row], classify: Callable[..., int | None]
) -> tuple[Row, int]:
    reference = analysis.StrictReplay(analysis.decision_map(old))
    fresh = 0

    def reader(*, stego_text: str, angles: list[Row], strict_mode: bool) -> int | None:
        nonlocal fresh
        key = stable_hash([stego_text, angles, strict_mode])
        if key in reference.votes:
            return reference(stego_text=stego_text, angles=angles, strict_mode=strict_mode)
        fresh += 1
        return classify(stego_text=stego_text, angles=angles, strict_mode=strict_mode)

    feed = make_feed(panel, replies)
    observed = observe_messages(reader, feed, "sender", PROFILE, post_roster=sorted(panel.posts))
    if len(observed) != len(replies) or Counter(r["key"] for r in old) - reference.seen:
        raise ValueError("Incomplete feed or unmatched original inputs")
    return assemble_messages(observed, PROFILE, "plain"), fresh


def deficit(report: Row) -> int:
    return sum(max(0, -m) for s in report["streams"] for m in s["block_margins"])


def assigned_files(root: Path, key: str) -> dict[int, str]:
    return {i: (root / "panels" / key / f"input-{i}.txt").read_bytes().decode() for i in (0, 1)}


def prepared(root: Path, key: str, spec: Assignment) -> Row:
    """Reject every supplemental attempt offline to check the original transfer unchanged."""
    panel = panel_inputs(root, key, spec)
    expected = assigned_files(root, key)
    sample = root / "replication" / key / "sample-0000"
    original = json.loads((sample.parent / "manifest.json").read_bytes())
    if (
        original["settings"] != {**settings(), "seed": spec.seed}
        or original["payload_file_sha256"] != list(spec.payloads)
        or original["prompt_file_sha256"] != digest(live.ROOT / "config/workflow_llm_prompts.json")
        or original["profile"] != PROFILE.model_dump()
    ):
        raise ValueError("Original model, sampling, prompts, files or profile changed")
    past = read_json_lines(sample / "reception.jsonl")
    replies, audit = _send(root, key, panel, expected, lambda **_: {"succeeded": False})
    votes = analysis.decision_map(past)
    live_result = analysis.replay(panel, make_feed(panel, replies), votes, match=past)
    if live_result != json.loads((sample / "result.json").read_bytes())["receiver"]:
        raise ValueError("Unchanged conditions did not reproduce the original reception")
    if audit["accepted"] or audit["before"] != audit["after"]:
        raise ValueError("Unexpected change in the offline check")
    gaps = deficit(audit["before"])
    if audit["attempts"] > OPTIONS.repair_attempts_per_byte * gaps:
        raise ValueError("Excess repair attempts")
    return {
        "domain": spec.domain,
        "shortfall": gaps,
        "max_attempts": OPTIONS.repair_attempts_per_byte * gaps,
        "before": analysis.summarize(live_result, expected),
        "inputs": {
            name: digest(sample / name)
            for name in ("generation.jsonl", "reception.jsonl", "result.json")
        },
        "public": digest(root / "public" / f"{key}.json"),
    }


def plan(root: Path) -> Row:
    return {
        "study": digest(root / "panels/plan.json"),
        "options": OPTIONS.model_dump(),
        "model": SENDER_MODEL,
        "batches": {key: prepared(root, key, spec) for key, spec in assignments(root).items()},
    }


def _proof(root: Path, key: str, directory: Path) -> Row:
    return {
        "batch": key,
        "plan": digest(root / "repair/plan.json"),
        "original": digest(root / "replication" / key / "manifest.json"),
        "prompts": digest(live.ROOT / "config/workflow_llm_prompts.json"),
        "code": live.evaluation_code_hashes(),
        "runner": digest(Path(__file__)),
        "model": SENDER_MODEL,
        "profile": PROFILE.model_dump(),
        "directory": directory.name,
    }


def _outcome(audit: Row, result: Row, expected: dict[int, str], fresh: int) -> Row:
    return {
        "attempts": audit["attempts"],
        "accepted": audit["accepted"],
        "fresh": fresh,
        "shortfall": deficit(audit["after"]),
        "after": analysis.summarize(result, expected),
    }


def run_batch(root: Path, key: str, spec: Assignment, item: Row, until: datetime) -> None:
    if not item["shortfall"]:
        return
    folder = root / "repair" / key
    path = folder / "result.json"
    if prepared(root, key, spec) != item:
        raise ValueError("The original transfer changed")
    _pin(folder / "manifest.json", _proof(root, key, folder))
    if path.is_file():
        return
    args = argparse.Namespace(
        run_dir=folder,
        model=SENDER_MODEL,
        prompt_style="anchored",
        structured_replies=True,
        no_thinking=True,
        until=until,
    )
    live.configure_local_eval(args)
    sample = folder / "sample-0000"
    sample.mkdir(exist_ok=True)
    trial = live.EvaluationTrial(args, sample, recover_pending=True)
    panel = panel_inputs(root, key, spec)
    target = assigned_files(root, key)
    replies, audit = _send(root, key, panel, target, trial.encode)
    trial.sender_log.check_complete()
    past = read_json_lines(root / "replication" / key / "sample-0000/reception.jsonl")
    recovered, fresh = receive_with_prior(panel, replies, past, trial.decode)
    trial.receiver_log.check_complete()
    if trial.pending:
        raise ValueError("Unconsumed response in the checkpoint")
    for message in recovered["messages"]:
        if message["succeeded"]:
            (sample / f"recovered-{message['stream_id']}.txt").write_bytes(
                message["payload"].encode()
            )
    live.write_json(path, _outcome(audit, recovered, target, fresh))


def replay_placements(
    root: Path, key: str, panel: Panel, target: dict[int, str]
) -> tuple[list[Reply], Row]:
    """Reconstruct the public supplemental feed, with no live model or receiver access."""
    generated = deque(read_json_lines(root / "repair" / key / "sample-0000/generation.jsonl"))

    def lookup(**kwargs: Any) -> Row:
        if not generated:
            raise ValueError("Missing extra generation")
        record = generated.popleft()
        if record["key"] != live.generation_key(**kwargs):
            raise ValueError("Changed repair generation")
        return record

    replies, audit = _send(root, key, panel, target, lookup)
    if generated:
        raise ValueError("Unmatched extra generation")
    return replies, audit


def verified(root: Path, key: str, spec: Assignment, item: Row) -> Row:
    folder = root / "repair" / key
    if json.loads((folder / "manifest.json").read_bytes()) != _proof(root, key, folder):
        raise ValueError("Changed repair settings, code or source manifest")
    sample = folder / "sample-0000"
    calls = verify_calls(folder, sample)
    recorded = read_json_lines(sample / "reception.jsonl")
    panel = panel_inputs(root, key, spec)
    target = assigned_files(root, key)
    replies, audit = replay_placements(root, key, panel, target)
    if calls["roles"].get("generate", 0) != audit["attempts"] or calls["roles"].get(
        "receive", 0
    ) != len(recorded):
        raise ValueError("Live cost does not match the journals")
    old = read_json_lines(root / "replication" / key / "sample-0000/reception.jsonl")
    reader = analysis.StrictReplay(analysis.decision_map(recorded))
    result, fresh = receive_with_prior(panel, replies, old, reader)
    if reader.seen != Counter(r["key"] for r in recorded):
        raise ValueError("Unmatched extra requests")
    actual = _outcome(audit, result, target, fresh)
    if (
        actual != json.loads((folder / "result.json").read_bytes())
        or actual["attempts"] > item["max_attempts"]
    ):
        raise ValueError("Regenerated outcome disagrees with the live trial or budget")
    files = {f.name: f.read_bytes() for f in sample.glob("recovered-*.txt")}
    if files != {
        f"recovered-{m['stream_id']}.txt": m["payload"].encode()
        for m in result["messages"]
        if m["succeeded"]
    }:
        raise ValueError("Inconsistent released files")
    return {**actual, "calls": calls}


def summarize(root: Path, schedule: Row) -> Row:
    if plan(root) != schedule:
        raise ValueError("The frozen comparison changed")
    outcomes = {}
    pending = []
    for key, spec in assignments(root).items():
        item = schedule["batches"][key]
        if not item["shortfall"]:
            result = {
                "attempts": 0,
                "accepted": 0,
                "fresh": 0,
                "shortfall": 0,
                "after": item["before"],
            }
        elif (root / "repair" / key / "result.json").exists():
            result = verified(root, key, spec, item)
        else:
            pending.append(key)
            continue
        outcomes[key] = {
            "before": item["before"],
            "original_shortfall": item["shortfall"],
            **result,
        }
    return {"batches": outcomes, "pending": pending}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--phase", required=True, choices=("prepare", "run", "summarize"))
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.add_argument("--batches", nargs="+", type=int)
    args = parser.parse_args()
    os.environ.update(WORKFLOW_CONTEXT_SAMPLER="post_level_v1", WORKFLOW_PAYLOAD_TRANSFORM="plain")
    folder = args.root / "repair"
    path = folder / "plan.json"
    if args.phase == "prepare":
        _pin(path, plan(args.root))
        return
    schedule = json.loads(path.read_bytes())
    if args.phase == "summarize":
        live.write_json(folder / "analysis.json", summarize(args.root, schedule))
        return
    if not args.until or args.until.tzinfo is None:
        parser.error("Supply an offset-aware stop time for live requests")
    specs = assignments(args.root)
    keys = [f"batch-{n:02d}" for n in args.batches] if args.batches else list(specs)
    if len(keys) != len(set(keys)) or not set(keys) <= specs.keys():
        parser.error("Expected unique assigned panels")
    if (
        schedule["options"] != OPTIONS.model_dump()
        or schedule["model"] != SENDER_MODEL
        or schedule["study"] != digest(args.root / "panels/plan.json")
    ):
        raise ValueError("Changed repair options, model or underlying plan")
    for key in keys:
        if datetime.now(UTC) >= args.until or (folder / "STOP").exists():
            break
        run_batch(args.root, key, specs[key], schedule["batches"][key], args.until)


if __name__ == "__main__":
    main()
