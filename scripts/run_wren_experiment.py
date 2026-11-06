"""Initialize, lock, and account WREN experiment directories without mixing J1 with empty carriers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_experiment import (  # noqa: E402
    WREN_PROTOCOL_VERSION,
    CarrierOutcome,
    DetectionReport,
    JudgeBudget,
    WrenAttempt,
    WrenExperimentSpec,
    detection_report,
    experiment_id_for,
    load_jsonl,
    lock_experiment,
    remaining_budget,
)


def _spec(args: argparse.Namespace) -> WrenExperimentSpec:
    return WrenExperimentSpec(
        protocol_version=args.protocol_version,
        metric=args.metric,
        repeat_id=args.repeat_id,
        resolved_judge_model=args.resolved_judge_model,
        judge_backend=args.backend,
        reasoning_effort=args.reasoning_effort,
    )


def _init(args: argparse.Namespace) -> int:
    spec = _spec(args)
    directory = Path(args.run_dir)
    if directory.name != experiment_id_for(spec):
        directory = directory / experiment_id_for(spec)
    lock_experiment(directory, spec)
    budget = JudgeBudget(max_tasks=args.max_tasks, reserved_for_canary=args.canary)
    (directory / "budget.json").write_text(budget.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"experiment_dir": str(directory), "experiment_id": experiment_id_for(spec)}))
    return 0


def _attempt(row: dict[str, Any]) -> WrenAttempt:
    outcome = CarrierOutcome(str(row.get("outcome") or CarrierOutcome.SUCCESSFUL_CARRIER))
    detected = row.get("detected")
    return WrenAttempt(
        outcome=outcome,
        detected=None if detected is None else bool(detected),
        arm=str(row.get("arm") or row.get("method") or ""),
    )


def _account(args: argparse.Namespace) -> int:
    directory = Path(args.run_dir)
    attempts_path = directory / "attempts.jsonl"
    attempts = [_attempt(row) for row in load_jsonl(attempts_path)]
    report = detection_report(attempts)
    budget_path = directory / "budget.json"
    leftover = None
    if budget_path.exists():
        budget = JudgeBudget.model_validate_json(budget_path.read_text(encoding="utf-8"))
        leftover = remaining_budget(budget, report.reliability_n)
    payload = _account_payload(report, leftover)
    (directory / "accounting.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload))
    return 0


def _account_payload(report: DetectionReport, leftover: int | None) -> dict[str, Any]:
    return {
        **report.model_dump(),
        "remaining_budget": leftover,
        "j1_undefined_for_no_carrier": True,
        "empty_carriers_excluded_from_stealth": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Create an immutable WREN experiment directory")
    init.add_argument("--run-dir", required=True)
    init.add_argument("--protocol-version", default=WREN_PROTOCOL_VERSION)
    init.add_argument("--metric", default="standout")
    init.add_argument("--repeat-id", default="r0")
    init.add_argument("--resolved-judge-model", default="gpt-5.6-luna")
    init.add_argument("--backend", default="codex")
    init.add_argument("--reasoning-effort", default="high")
    init.add_argument("--max-tasks", type=int, default=96)
    init.add_argument("--canary", type=int, default=0)
    init.set_defaults(func=_init)
    account = sub.add_parser("account", help="Score attempts without crediting empty inserts")
    account.add_argument("--run-dir", required=True)
    account.set_defaults(func=_account)
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
