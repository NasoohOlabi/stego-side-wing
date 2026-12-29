"""An interrupted model call must never silently become another draw."""

import argparse
import json
import sys
from pathlib import Path

import pytest

from workflows.utils.protocol_utils import stable_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import run_transport_eval as runner
from transport_call_checkpoint import PendingTurns


def _logs(*roles):
    calls, turns = [], []
    for i, role in enumerate(roles):
        text = f"answer-{i}"
        shared = {
            "prompt_hash": stable_hash(f"prompt-{i}"),
            "system_prompt_hash": stable_hash("system"),
            "model": "same",
        }
        calls.append({**shared, "role": role, "success": True, "reasoning_effort": "none"})
        turns.append(
            {
                **shared,
                "user_prompt": f"prompt-{i}",
                "system_message": "system",
                "assistant_response_raw": f" {text} ",
                "response": text,
                "thinking_chars": 0,
                "retry_count": 0,
                "provider": "lm_studio",
                "endpoint": "http://127.0.0.1:8081/v1/chat/completions",
                "temperature": 0.7 if role == "generate" else 0,
                "max_tokens": 520 if role == "generate" else 64,
            }
        )
    return calls, turns


def test_trial_recovery_reuses_only_actual_responses_without_network_or_double_logging(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("LM_STUDIO_URL", "http://127.0.0.1:8081")
    monkeypatch.setattr(runner.llm.LLMAdapter, "call_llm", lambda *a, **k: pytest.fail("live call"))
    calls, turns = _logs("generate", "validate")
    folder = tmp_path / "sample-0000"
    folder.mkdir()
    logs = {folder / "calls.jsonl": calls, tmp_path / "turns.jsonl": turns}
    for path, records in logs.items():
        path.write_text("".join(json.dumps(row) + "\n" for row in records))
    before = {p: p.read_bytes() for p in logs}
    settings = argparse.Namespace(no_thinking=True, structured_replies=True)
    trial = runner.EvaluationTrial(settings, folder, recover_pending=True)
    assert trial.pending
    assert trial.receiver.llm.pending is None
    for i, adapter in enumerate([trial.sender.llm, trial.sender.decode_pipeline.llm]):
        assert (
            adapter.call_llm(
                f"prompt-{i}",
                "system",
                model="same",
                provider="lm_studio",
                temperature=turns[i]["temperature"],
            )
            == f"answer-{i}"
        )
    assert not trial.pending
    assert {p: p.read_bytes() for p in logs} == before


@pytest.mark.parametrize(
    "change", [{"samples": 2}, {"placements": 2}, {"max_retries": 1}, {"no_thinking": False}]
)
def test_refuse_to_infer_boundaries_for_ambiguous_evaluations(change):
    defaults = {"samples": 1, "placements": 1, "max_retries": 0, "no_thinking": True}
    args = argparse.Namespace(**{**defaults, **change})
    with pytest.raises(ValueError, match="single-attempt"):
        runner.evaluate_sample(args, [], None, 0, recover_pending=True)


def test_only_the_receiver_can_replay_the_last_uncommitted_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("LM_STUDIO_URL", "http://127.0.0.1:8081")
    monkeypatch.setattr(runner.llm.LLMAdapter, "call_llm", lambda *a, **k: pytest.fail("live call"))
    calls, turns = _logs("generate", "validate", "receive")
    directory = tmp_path / "sample-0000"
    directory.mkdir()
    (directory / "generation.jsonl").write_text('{"key":"committed"}\n')
    (directory / "calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in calls))
    (tmp_path / "turns.jsonl").write_text("".join(json.dumps(r) + "\n" for r in turns))
    trial = runner.EvaluationTrial(
        argparse.Namespace(no_thinking=True), directory, recover_pending=True
    )
    assert trial.sender.llm.pending is None
    assert trial.sender.decode_pipeline.llm.pending is None
    assert (
        trial.receiver.llm.call_llm(
            "prompt-2",
            "system",
            model="same",
            provider="lm_studio",
        )
        == "answer-2"
    )
    assert not trial.pending


def test_recovery_keeps_only_the_last_uncommitted_turns():
    calls, turns = _logs("generate", "validate", "generate", "validate")
    queue = PendingTurns(calls, turns, sent=1, received=0)
    assert (
        queue.consume("generate", "prompt-2", "system", "same", "lm_studio", 0.7, 520) == "answer-2"
    )
    assert queue.consume("validate", "prompt-3", "system", "same", "lm_studio", 0, 64) == "answer-3"
    assert not queue
    assert not PendingTurns(calls, turns, sent=2, received=0)


def test_one_uncommitted_receiver_call_after_an_earlier_http_error():
    calls, turns = _logs("generate", "validate", "receive", "receive")
    calls[1]["success"] = False
    del turns[1]
    queue = PendingTurns(calls, turns, sent=1, received=1)
    assert queue.consume("receive", "prompt-3", "system", "same", "lm_studio", 0, 64) == "answer-3"
    assert not queue
    assert not PendingTurns(calls, turns, sent=1, received=2)


def test_incomplete_or_ambiguous_logs_stop_before_the_next_request():
    with pytest.raises(ValueError, match="preceding generator"):
        PendingTurns(*_logs("validate"), sent=0, received=0)
    calls, turns = _logs("generate", "generate")
    with pytest.raises(ValueError, match="Unreconciled"):
        PendingTurns(calls, turns, sent=0, received=0)
    with pytest.raises(ValueError, match="Incomplete"):
        PendingTurns(calls, turns[:1], sent=1, received=0)
    with pytest.raises(ValueError, match="do not match"):
        PendingTurns(calls, turns[::-1], sent=1, received=0)
    calls[1]["success"] = False
    with pytest.raises(ValueError, match="failed call"):
        PendingTurns(calls, turns[:1], sent=1, received=0)


@pytest.mark.parametrize(
    ("field", "other"),
    [
        ("system_message", "different"),
        ("model", "different"),
        ("temperature", 1.0),
        ("max_tokens", 128),
        ("provider", "remote"),
        ("role", "receive"),
        ("prompt", "different"),
    ],
)
def test_mismatched_prompts_do_not_consume_a_saved_answer(field, other):
    queue = PendingTurns(*_logs("generate"), sent=0, received=0)
    request = {
        "role": "generate",
        "model": "same",
        "prompt": "prompt-0",
        "system_message": "system",
        "provider": "lm_studio",
        "temperature": 0.7,
        "max_tokens": 520,
    }
    with pytest.raises(SystemExit, match="changed"):
        queue.consume(**{**request, field: other})
    assert queue.consume(**request) == "answer-0"
    assert not queue


@pytest.mark.parametrize("field", ["assistant_response_raw", "thinking_chars", "retry_count"])
def test_nonstandard_turns_are_not_automatically_reused(field):
    calls, turns = _logs("receive")
    turns[0][field] = "changed"
    queue = PendingTurns(calls, turns, sent=0, received=0)
    with pytest.raises(SystemExit):
        queue.consume("receive", "prompt-0", "system", "same", "lm_studio", 0, 64)
