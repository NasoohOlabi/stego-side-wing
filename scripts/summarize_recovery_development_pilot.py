"""Join private audit after completed receiver runs; summarize costs and confusions."""

from __future__ import annotations

import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from diagnose_saved_recovery_batch import logged_prompt_matches, shown_angles


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _receiver_call(text: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    matches = [
        c for c in calls if c["stage"] == "receiver" and logged_prompt_matches(text, c["user"])
    ]
    if len(matches) != 1:
        raise ValueError("Expected exactly one fresh receiver call per completed carrier")
    return matches[0]


def _frame_diagnosis(
    frame: dict[str, Any], observed: dict[str, Any], calls: list[dict[str, Any]]
) -> dict[str, Any]:
    call = _receiver_call(frame["stego_text"], calls)
    shortlist = [a["idx"] for a in shown_angles(call["system"])]
    same_request = [
        c for c in calls if c["stage"] == "sender" and c["request_hash"] == call["request_hash"]
    ]
    return {
        "frame_index": frame["frame_index"],
        "target": frame["selected_angle_index"],
        "decoded": observed["decoded_angle_index"],
        "shortlist": shortlist,
        "target_in_shortlist": frame["selected_angle_index"] in shortlist,
        "selection_correct": frame["selected_angle_index"] == observed["decoded_angle_index"],
        "receiver_call": call["call"],
        "receiver_response": call["response"],
        "identical_request_sender_responses": [c["response"] for c in same_request],
        "different_response_to_identical_request": any(
            c["response"] != call["response"] for c in same_request
        ),
    }


def _text_properties(texts: list[str]) -> dict[str, int]:
    return {
        "visible_words_saved_carriers": sum(len(t.split()) for t in texts),
        "saved_carriers_with_mojibake_markers": sum(
            any(m in t for m in ["â€", "Ã", "ðŸ", "\ufffd"]) for t in texts
        ),
        "saved_carriers_with_hidden_format_chars": sum(
            any(unicodedata.category(c) == "Cf" for c in t) for t in texts
        ),
    }


def _message(folder: Path, record: dict[str, Any], calls: list[dict[str, Any]]) -> dict[str, Any]:
    index = record["sample_index"]
    encoded = _load(folder / "sender_private" / f"encoded_{index:04d}.json")
    decoded = (
        _load(folder / "receiver" / f"sample_{index:04d}.json") if record["generated"] else None
    )
    frames = (
        [
            _frame_diagnosis(f, g, calls)
            for f, g in zip(encoded["frames"], decoded["frames"], strict=True)
        ]
        if decoded
        else []
    )
    texts = [f["stego_text"] for f in encoded["frames"]]
    return {
        **record,
        "frame_diagnosis": frames,
        **_text_properties(texts),
        "generation_error": encoded.get("error"),
    }


def _costs(calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "calls": len(calls),
        "calls_by_stage": dict(Counter(c["stage"] for c in calls)),
        "input_tokens": sum((c.get("usage") or {}).get("input_tokens", 0) for c in calls),
        "output_tokens": sum((c.get("usage") or {}).get("output_tokens", 0) for c in calls),
        "cached_input_tokens": sum(
            (c.get("usage") or {}).get("cached_input_tokens", 0) for c in calls
        ),
        "summed_call_duration_ms": sum(c["duration_ms"] for c in calls),
        "tool_calls": sum(len(c["tool_calls"]) for c in calls),
        "calls_missing_usage": sum(c.get("usage") is None for c in calls),
        "effective_temperature": None,
    }


def _capacity(manifest: dict[str, Any]) -> list[dict[str, int]]:
    return [
        {
            "payload_bits": bits,
            "carrier_limit": limit,
            "fit": sum(
                c["fits"]
                for s in manifest["samples"]
                for c in s["cells"]
                if c["payload_bits"] == bits and c["carrier_limit"] == limit
            ),
            "assigned": len(manifest["samples"]),
        }
        for bits in (32, 64, 128)
        for limit in (8, 12, 20)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()
    folder = args.run_dir
    summary, manifest = _load(folder / "summary.json"), _load(folder / "manifest.json")
    calls = [_load(p) for p in sorted((folder / "llm_calls").glob("*.json"))]
    messages = [_message(folder, r, calls) for r in summary["records"]]
    frames = [f for m in messages for f in m["frame_diagnosis"]]
    report = {
        "signature": summary["signature"],
        "summary_sha256": hashlib.sha256((folder / "summary.json").read_bytes()).hexdigest(),
        "gate": summary["gate"],
        "messages": messages,
        "costs": _costs(calls),
        "capacity_cells": _capacity(manifest),
        "complete_frames": len(frames),
        "incorrect_selections": sum(not f["selection_correct"] for f in frames),
        "retrieval_omissions": sum(not f["target_in_shortlist"] for f in frames),
        "unattempted": summary["planned"] - summary["attempted"],
    }
    (folder / "analysis.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
