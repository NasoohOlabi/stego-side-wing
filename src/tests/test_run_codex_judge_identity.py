"""Judge runner identities include rendered content, slate seed, and repeat ID."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from services.codex_judge_client import CodexJudgeConfig
from services.wren_experiment import LEGACY_PROTOCOL_VERSION, WREN_PROTOCOL_VERSION


def _load():
    path = Path(__file__).resolve().parents[2] / "scripts" / "run_codex_judge.py"
    spec = importlib.util.spec_from_file_location("run_codex_judge", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _task(carrier: str, slot: int = 2) -> dict:
    humans = [f"human comment number {i:02d}" for i in range(9)]
    slate = humans.copy()
    slate.insert(slot, carrier)
    numbered = "\n".join(f"{i}. {text}" for i, text in enumerate(slate, 1))
    return {
        "metric": "standout",
        "pair_id": "pair-1",
        "post_id": "post-1",
        "method": "our_method",
        "prompt_fields": {"numbered_comments": numbered, "post_title": "t", "post_body": "b"},
        "answer": {"inserted_index": slot + 1},
        "carrier_text": carrier,
        "slate_seed": "standout:post-1:pair-1",
    }


def test_runner_new_id_when_candidate_slot_or_repeat_changes() -> None:
    module = _load()
    config = CodexJudgeConfig(backend="codex", model="gpt-5.6-luna")
    first = _task("carrier one")
    second = _task("carrier two")
    moved = _task("carrier one", slot=5)
    module._prepare_tasks([first], "Comments:\n{numbered_comments}", "t", "s", config, WREN_PROTOCOL_VERSION, "r0")
    module._prepare_tasks([second], "Comments:\n{numbered_comments}", "t", "s", config, WREN_PROTOCOL_VERSION, "r0")
    module._prepare_tasks([moved], "Comments:\n{numbered_comments}", "t", "s", config, WREN_PROTOCOL_VERSION, "r0")
    repeat = _task("carrier one")
    module._prepare_tasks([repeat], "Comments:\n{numbered_comments}", "t", "s", config, WREN_PROTOCOL_VERSION, "r1")
    assert first["task_id"] != second["task_id"]
    assert first["task_id"] != moved["task_id"]
    assert first["task_id"] != repeat["task_id"]
    assert first["resolved_judge_model"] == "gpt-5.6-luna"
    unchanged = _task("carrier one")
    module._prepare_tasks(
        [unchanged], "Comments:\n{numbered_comments}", "t", "s", config, WREN_PROTOCOL_VERSION, "r0"
    )
    assert unchanged["task_id"] == first["task_id"]


def test_legacy_protocol_keeps_historical_identity_shape() -> None:
    module = _load()
    config = CodexJudgeConfig(backend="codex", model="gpt-5.6-luna")
    first = _task("carrier one")
    second = _task("carrier two")
    module._prepare_tasks([first], "x {numbered_comments}", "t", "s", config, LEGACY_PROTOCOL_VERSION, "r0")
    module._prepare_tasks([second], "x {numbered_comments}", "t", "s", config, LEGACY_PROTOCOL_VERSION, "r1")
    assert first["task_id"] == second["task_id"]
