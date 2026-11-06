#!/usr/bin/env python3
"""Extract token/cost fields from existing LM Studio prompt logs and Codex J1 usage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
ANSWERS = _REPO_ROOT / "docs/reports/project-wren/answers"
LOGS = _REPO_ROOT / "logs"
METRICS = _REPO_ROOT / "metrics/experiments/wren"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _mean(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _stats(values: list[int]) -> dict[str, Any]:
    return {
        "n": len(values),
        "sum": sum(values),
        "mean": _mean(values),
        "min": min(values) if values else None,
        "max": max(values) if values else None,
    }


def _kind(row: dict[str, Any]) -> str:
    system = str(row.get("system_message") or "")
    if "Write three short candidate Reddit replies" in system:
        return "generate"
    if "choose exactly one angle" in system or "idx:" in str(row.get("user_prompt") or "")[:80]:
        return "decode"
    if "revise one Reddit reply" in system.lower() or "fresh natural reply" in str(row.get("user_prompt") or ""):
        return "sharpen"
    return "other"


def harvest_prompt_logs() -> dict[str, Any]:
    files = sorted(LOGS.glob("stego_prompts_20260919_*.log"))
    g0g3_names = {"stego_prompts_20260919_171301.log", "stego_prompts_20260919_171535.log"}
    by_kind: dict[str, list[dict[str, int]]] = {"generate": [], "decode": [], "sharpen": [], "other": []}
    g0g3_kind: dict[str, list[dict[str, int]]] = {"generate": [], "decode": [], "sharpen": [], "other": []}
    n_files = 0
    n_rows = 0
    n_with_tokens = 0
    for path in files:
        n_files += 1
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip().startswith("{"):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            n_rows += 1
            pt = row.get("prompt_tokens")
            ct = row.get("completion_tokens")
            if not isinstance(pt, int) and not isinstance(ct, int):
                continue
            n_with_tokens += 1
            item = {
                "prompt_tokens": int(pt or 0),
                "completion_tokens": int(ct or 0),
            }
            kind = _kind(row)
            by_kind[kind].append(item)
            if path.name in g0g3_names:
                g0g3_kind[kind].append(item)
    def _by_kind(buckets: dict[str, list[dict[str, int]]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for kind, rows in buckets.items():
            prompts = [item["prompt_tokens"] for item in rows]
            comps = [item["completion_tokens"] for item in rows]
            out[kind] = {
                "n": len(rows),
                "prompt_tokens": _stats(prompts),
                "completion_tokens": _stats(comps),
            }
        return out

    return {
        "n_log_files": n_files,
        "n_rows": n_rows,
        "n_with_tokens": n_with_tokens,
        "by_kind": _by_kind(by_kind),
        "g0_g3_window_logs": sorted(g0g3_names),
        "g0_g3_window": _by_kind(g0g3_kind),
    }


def harvest_codex_usage() -> dict[str, Any]:
    files = list(METRICS.rglob("standout_judgments.jsonl"))
    n = 0
    with_usage = 0
    input_tokens: list[int] = []
    output_tokens: list[int] = []
    keys: set[str] = set()
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            n += 1
            usage = row.get("usage")
            if not isinstance(usage, dict) or not usage:
                continue
            with_usage += 1
            keys.update(str(key) for key in usage)
            inp = usage.get("input_tokens") or usage.get("prompt_tokens") or usage.get("inputTokens")
            out = usage.get("output_tokens") or usage.get("completion_tokens") or usage.get("outputTokens")
            if isinstance(inp, int):
                input_tokens.append(inp)
            if isinstance(out, int):
                output_tokens.append(out)
    return {
        "n_judgment_rows": n,
        "n_with_usage": with_usage,
        "usage_keys": sorted(keys),
        "input_tokens": _stats(input_tokens),
        "output_tokens": _stats(output_tokens),
        "n_files": len(files),
    }


def main() -> int:
    payload = {
        "lm_studio_prompt_logs": harvest_prompt_logs(),
        "codex_j1_usage": harvest_codex_usage(),
        "note": (
            "LM Studio token counts live in logs/stego_prompts_*.log (not G0-G3 arm JSON). "
            "Codex usage is whatever the judge CLI persisted on standout_judgments.jsonl."
        ),
    }
    _write_json(ANSWERS / "w0_w1_token_costs.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
