"""G0-G3 generation canary/pilot against frozen parents. Calls LM Studio when asked."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from services.wren_experiment import dump_jsonl  # noqa: E402
from services.wren_parent_fit import selected_parent_from_chain  # noqa: E402
from services.wren_pilot import (  # noqa: E402
    WrenArmId,
    all_arm_specs,
    arm_spec,
    chain_section_from_parent,
    render_arm_prompts,
)

J1 = ROOT / (
    "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge"
    "/comparison_dataset"
)
SPLIT = ROOT / "docs/reports/project-wren/wren_split.json"


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _source(row: dict[str, Any]) -> dict[str, Any]:
    raw = json.loads(Path(str(row["source_output_file"])).read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else [raw]
    return next(item for item in items if item.get("stegoText") == row["stegotext"])


def _frozen_from_row(row: dict[str, Any]) -> dict[str, Any]:
    source = _source(row)
    embedding = source.get("embedding") or {}
    chain = (embedding.get("commentEmbedding") or {}).get("pickedCommentChain") or []
    parent_id, parent_body = selected_parent_from_chain(chain)
    angle = (embedding.get("angleEmbedding") or {}).get("selectedAngle") or {}
    context = (embedding.get("commentEmbedding") or {}).get("context") or {}
    return {
        "post_id": row["post_id"],
        "pair_id": row["pair_id"],
        "parent_id": parent_id,
        "parent_body": parent_body,
        "post_title": context.get("title") or "",
        "post_body": context.get("selftext") or "",
        "author": context.get("author") or "",
        "selected_angle": angle,
        "stegotext": row["stegotext"],
        "source_output_file": row["source_output_file"],
    }


def _screen_rows(limit: int) -> list[dict[str, Any]]:
    split = json.loads(SPLIT.read_text(encoding="utf-8"))
    wanted = set(split["screen_48"][:limit])
    rows = [
        row
        for row in _load(J1 / "paired_rows.jsonl")
        if row.get("method") == "our_method" and row.get("post_id") in wanted
    ]
    return sorted(rows, key=lambda row: str(row["post_id"]))[:limit]


def _record(arm: WrenArmId, frozen: dict[str, Any], generated: list[str], error: str | None) -> dict[str, Any]:
    spec = arm_spec(arm)
    return {
        "arm": arm,
        "prompt_style": spec.prompt_style,
        "payload_bearing": spec.payload_bearing,
        "verify_receiver": spec.verify_receiver,
        "post_id": frozen["post_id"],
        "parent_id": frozen["parent_id"],
        "generated": generated,
        "error": error,
        "historical_stegotext": frozen["stegotext"],
    }


def _generate(frozen: dict[str, Any], arm: WrenArmId) -> tuple[list[str], str | None]:
    user, system = render_arm_prompts(
        arm,
        title=str(frozen["post_title"]),
        author=str(frozen.get("author") or ""),
        selftext=str(frozen["post_body"]),
        chain_section=chain_section_from_parent(str(frozen["parent_body"])),
        angle=frozen.get("selected_angle") or {},
    )
    from infrastructure.config import (
        get_workflow_stego_llm_temperature,
        resolve_workflow_llm_provider_and_model,
    )
    from workflows.adapters.llm import LLMAdapter

    provider, model = resolve_workflow_llm_provider_and_model("qwen/qwen3.5-9b")
    raw = LLMAdapter().call_llm(
        prompt=user,
        system_message=system,
        model=model,
        provider=provider,
        temperature=get_workflow_stego_llm_temperature(),
    )
    return _parse_three(raw), None


def _parse_three(raw: str) -> list[str]:
    text = raw.strip()
    if text.startswith("```"):
        text = "\n".join(text.splitlines()[1:])
        if text.endswith("```"):
            text = "\n".join(text.splitlines()[:-1])
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("expected a JSON array")
    return [str(item) for item in parsed[:3]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--out-dir",
        default=str(ROOT / "metrics/experiments/wren/g0g3_pilot"),
    )
    args = parser.parse_args()
    rows = _screen_rows(args.limit)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for row in rows:
        frozen = _frozen_from_row(row)
        for spec in all_arm_specs():
            if args.dry_run:
                user, system = render_arm_prompts(
                    spec.arm_id,
                    title=str(frozen["post_title"]),
                    author=str(frozen.get("author") or ""),
                    selftext=str(frozen["post_body"]),
                    chain_section=chain_section_from_parent(str(frozen["parent_body"])),
                    angle=frozen.get("selected_angle") or {},
                )
                records.append(
                    _record(spec.arm_id, frozen, [], None)
                    | {"user_chars": len(user), "system_chars": len(system)}
                )
                continue
            try:
                texts, error = _generate(frozen, spec.arm_id)
            except (OSError, ValueError, json.JSONDecodeError, KeyError, TypeError, RuntimeError) as exc:
                texts, error = [], str(exc)
            records.append(_record(spec.arm_id, frozen, texts, error))
    (out_dir / "attempts.jsonl").write_text(dump_jsonl(records), encoding="utf-8")
    print(json.dumps({"n": len(records), "out": str(out_dir), "dry_run": args.dry_run}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
