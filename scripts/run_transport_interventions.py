"""Classify real withheld comments and paired reply edits on localhost, with checkpoints."""

from __future__ import annotations

import argparse
import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import run_transport_eval as live
from loguru import logger
from pydantic import BaseModel
from run_transport_replications import SENDER_MODEL, assignments, digest
from transport_validity_inputs import (
    PROFILE,
    Panel,
    Reply,
    export_replies,
    make_feed,
    panel_inputs,
    public_replies,
    shortened,
)

from workflows.errors import DecodeUnexpectedError
from workflows.pipelines.transport import assemble_messages, observe_messages
from workflows.utils.protocol_utils import stable_hash
from workflows.utils.stego_codec import flatten_nested_angles

Row = dict[str, Any]


class EditCase(BaseModel):
    """One arm of a paired classification, joined only after both turns."""

    pair: int
    arm: Literal["original", "short"]
    post_id: str
    text: str


def edit_cases(panel: Panel, replies: list[Reply]) -> list[EditCase]:
    selected = set(panel.order()[:7])
    cases = []
    for i, reply in enumerate(replies):
        if reply.post_id not in selected or len(reply.body.split()) < 4:
            continue
        cases.append(EditCase(pair=i, arm="original", post_id=reply.post_id, text=reply.body))
        cases.append(
            EditCase(pair=i, arm="short", post_id=reply.post_id, text=shortened(reply.body))
        )
    random.Random(f"edits/{panel.seed}").shuffle(cases)
    return cases


def _edits(panel: Panel, trial: live.EvaluationTrial, replies: list[Reply]) -> Row:
    pairs: list[Row] = []
    for case in edit_cases(panel, replies):
        topics = flatten_nested_angles(panel.posts[case.post_id])
        try:
            index = trial.decode(stego_text=case.text, angles=topics, strict_mode=True)
            error = False
        except DecodeUnexpectedError:
            index, error = None, True
        pairs.append(
            {
                "pair": case.pair,
                "arm": case.arm,
                "index": index,
                "decoder_error": error,
                "key": stable_hash([case.text, topics, True]),
            }
        )
    return {"pairs": pairs}


def _ordinary(panel: Panel, trial: live.EvaluationTrial) -> Row:
    feed = make_feed(panel, panel.controls(4))
    items = observe_messages(trial.decode, feed, "sender", PROFILE, post_roster=sorted(panel.posts))
    if len(items) != 4 * len(panel.posts):
        raise ValueError("Did not classify every ordinary comment")
    return {
        "receiver": assemble_messages(items, PROFILE, "plain"),
        "observations": [item.model_dump() for item in items],
    }


def _manifest(root: Path, phase: str, key: str, directory: Path) -> None:
    code = live.evaluation_code_hashes()
    folder = Path(__file__).parent
    for name in (
        "run_transport_interventions",
        "run_transport_replications",
        "transport_validity_inputs",
        "redeliver_transport",
        "analyze_transport_eval",
    ):
        code[f"scripts/{name}.py"] = digest(folder / f"{name}.py")
    meta = {
        "model": SENDER_MODEL,
        "profile": PROFILE.model_dump(),
        "no_thinking": True,
        "plan": digest(root / "panels/plan.json"),
        "batch": key,
        "phase": phase,
        "public_feed": digest(root / "public" / f"{key}.json") if phase == "edits" else None,
        "code": code,
        "prompts": digest(live.ROOT / "config/workflow_llm_prompts.json"),
    }
    path = directory / "manifest.json"
    if path.exists() and json.loads(path.read_bytes()) != meta:
        raise ValueError("Changed inputs or code in an existing classifier checkpoint")
    live.write_json(path, meta)


def classify(root: Path, key: str, phase: str, panel: Panel, until: datetime) -> None:
    if phase not in {"ordinary", "edits"}:
        raise ValueError("Unknown intervention")
    out = root / phase / key
    args = argparse.Namespace(
        run_dir=out, model=SENDER_MODEL, no_thinking=True, prompt_style="anchored", until=until
    )
    live.configure_local_eval(args)
    _manifest(root, phase, key, out)
    if (out / "result.json").exists():
        return
    live.check_trial_stop(args)
    trial = live.EvaluationTrial(args, out)
    result = (
        _ordinary(panel, trial)
        if phase == "ordinary"
        else _edits(panel, trial, public_replies(root, key))
    )
    trial.receiver_log.check_complete()
    live.write_json(out / "result.json", result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--batches", nargs="+", type=int)
    parser.add_argument("--phase", choices=("export", "ordinary", "edits"), required=True)
    parser.add_argument("--until", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    specs = assignments(args.root)
    keys = [f"batch-{i:02d}" for i in args.batches] if args.batches else list(specs)
    if not set(keys) <= specs.keys() or len(set(keys)) != len(keys) or args.until.tzinfo is None:
        parser.error("Use unique assigned batches and an offset-aware stop time")
    log = logger.bind(component="Interventions", trace_id=uuid4().hex)
    for key in keys:
        if datetime.now(UTC) >= args.until or (args.root / "STOP").exists():
            break
        log.info("intervention_start", batch=key, phase=args.phase)
        panel = panel_inputs(args.root, key, specs[key])
        if args.phase == "export":
            export_replies(args.root, key, specs[key])
        else:
            classify(args.root, key, args.phase, panel, args.until)


if __name__ == "__main__":
    main()
