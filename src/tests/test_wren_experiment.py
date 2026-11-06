"""WREN-1 measurement: content-addressed IDs, slate checks, empty-carrier stealth."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services.judge_slate_service import build_standout, build_standout_variant
from services.wren_experiment import (
    J1_CANDIDATE_COUNT,
    LEGACY_PROTOCOL_VERSION,
    WREN_PROTOCOL_VERSION,
    CarrierOutcome,
    JudgeBudget,
    WrenAttempt,
    WrenAttributionKeyError,
    WrenCandidate,
    WrenExperimentSpec,
    WrenImmutabilityError,
    WrenSlateError,
    WrenTaskIdentity,
    assert_attribution_keys_agree,
    attach_parent_to_every_candidate,
    classify_attempt,
    completed_task_ids,
    detection_report,
    historical_v1_task_id,
    identity_task_id,
    lock_experiment,
    pending_tasks,
    public_task,
    remaining_budget,
    sha256_text,
    slate_fingerprint,
    structured_candidates,
    validate_j1_slate,
    validate_paired_distractor_parity,
    wren_task_id,
    write_immutable,
)


def _identity(**overrides: object) -> WrenTaskIdentity:
    payload: dict[str, object] = {
        "protocol_version": WREN_PROTOCOL_VERSION,
        "metric": "standout",
        "pair_id": "p1",
        "method": "our_method",
        "rendered_prompt_sha256": "aa",
        "template_sha256": "bb",
        "schema_sha256": "cc",
        "judge_backend": "codex",
        "resolved_judge_model": "gpt-5.6-luna",
        "reasoning_effort": "high",
        "slate_seed": "standout:post:p1",
        "repeat_id": "r0",
        "slate_fingerprint": "ff",
    }
    payload.update(overrides)
    return WrenTaskIdentity.model_validate(payload)


def _candidates(insert: str, slot: int = 3) -> list[WrenCandidate]:
    texts = [f"human {i}" for i in range(1, J1_CANDIDATE_COUNT)]
    texts.insert(slot, insert)
    return [WrenCandidate(index=i, text=text) for i, text in enumerate(texts, 1)]


def test_v2_task_id_changes_with_candidate_slot_or_repeat() -> None:
    base = wren_task_id(_identity())
    assert base == wren_task_id(_identity())
    assert base != wren_task_id(_identity(rendered_prompt_sha256="changed-candidate"))
    assert base != wren_task_id(_identity(slate_fingerprint=slate_fingerprint(["moved"])))
    assert base != wren_task_id(_identity(repeat_id="r1"))


def test_legacy_v1_id_ignores_rendered_text_and_repeat() -> None:
    first = identity_task_id(_identity(protocol_version=LEGACY_PROTOCOL_VERSION, repeat_id="r0"))
    second = identity_task_id(
        _identity(
            protocol_version=LEGACY_PROTOCOL_VERSION,
            rendered_prompt_sha256="other",
            repeat_id="r1",
            slate_seed="other-seed",
        )
    )
    assert first == second
    assert first == historical_v1_task_id(
        "standout", "p1", "our_method", "bb", "cc", "codex", "gpt-5.6-luna", "high"
    )


def test_unchanged_task_resumes_as_completed() -> None:
    task_id = wren_task_id(_identity())
    tasks = [{"task_id": task_id, "pair_id": "p1"}]
    done = completed_task_ids([{"task_id": task_id, "error": None}])
    assert pending_tasks(tasks, done) == []
    assert pending_tasks(tasks, completed_task_ids([{"task_id": task_id, "error": "x"}])) == tasks


def test_empty_carriers_cannot_improve_stealth() -> None:
    attempts = [
        WrenAttempt(outcome=CarrierOutcome.SUCCESSFUL_CARRIER, detected=True),
        WrenAttempt(outcome=CarrierOutcome.SUCCESSFUL_CARRIER, detected=False),
        WrenAttempt(outcome=CarrierOutcome.EMPTY_OUTPUT, detected=False),
        WrenAttempt(outcome=CarrierOutcome.EMPTY_OUTPUT, detected=False),
        WrenAttempt(outcome=CarrierOutcome.GENERATION_FAILURE),
        WrenAttempt(outcome=CarrierOutcome.MALFORMED_OUTPUT),
    ]
    report = detection_report(attempts)
    assert report.reliability_n == 6
    assert report.j1_scored_n == 2
    assert report.detection_rate == 0.5
    assert report.empty_n == 2
    assert report.j1_undefined_n == 3
    assert report.malformed_emitted_n == 1


def test_classify_attempt_separates_failure_types() -> None:
    assert classify_attempt("", generation_error="timeout") == CarrierOutcome.GENERATION_FAILURE
    assert classify_attempt("  ") == CarrierOutcome.EMPTY_OUTPUT
    assert classify_attempt("text", malformed=True) == CarrierOutcome.MALFORMED_OUTPUT
    assert classify_attempt("text", receiver_ok=False) == CarrierOutcome.RECEIVER_FAILURE
    assert classify_attempt("text", judge_error="parse") == CarrierOutcome.JUDGE_FAILURE
    assert classify_attempt("text", receiver_ok=True) == CarrierOutcome.SUCCESSFUL_CARRIER


def test_j1_slate_requires_ten_unique_exact_insert() -> None:
    candidates = _candidates("carrier text", slot=2)
    validate_j1_slate(candidates, 3, "carrier text")
    with pytest.raises(WrenSlateError):
        validate_j1_slate(candidates, 3, "wrong")
    with pytest.raises(WrenSlateError):
        validate_j1_slate(candidates[:9], 3, "carrier text")
    dupes = _candidates("human 1", slot=0)
    with pytest.raises(WrenSlateError):
        validate_j1_slate(dupes, 1, "human 1")


def test_w5_variant_slates_are_independent() -> None:
    comments = [f"human comment {i:02d} here extra words" for i in range(12)]
    post = {"title": "t", "selftext": "b", "subreddit": "news"}
    pair = {
        "our_method": {"pair_id": "1", "post_id": "p", "stegotext": "ours unique carrier text"},
        "zlg": {"pair_id": "1", "post_id": "p", "stegotext": "zlg unique carrier text"},
    }
    first = [item.model_dump() for item in build_standout(pair, post, comments)]
    second = [item.model_dump() for item in build_standout_variant(pair, post, comments, "s1", slot_shift=1)]
    validate_paired_distractor_parity(first)
    validate_paired_distractor_parity(second)
    assert first[0]["slate_seed"] != second[0]["slate_seed"]
    assert first[0]["prompt_fields"]["numbered_comments"] != second[0]["prompt_fields"]["numbered_comments"]
    spaced = {
        "our_method": {"pair_id": "2", "post_id": "q", "stegotext": " ours unique carrier text "},
        "zlg": {"pair_id": "2", "post_id": "q", "stegotext": " zlg unique carrier text "},
    }
    trimmed = [item.model_dump() for item in build_standout(spaced, post, comments)]
    validate_paired_distractor_parity(trimmed)
    slot = trimmed[0]["answer"]["inserted_index"]
    assert trimmed[0]["carrier_text"] == trimmed[0]["candidates"][slot - 1]["text"]
    comments = [f"human comment {i:02d} here" for i in range(9)]
    post = {"title": "t", "selftext": "b", "subreddit": "news"}
    pair = {
        "our_method": {"pair_id": "1", "post_id": "p", "stegotext": "ours unique carrier"},
        "zlg": {"pair_id": "1", "post_id": "p", "stegotext": "zlg unique carrier"},
    }
    tasks = [item.model_dump() for item in build_standout(pair, post, comments)]
    validate_paired_distractor_parity(tasks)
    tasks[1]["answer"]["inserted_index"] = tasks[0]["answer"]["inserted_index"] % 10 + 1
    with pytest.raises(WrenSlateError):
        validate_paired_distractor_parity(tasks)


def test_structured_candidates_preserve_boundaries_with_embedded_numbers() -> None:
    numbered = "\n".join(
        [f"{i}. body {i}" for i in range(1, 10)] + ["10. Continue the discussion on Facebook by posting a comment\n2. widget"]
    )
    parsed = structured_candidates(numbered)
    assert len(parsed) == 10
    assert parsed[9].text.startswith("Continue the discussion")


def test_public_tasks_drop_private_answers() -> None:
    task = {
        "task_id": "t",
        "answer": {"inserted_index": 4},
        "carrier_text": "secret",
        "candidates": [{"index": 1, "text": "a"}],
    }
    public = public_task(task)
    assert "answer" not in public
    assert "carrier_text" not in public
    assert public["candidates"][0]["text"] == "a"


def test_immutable_experiment_dir_and_budget(tmp_path: Path) -> None:
    spec = WrenExperimentSpec(resolved_judge_model="gpt-5.6-luna")
    directory = lock_experiment(tmp_path / "exp", spec)
    lock_experiment(directory, spec)
    with pytest.raises(WrenImmutabilityError):
        write_immutable(directory / "manifest.json", json.dumps({"other": True}))
    assert remaining_budget(JudgeBudget(max_tasks=50, reserved_for_canary=2), 10) == 38


def test_stale_j4_standalone_key_is_refused() -> None:
    judgments = [{"task_id": "a", "answer": {"thread_index": 1}}]
    keys = [{"task_id": "a", "answer": {"thread_index": 2}}]
    with pytest.raises(WrenAttributionKeyError):
        assert_attribution_keys_agree(judgments, keys)
    assert_attribution_keys_agree(judgments, [{"task_id": "a", "answer": {"thread_index": 1}}])


def test_parent_aware_protocol_labels_every_candidate() -> None:
    candidates = _candidates("insert")
    parents = [f"parent {item.index}" for item in candidates]
    labeled = attach_parent_to_every_candidate(candidates, parents)
    assert all(row["parent"] for row in labeled)
    with pytest.raises(WrenSlateError):
        attach_parent_to_every_candidate(candidates, ["only-insert"] + [""] * 9)


def test_legacy_v1_hash_is_stable() -> None:
    assert historical_v1_task_id(
        "standout", "12", "zlg", "p", "s", "codex", "gpt-5.6-luna", "high"
    ) == sha256_text("standout:12:zlg:p:s:codex:gpt-5.6-luna:high")
