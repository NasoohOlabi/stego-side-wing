from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_module():
    path = (
        Path(__file__).resolve().parents[2] / "scripts" / "build_zlg_method_comparison_dataset.py"
    )
    spec = importlib.util.spec_from_file_location("build_zlg_dataset", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(pair_id: int, post_id: str, method: str, value: float) -> dict:
    return {
        "pair_id": pair_id,
        "post_id": post_id,
        "sample_index": 0,
        "method": method,
        "jsd_matched_post": value,
    }


def test_clustered_statistics_do_not_treat_repeated_rows_as_independent() -> None:
    module = _load_module()
    rows = [
        _row(0, "p1", "our_method", 0.4),
        _row(0, "p1", "zlg", 0.2),
        _row(1, "p1", "our_method", 0.4),
        _row(1, "p1", "zlg", 0.3),
        _row(2, "p2", "our_method", 0.5),
        _row(2, "p2", "zlg", 0.4),
    ]

    clustered = module._clustered_paired_stats(rows)
    row_level = module._row_level_paired_stats(rows)

    assert clustered["paired_n"] == 2
    assert row_level["paired_n"] == 3
    assert clustered["inference_unit"] == "unique_post_id_and_sample_index"


def test_zlg_capacity_fields_recover_useful_bits_from_verified_bytes() -> None:
    module = _load_module()

    fields = module._zlg_capacity_fields(
        {"payload_bytes_actual": 8, "encoded_bits": 80, "decode_ok": True}
    )

    assert fields == {
        "payload_bits_encoded": 64,
        "protocol_overhead_bits": 16,
        "total_embedded_bits": 80,
    }


def test_zlg_capacity_fields_preserve_explicit_accounting() -> None:
    module = _load_module()

    fields = module._zlg_capacity_fields(
        {
            "payload_bits_encoded": 64,
            "protocol_overhead_bits": 7,
            "total_embedded_bits": 71,
        }
    )

    assert fields["payload_bits_encoded"] == 64
    assert fields["protocol_overhead_bits"] == 7
    assert fields["total_embedded_bits"] == 71
