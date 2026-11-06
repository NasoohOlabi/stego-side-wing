from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _load_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "analyze_publication_results.py"
    spec = importlib.util.spec_from_file_location("analyze_publication_results", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_report_keeps_failures_in_attempt_denominator() -> None:
    module = _load_module()
    rows = [
        {
            "post_id": "p1",
            "method": "our_method",
            "accepted": True,
            "decode_ok": True,
            "payload_bits_encoded": 64,
            "word_count": 32,
            "latency_ms": 10,
        },
        {
            "post_id": "p2",
            "method": "our_method",
            "accepted": False,
            "decode_ok": False,
            "reason": "generation",
            "latency_ms": 5,
        },
        {
            "post_id": "p1",
            "method": "official_zgls",
            "accepted": True,
            "decode_ok": True,
            "payload_bits_encoded": 64,
            "word_count": 16,
            "latency_ms": 20,
        },
        {
            "post_id": "p2",
            "method": "official_zgls",
            "accepted": True,
            "decode_ok": True,
            "payload_bits_encoded": 64,
            "word_count": 16,
            "latency_ms": 20,
        },
    ]

    report = module.build_report(rows, [])

    assert report["methods"]["our_method"]["attempt_success_rate"] == 0.5
    assert report["methods"]["official_zgls"]["attempt_success_rate"] == 1.0
    assert report["methods"]["our_method"]["failure_taxonomy"] == {"generation": 1}
    assert report["paired_comparisons"]["effective_recovered_bits_per_word"]["paired_posts"] == 1


def test_mixed_signatures_require_explicit_selection() -> None:
    module = _load_module()
    rows = [
        {"post_id": "p1", "method": "our_method", "run_signature": "first"},
        {"post_id": "p1", "method": "our_method", "run_signature": "second"},
    ]

    with pytest.raises(ValueError, match="multiple run signatures"):
        module.select_run_rows(rows)
    selected, signature = module.select_run_rows(rows, "first")

    assert signature == "first"
    assert len(selected) == 1

    with pytest.raises(ValueError, match="mixes signed and legacy"):
        module.select_run_rows([*rows[:1], {"post_id": "legacy", "method": "our_method"}])


def test_selected_signature_rejects_duplicate_attempts_and_bad_artifact_hash(
    tmp_path: Path,
) -> None:
    module = _load_module()
    artifact = tmp_path / "receiver.json"
    artifact.write_text("{}", encoding="utf-8")
    row = {
        "post_id": "p1",
        "method": "our_method",
        "run_signature": "one",
        "receiver_artifact": str(artifact),
        "receiver_artifact_sha256": "wrong",
    }

    with pytest.raises(ValueError, match="hash mismatch"):
        module.select_run_rows([row])
    with pytest.raises(ValueError, match="Duplicate attempt"):
        module.select_run_rows([{**row, "receiver_artifact_sha256": None}] * 2, allow_legacy_input=True)
