"""Offline independent-recovery pilot: strict receiver, no sender-private inputs."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "run_independent_recovery_pilot.py"
    spec = importlib.util.spec_from_file_location("run_independent_recovery_pilot", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_independent_recovery_pilot_recovers_clean_payloads_and_fails_closed(
    tmp_path: Path,
) -> None:
    module = _load_module()
    built = module.build_pilot()
    report = built["report"]

    assert report["clean_exact_recoveries"] == report["clean_cases"] == 3
    assert report["damaged_detected_failures"] == report["damaged_cases"] == 4
    assert report["silent_mismatches"] == 0
    assert report["nested_parent_frames_clean"] >= 1
    assert report["llm_classification_exercised"] is False
    assert report["semantic_retrieval_exercised"] is False
    assert report["step5"]["started"] is False
    assert report["cost_totals"]["generation_calls"] == 0
    assert report["cost_totals"]["tokens"] == 0

    payloads = [case["payload_bytes"] for case in report["cases"] if case["kind"] == "clean"]
    assert payloads == [1, 2, 4]
    assert all(case["frame_count"] > 1 for case in report["cases"] if case["kind"] == "clean")
    assert all(
        case["non_power_of_two_codebook"] for case in report["cases"] if case["kind"] == "clean"
    )
    assert all(
        case["non_power_of_two_comment_choices"]
        for case in report["cases"]
        if case["kind"] == "clean"
    )
    assert all(case["private_keys_in_receiver_input"] == [] for case in report["cases"])

    by_id = {case["case_id"]: case for case in report["cases"]}
    assert by_id["clean-hi"]["stages"]["codebook_reconstruction"] == "exact_agreement"
    assert by_id["clean-hi"]["stages"]["classification"]["abstained"] == 0
    assert by_id["clean-hi"]["stages"]["classification"]["wrong"] == 0
    assert (
        by_id["clean-hi"]["stages"]["frame_decoding"]["correct_parent_and_angle_bits"]
        == by_id["clean-hi"]["frame_count"]
    )
    assert by_id["damaged-text"]["stages"]["classification"]["abstained"] > 0
    assert by_id["damaged-codebook"]["stages"]["codebook_reconstruction"] == "mismatch"
    assert by_id["damaged-codebook"]["stages"]["retrieval"]["true_angle_in_shortlist"] == 0
    assert by_id["damaged-parent"]["stages"]["payload_recovery"] == "detected_failure"
    assert by_id["damaged-order"]["stages"]["payload_recovery"] == "detected_failure"

    module.write_pilot(tmp_path, built)
    assert (tmp_path / "manifest.json").exists()
    assert (tmp_path / "sender_private" / "clean-hi.json").exists()
    public = (tmp_path / "public" / "clean-hi.json").read_text(encoding="utf-8")
    assert "sender_audit" not in public
    assert "selected_angle_index" not in public
    assert "embedding_plan" not in public


def test_pilot_signature_is_stable() -> None:
    module = _load_module()
    first = module.build_pilot()["report"]["run_signature"]
    second = module.build_pilot()["report"]["run_signature"]
    assert first == second
    assert len(first) == 64
