"""Isolated WREN experiment runner accounting."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _load():
    path = Path(__file__).resolve().parents[2] / "scripts" / "run_wren_experiment.py"
    spec = importlib.util.spec_from_file_location("run_wren_experiment", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_init_and_account_exclude_empty_from_stealth(tmp_path: Path) -> None:
    module = _load()
    init_args = module.argparse.Namespace(
        run_dir=str(tmp_path),
        protocol_version=module.WREN_PROTOCOL_VERSION,
        metric="standout",
        repeat_id="r0",
        resolved_judge_model="gpt-5.6-luna",
        backend="codex",
        reasoning_effort="high",
        max_tasks=20,
        canary=2,
    )
    assert module._init(init_args) == 0
    experiment = next(tmp_path.iterdir())
    rows = [
        {"outcome": "successful_carrier", "detected": True, "arm": "our_method"},
        {"outcome": "successful_carrier", "detected": False, "arm": "our_method"},
        {"outcome": "empty_output", "detected": False, "arm": "our_method"},
        {"outcome": "empty_output", "detected": False, "arm": "our_method"},
    ]
    (experiment / "attempts.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    assert module._account(module.argparse.Namespace(run_dir=str(experiment))) == 0
    report = json.loads((experiment / "accounting.json").read_text(encoding="utf-8"))
    assert report["detection_rate"] == 0.5
    assert report["j1_scored_n"] == 2
    assert report["empty_n"] == 2
    assert report["empty_carriers_excluded_from_stealth"] is True
    naive = sum(row["detected"] for row in rows) / len(rows)
    assert naive < report["detection_rate"]
