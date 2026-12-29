from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "run_publication_benchmark.py"
    spec = importlib.util.spec_from_file_location("run_publication_benchmark", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(method: str, post_id: str, *, accepted: bool = True) -> dict:
    return {
        "post_id": post_id,
        "method": method,
        "accepted": accepted,
        "decode_ok": accepted,
        "payload_bits_encoded": 64 if accepted else 0,
        "transformed_payload_bits": 64,
        "protocol_overhead_bits": 4,
        "total_embedded_bits": 68 if accepted else 4,
    }


def test_payload_is_deterministic_and_exactly_64_bits() -> None:
    module = _load_module()

    payload = module._payload("post-1", 123)

    assert payload == module._payload("post-1", 123)
    assert len(payload.encode("utf-8")) * 8 == 64


def test_pilot_gate_requires_complete_paired_attempts() -> None:
    module = _load_module()
    rows = [
        _row(method, f"p{index}")
        for index in range(25)
        for method in module.METHODS
    ]

    passing = module._summary(rows, 25)
    incomplete = module._summary(rows[:-1], 25)

    assert passing["expansion_gate_passed"] is True
    assert incomplete["expansion_gate_passed"] is False


def test_pilot_gate_counts_generation_failures() -> None:
    module = _load_module()
    rows = [
        _row(method, f"p{index}", accepted=index >= 6)
        for index in range(25)
        for method in module.METHODS
    ]

    summary = module._summary(rows, 25)

    assert summary["methods"]["our_method"]["generation_success_rate"] == 0.76
    assert summary["expansion_gate_passed"] is False
