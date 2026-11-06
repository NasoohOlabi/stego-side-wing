"""Freeze independent payloads and run a bounded Luna full-message feasibility pilot."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from loguru import logger  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from infrastructure.config import get_workflow_encoding_settings  # noqa: E402
from infrastructure.json_logging import configure_api_logging  # noqa: E402
from workflows.adapters.llm import LLMAdapter  # noqa: E402
from workflows.pipelines.decode import DecodePipeline  # noqa: E402
from workflows.pipelines.receiver import ReceiverPipeline  # noqa: E402
from workflows.pipelines.stego import StegoPipeline  # noqa: E402
from workflows.utils.protocol_utils import stable_hash  # noqa: E402
from workflows.utils.stego_codec import selection_channel_capacity_report  # noqa: E402

_LOG = logger.bind(component="RecoveryDevelopmentPilot", trace_id=uuid4().hex)
OLD = ROOT / "metrics/e2e_runs/oppression25_fresh_20261003T113428Z"
ARCTIC = ROOT / "metrics/benchmark/arctic_shift_recovery_pilot_20260926/prepared_angles"
ENV = {
    "WORKFLOW_ENCODING_PROFILE": "balanced",
    "WORKFLOW_PAYLOAD_TRANSFORM": "plain",
    "WORKFLOW_CONTEXT_SAMPLER": "post_level_v1",
    "WORKFLOW_STEGO_PROMPT_STYLE": "anchored",
    "WORKFLOW_STEGO_LLM_TEMPERATURE": "0.7",
    "WORKFLOW_DECODE_LLM_TEMPERATURE": "0",
    "WORKFLOW_DECODE_SEMANTIC_TOP_N": "20",
    "WORKFLOW_DECODE_LLM_MAX_TRIES": "1",
    "WORKFLOW_STEGO_SAMPLE_ANGLE_COUNT": "1",
    "WORKFLOW_CAPACITY_LIMITS_ENABLED": "on",
}


class PilotConfig(BaseModel):
    """One fixed feasibility cell and its invocation budget."""

    model: str = "gpt-6-luna"
    reasoning_effort: str = "low"
    payload_bytes: int = 8
    max_frames: int = 20
    max_retries: int = 1
    minimum_exact: int = 8
    call_limit: int = Field(default=800, gt=0)
    timeout_s: int = Field(default=180, gt=0)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _code_identity() -> dict[str, str]:
    files = [ROOT / "uv.lock", ROOT / "config/workflow_llm_prompts.json"]
    files += sorted((ROOT / "src").rglob("*.py"))
    files += [Path(__file__).resolve()]
    return {str(p.relative_to(ROOT)): _file_hash(p) for p in files}


def _panel_sources() -> list[Path]:
    records = _load(OLD / "summary.json")["records"]
    indices = [0, 2, 3, 10, 12, 16, 19]
    sources = [OLD / "input-angles" / f"{records[i]['post_ids'][0]}.json" for i in indices]
    return sources + [ARCTIC / f"{post_id}.json" for post_id in ("1vygsir", "1vyg8wl", "1vyga2d")]


def _payload(post_id: str, size: int) -> str:
    digest = hashlib.sha256(
        f"recovery-development-20261003-independent:{post_id}".encode()
    ).digest()
    return "".join(chr(33 + b % 94) for b in digest[:size])


def _capacity_cells(post: dict[str, Any], sender: StegoPipeline) -> list[dict[str, Any]]:
    cells = []
    for bits in (32, 64, 128):
        payload = _payload(str(post["id"]), bits // 8)
        for limit in (8, 12, 20):
            plan = sender.plan_payload_frames(payload, [post], max_frames_per_post=limit)
            cells.append(
                {
                    "payload_bits": bits,
                    "carrier_limit": limit,
                    "fits": plan["succeeded"],
                    "frames": plan["frame_count"],
                    "recovery_meta": plan.get("recovery_meta"),
                    "compression": plan["prepared_payload"]["compression"],
                }
            )
    return cells


def _freeze_sample(
    out: Path, index: int, source: Path, config: PilotConfig, sender: StegoPipeline
) -> dict[str, Any]:
    post = _load(source)
    payload = _payload(str(post["id"]), config.payload_bytes)
    cells = _capacity_cells(post, sender)
    _write(out / "inputs" / f"sample_{index:04d}.json", post)
    _write(out / "sender_private" / f"payload_{index:04d}.json", {"payload": payload})
    return {
        "sample_index": index,
        "post_id": post["id"],
        "source": str(source),
        "source_sha256": _file_hash(source),
        "post_hash": stable_hash(post),
        "payload_sha256": stable_hash(payload),
        "body_present": bool(post.get("selftext")),
        "capacity": selection_channel_capacity_report(post),
        "cells": cells,
    }


def _pilot_manifest(config: PilotConfig, samples: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "config": config.model_dump(),
        "samples": samples,
        "code_sha256": _code_identity(),
        "settings": get_workflow_encoding_settings(),
        "environment_overrides": ENV,
        "semantic_model": "all-MiniLM-L6-v2",
        "codex_version": subprocess.check_output(
            [shutil.which("codex.cmd") or "codex", "--version"], text=True
        ).strip(),
        "temperature_control": "CLI does not expose temperature; requested adapter values are not applied",
        "receiver_contract": [
            "shared snapshot/codebook",
            "visible text and parent IDs",
            "supplied carrier order",
        ],
        "comparison_scope": "Luna feasibility only; no estimate of decoder-temperature treatment effect",
    }


def _prepare(out: Path, config: PilotConfig) -> dict[str, Any]:
    if (out / "manifest.json").exists():
        raise ValueError("Use a new directory to freeze a new pilot")
    sender = StegoPipeline()
    samples = [
        _freeze_sample(out, i, source, config, sender) for i, source in enumerate(_panel_sources())
    ]
    manifest = _pilot_manifest(config, samples)
    manifest["signature"] = stable_hash(manifest)
    _write(out / "manifest.json", manifest)
    return manifest


def _command(output: Path, directory: Path, config: PilotConfig) -> list[str]:
    return [
        shutil.which("codex.cmd") or "codex",
        "exec",
        "--ignore-user-config",
        "--model",
        config.model,
        "-c",
        f"model_reasoning_effort={config.reasoning_effort}",
        "--sandbox",
        "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--json",
        "--output-last-message",
        str(output),
        "-C",
        str(directory),
        "-",
    ]


def _usage_events(stdout: str) -> tuple[dict[str, Any] | None, list[str]]:
    usage = None
    tools = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event.get("usage"), dict):
            usage = event["usage"]
        item = event.get("item", {})
        if item.get("type") in {"command_execution", "mcp_tool_call", "web_search"}:
            tools.append(item["type"])
    return usage, tools


class LunaAdapter(LLMAdapter):
    """Calls the fixed CLI model with original prompts in fresh ephemeral sessions."""

    def __init__(self, out: Path, config: PilotConfig) -> None:
        self.out, self.config = out, config
        self.stage = "sender"
        self.calls = 0
        self.last_call_metadata: dict[str, Any] = {}
        self._log = _LOG.bind(component="LunaAdapter")

    def call_llm(
        self,
        prompt: str,
        system_message: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> str:
        del model, provider, max_tokens, kwargs
        if self.calls >= self.config.call_limit:
            raise RuntimeError("Frozen CLI call budget exhausted")
        self.calls += 1
        record = _cli_record(
            prompt, system_message, temperature, self.calls, self.stage, self.config
        )
        self.last_call_metadata = _call_metadata(record)
        _write(self.out / "llm_calls" / f"call_{self.calls:04d}.json", record)
        if record["exit_code"] or not record["response"].strip() or record["tool_calls"]:
            raise RuntimeError(
                f"CLI text-only call failed: exit={record['exit_code']}, tool_calls={record['tool_calls']}"
            )
        return record["response"]


def _invoke_cli(
    request: str, config: PilotConfig
) -> tuple[subprocess.CompletedProcess[str], str, int]:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="stego_luna_", ignore_cleanup_errors=True) as temp:
        output = Path(temp) / "response.txt"
        completed = subprocess.run(
            _command(output, Path(temp), config),
            input=request,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.timeout_s,
            check=False,
        )
        response = output.read_text(encoding="utf-8") if output.exists() else ""
    return completed, response, round((time.monotonic() - started) * 1000)


def _request_metadata(
    request: str, prompt: str, system_message: str | None, temperature: float, model: str
) -> dict[str, Any]:
    return {
        "request_hash": stable_hash(request),
        "system": system_message,
        "user": prompt,
        "requested_temperature": temperature,
        "effective_temperature": None,
        "actual_model": model,
        "backend": "codex_cli",
    }


def _cli_record(
    prompt: str,
    system_message: str | None,
    temperature: float,
    call: int,
    stage: str,
    config: PilotConfig,
) -> dict[str, Any]:
    request = (system_message or "") + "\n\n" + prompt
    completed, response, duration_ms = _invoke_cli(request, config)
    usage, tool_calls = _usage_events(completed.stdout)
    return {
        "call": call,
        "stage": stage,
        **_request_metadata(request, prompt, system_message, temperature, config.model),
        "response": response,
        "usage": usage,
        "duration_ms": duration_ms,
        "exit_code": completed.returncode,
        "tool_calls": tool_calls,
    }


def _call_metadata(record: dict[str, Any]) -> dict[str, Any]:
    usage = record["usage"] or {}
    return {
        "elapsed_ms": record["duration_ms"],
        "provider": "codex_cli",
        "model": record["actual_model"],
        "prompt_tokens": usage.get("input_tokens"),
        "completion_tokens": usage.get("output_tokens"),
    }


def _public_input(encoded: dict[str, Any]) -> dict[str, Any]:
    return {
        k: encoded[k]
        for k in ("posts", "sender_user_id", "ordered_frame_refs", "payload_transform")
    }


def _sample_inputs(out: Path, item: dict[str, Any]) -> tuple[dict[str, Any], str]:
    index = item["sample_index"]
    post = _load(out / "inputs" / f"sample_{index:04d}.json")
    payload = _load(out / "sender_private" / f"payload_{index:04d}.json")["payload"]
    if stable_hash(post) != item["post_hash"] or stable_hash(payload) != item["payload_sha256"]:
        raise ValueError("Frozen input or assigned payload changed")
    return post, payload


def _decode_sample(
    out: Path, index: int, encoded: dict[str, Any], adapter: LunaAdapter
) -> dict[str, Any] | None:
    if not encoded["succeeded"]:
        return None
    public = _public_input(encoded)
    _write(out / "public" / f"sample_{index:04d}.json", public)
    adapter.stage = "receiver"
    receiver = ReceiverPipeline(decode=DecodePipeline(llm=adapter))
    decoded = receiver.run_multi_frame(
        public["posts"],
        public["sender_user_id"],
        ordered_frame_refs=public["ordered_frame_refs"],
        payload_transform="plain",
    )
    _write(out / "receiver" / f"sample_{index:04d}.json", decoded)
    return decoded


def _sample_outcome(
    item: dict[str, Any],
    encoded: dict[str, Any],
    decoded: dict[str, Any] | None,
    payload: str,
    started: float,
) -> dict[str, Any]:
    return {
        "sample_index": item["sample_index"],
        "post_id": item["post_id"],
        "generated": encoded["succeeded"],
        "exact": bool(decoded and decoded["succeeded"] and decoded["payload"] == payload),
        "silent_mismatch": bool(decoded and decoded["succeeded"] and decoded["payload"] != payload),
        "frames": encoded["frame_count"],
        "error": (decoded or encoded).get("error"),
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def _run_sample(
    out: Path, item: dict[str, Any], config: PilotConfig, adapter: LunaAdapter
) -> dict[str, Any]:
    post, payload = _sample_inputs(out, item)
    sender_decode = DecodePipeline(llm=adapter)
    sender = StegoPipeline(llm=adapter, decode_pipeline=sender_decode)
    adapter.stage = "sender"
    started = time.monotonic()
    encoded = sender.encode_payload_frames(
        payload, [post], max_frames_per_post=config.max_frames, max_retries=config.max_retries
    )
    _write(out / "sender_private" / f"encoded_{item['sample_index']:04d}.json", encoded)
    decoded = _decode_sample(out, item["sample_index"], encoded, adapter)
    return _sample_outcome(item, encoded, decoded, payload, started)


def _check_freeze(manifest: dict[str, Any]) -> None:
    if (
        manifest["code_sha256"] != _code_identity()
        or manifest["settings"] != get_workflow_encoding_settings()
    ):
        raise ValueError("Code or resolved settings differ from frozen pilot")


def _pilot_summary(
    manifest: dict[str, Any], records: list[dict[str, Any]], calls: int, config: PilotConfig
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "signature": manifest["signature"],
        "records": records,
        "attempted": len(records),
        "exact": sum(r["exact"] for r in records),
        "silent_mismatches": sum(r["silent_mismatch"] for r in records),
        "total_calls": calls,
        "planned": len(manifest["samples"]),
    }
    summary["gate"] = (
        "no-go"
        if summary["silent_mismatches"] or len(records) - summary["exact"] > 2
        else "go"
        if len(records) == 10 and summary["exact"] >= config.minimum_exact
        else "incomplete"
    )
    return summary


def _run(out: Path, manifest: dict[str, Any], limit: int) -> dict[str, Any]:
    _check_freeze(manifest)
    config = PilotConfig.model_validate(manifest["config"])
    records = _load(out / "summary.json")["records"] if (out / "summary.json").exists() else []
    adapter = LunaAdapter(out, config)
    adapter.calls = len(list((out / "llm_calls").glob("call_*.json")))
    for item in manifest["samples"]:
        if any(r["sample_index"] == item["sample_index"] for r in records):
            continue
        if len(records) >= limit or sum(not r["exact"] for r in records) > 2:
            break
        _LOG.info(
            "development_sample_start", sample_index=item["sample_index"], post_id=item["post_id"]
        )
        records.append(_run_sample(out, item, config, adapter))
        summary = _pilot_summary(manifest, records, adapter.calls, config)
        _write(out / "summary.json", summary)
        _LOG.info("development_sample_complete", **records[-1], gate=summary["gate"])
    return _load(out / "summary.json")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    os.environ.update(ENV)
    configure_api_logging(log_file=args.run_dir / "events.jsonl", log_stderr=False)
    if args.prepare_only:
        manifest = _prepare(args.run_dir, PilotConfig())
        _LOG.info("development_panel_frozen", signature=manifest["signature"])
        return 0
    summary = _run(args.run_dir, _load(args.run_dir / "manifest.json"), args.limit)
    _LOG.info(
        "development_run_finished",
        gate=summary["gate"],
        exact=summary["exact"],
        attempted=summary["attempted"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
