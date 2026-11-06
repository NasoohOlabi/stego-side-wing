"""Audit a saved post-level batch and replay recorded receiver decisions offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from loguru import logger
from pydantic import BaseModel, Field

from infrastructure.config import override_workflow_context_sampler
from infrastructure.json_logging import configure_api_logging
from workflows.pipelines.decode import DecodePipeline
from workflows.pipelines.receiver import (
    ReceiverPipeline,
    build_pre_sender_post_all,
)
from workflows.utils.protocol_utils import angle_signature, stable_hash
from workflows.utils.stego_codec import (
    build_dictionary_report,
    build_shared_payload_dictionary,
    flatten_nested_angles,
)

_LOG = logger.bind(component="SavedRecoveryDiagnosis", trace_id=uuid4().hex)


class DecodeCall(BaseModel):
    """Recorded public decoder request and its observed result."""

    user: str = ""
    system: str = ""
    allowed: list[int] = Field(default_factory=list)
    index: int | None = None
    strict: bool = False
    response: str = ""
    how: str | None = None
    text_length: int = 0


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _event_rows(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _update_call(call: DecodeCall, row: dict[str, Any]) -> None:
    message = row.get("message")
    if message == "decode_prompt_user":
        call.user = row.get("prompt_body", "")
    elif message == "decode_prompt_system":
        call.system = row.get("prompt_body", "")
    elif message == "decode_semantic_candidate_diagnostics":
        call.allowed = [int(i) for i in row.get("allowed_indices", "").split(",") if i]
    elif message == "decode_llm_raw_response":
        call.response = row.get("response_body", "")
    elif message in {
        "decode_index_resolved",
        "decode_strict_index_resolved",
        "decode_rank_fallback",
    }:
        call.index = row.get("decoded_index")
        call.how = row.get("extract_how")
    elif message == "decode_unparsed_llm_fallback":
        call.index = row.get("semantic_fallback_index")
        call.how = "semantic_fallback"
    if str(message).startswith("decode_strict_"):
        call.strict = True


def _sample_calls(rows: list[dict[str, Any]]) -> dict[int, list[DecodeCall]]:
    samples: dict[int, list[DecodeCall]] = {}
    calls: list[DecodeCall] | None = None
    current: DecodeCall | None = None
    for row in rows:
        if row.get("message") == "sample_start":
            calls = samples.setdefault(int(row["sample_index"]), [])
            current = None
        if calls is None:
            continue
        if row.get("message") == "decode_start":
            current = DecodeCall(text_length=int(row.get("text_len", 0)))
            calls.append(current)
        if current is not None:
            _update_call(current, row)
    return samples


def shown_angles(system: str) -> list[dict[str, Any]]:
    decoder = json.JSONDecoder()
    for position, char in enumerate(system):
        if char != "[":
            continue
        try:
            value, _ = decoder.raw_decode(system[position:])
        except ValueError:
            continue
        if (
            isinstance(value, list)
            and value
            and all(isinstance(item, dict) and "idx" in item for item in value)
        ):
            return value
    return []


def _logged_text_matches(text: str, logged: str) -> bool:
    """The redirected historical log replaced some Unicode with U+FFFD."""
    if len(text) != len(logged):
        return False
    return all(a == b or b == "\ufffd" for a, b in zip(text, logged, strict=True))


def logged_prompt_matches(text: str, prompt: str) -> bool:
    marker = "### INPUT TEXT:\n"
    if marker not in prompt:
        return False
    start = prompt.index(marker) + len(marker)
    return _logged_text_matches(text, prompt[start : start + len(text)])


class RecordedDecoder(DecodePipeline):
    """Replays captured classification outcomes without sender audit inputs."""

    def __init__(self, calls: list[DecodeCall]) -> None:
        self.calls = iter(calls)
        self.consumed = 0
        self._log = _LOG.bind(component="RecordedDecoder")

    def decode(
        self,
        stego_text: str,
        angles: list[dict[str, Any]],
        few_shots: list[dict[str, Any]] | None = None,
        base_url: str | None = None,
        strict_mode: bool = False,
    ) -> int | None:
        del few_shots, base_url, strict_mode
        call = next(self.calls)
        if call.user and not logged_prompt_matches(stego_text, call.user):
            raise ValueError("Recorded decoder text does not match the public carrier")
        if call.text_length != len(stego_text):
            raise ValueError("Recorded decoder text length differs from public carrier")
        for shown in shown_angles(call.system):
            if not all(
                _logged_text_matches(a, b)
                for a, b in zip(
                    angle_signature(angles[shown["idx"]]), angle_signature(shown), strict=True
                )
            ):
                raise ValueError("Recorded shortlist does not match public codebook")
        self.consumed += 1
        return call.index


def _replay(public: dict[str, Any], calls: list[DecodeCall]) -> dict[str, Any]:
    decoder = RecordedDecoder(calls)
    receiver = ReceiverPipeline(decode=decoder)
    with override_workflow_context_sampler("post_level_v1"):
        result = receiver.run_multi_frame(
            public["posts"],
            public["sender_user_id"],
            ordered_frame_refs=public["ordered_frame_refs"],
            payload_transform=public["payload_transform"],
        )
    if decoder.consumed != len(calls):
        raise ValueError("Receiver did not consume all recorded frame decisions")
    return result


def _frame_hashes(public: dict[str, Any], private: dict[str, Any]) -> dict[str, Any]:
    sender = public["sender_user_id"]
    contexts = [build_pre_sender_post_all(p, sender) for p in public["posts"]]
    return {
        "public_input_hash": stable_hash(public),
        "snapshot_hash": stable_hash(contexts),
        "payload_dictionary_hash": stable_hash(build_shared_payload_dictionary(contexts)),
        "expected_payload_dictionary_hash": private["prepared_payload"]["dictionary_hash"],
    }


def _classify_frame(frame: dict[str, Any], call: DecodeCall, hash_agreement: bool) -> str:
    if not hash_agreement:
        return "codebook_disagreement"
    if call.index == frame["selected_angle_index"]:
        return "correct_selection"
    if frame["selected_angle_index"] not in call.allowed:
        return "retrieval_omission"
    return "classification_abstention" if call.index is None else "classification_confusion"


def _selection_audit(
    frame: dict[str, Any], call: DecodeCall, context: dict[str, Any]
) -> dict[str, Any]:
    angles = [dict(a, idx=i) for i, a in enumerate(flatten_nested_angles(context))]
    audit = frame["sender_audit"]
    agrees = stable_hash(angles) == audit["angles_hash"]
    return {
        "frame_index": frame["frame_index"],
        "parent_id": frame["parent_id"],
        "comment_id": frame["comment_id"],
        "text_hash": stable_hash(frame["stego_text"]),
        "intended_index": frame["selected_angle_index"],
        "receiver_index": call.index,
        "sender_accepted_indices": [frame["selected_angle_index"]],
        "receiver_shortlist": call.allowed,
        "sender_codebook_hash": audit["angles_hash"],
        "receiver_codebook_hash": stable_hash(angles),
        "codebook_agreement": agrees,
        "intended_in_shortlist": frame["selected_angle_index"] in call.allowed,
        "stage": _classify_frame(frame, call, agrees),
    }


def _transport_audit(
    frame: dict[str, Any], observed: dict[str, Any], context: dict[str, Any]
) -> dict[str, Any]:
    return {
        "dictionary_agreement": build_dictionary_report(context)["texts_hash"]
        == frame["sender_audit"]["dictionary_hash"],
        "bits_match": any(
            bits[: frame["bits_used"]] == frame["frame_bits"]
            for bits in observed.get("frame_candidates", [])
        ),
        "sender_bits": frame["frame_bits"],
        "receiver_bits": observed.get("frame_candidates", []),
    }


def _frame_audit(
    frame: dict[str, Any], observed: dict[str, Any], call: DecodeCall, context: dict[str, Any]
) -> dict[str, Any]:
    return {
        **_selection_audit(frame, call, context),
        **_transport_audit(frame, observed, context),
        "receiver_extract_how": call.how,
        "receiver_response": call.response,
        "sender_candidate_validation": frame["sender_audit"].get("candidate_validation"),
        "missing_fields": ["per_frame_retry_count"]
        + (["receiver_user_prompt"] if not call.user else [])
        + (["receiver_system_prompt"] if not call.system else []),
    }


def _call_comparison(
    frame: dict[str, Any], receiver: DecodeCall, calls: list[DecodeCall]
) -> dict[str, Any]:
    sender = [c for c in calls if c.strict and logged_prompt_matches(frame["stego_text"], c.user)]
    identical = [
        c for c in sender if c.system and c.system == receiver.system and c.user == receiver.user
    ]
    return {
        "recorded_sender_indices": [c.index for c in sender],
        "identical_prompt_sender_indices": [c.index for c in identical],
        "identical_prompt_disagreement": bool(identical)
        and any(c.index != receiver.index for c in identical),
        "user_prompt_hash": stable_hash(receiver.user) if receiver.user else None,
        "system_prompt_hash": stable_hash(receiver.system) if receiver.system else None,
        "log_unicode_replacement_count": receiver.user.count("\ufffd")
        + receiver.system.count("\ufffd"),
    }


def _generation_failure(index: int, private: dict[str, Any]) -> dict[str, Any]:
    return {
        "sample_index": index,
        "stage": "generation_failure",
        "frames": [],
        "error": private["error"],
        "failed_frame_index": private["failed_frame_index"],
        "missing_fields": ["receiver_decisions_for_unemitted_sequence"],
    }


def _validated_replay(
    public: dict[str, Any], record: dict[str, Any], calls: list[DecodeCall]
) -> dict[str, Any]:
    count = len(public["ordered_frame_refs"])
    observed_calls = calls[-count:]
    if len(observed_calls) != count or any(c.strict for c in observed_calls):
        raise ValueError("Final calls are not the complete independent receiver sequence")
    replay = _replay(public, observed_calls)
    if (
        replay["succeeded"] != record["decode"]["succeeded"]
        or replay.get("error") != record["decode"]["error"]
    ):
        raise ValueError(
            f"Sample {record['sample_index']}: replay {replay.get('error')} differs from original {record['decode']}"
        )
    return replay


def _complete_frames(
    public: dict[str, Any], private: dict[str, Any], replay: dict[str, Any], calls: list[DecodeCall]
) -> list[dict[str, Any]]:
    count = len(public["ordered_frame_refs"])
    observed_calls = calls[-count:]
    by_id = {
        str(p["id"]): build_pre_sender_post_all(p, public["sender_user_id"])
        for p in public["posts"]
    }
    frames = [
        _frame_audit(f, o, c, by_id[f["post_id"]])
        for f, o, c in zip(private["frames"], replay["frames"], observed_calls, strict=True)
    ]
    for audit, frame, call in zip(frames, private["frames"], observed_calls, strict=True):
        audit.update(_call_comparison(frame, call, calls[:-count]))
    return frames


def _audit_sample(root: Path, record: dict[str, Any], calls: list[DecodeCall]) -> dict[str, Any]:
    index = record["sample_index"]
    private = _load(root / f"sender_private/sample_{index:04d}.json")
    if not private["succeeded"]:
        return _generation_failure(index, private)
    public = _load(root / f"public/sample_{index:04d}.json")
    replay = _validated_replay(public, record, calls)
    frames = _complete_frames(public, private, replay, calls)
    return {
        "sample_index": index,
        "stage": "exact_recovery" if replay["succeeded"] else "receiver_failure",
        "error": replay.get("error"),
        "payload_match": replay.get("payload") == private["payload"],
        "hashes": _frame_hashes(public, private),
        "frames": frames,
        "first_failing_frame": next(
            (f["frame_index"] for f in frames if f["stage"] != "correct_selection"), None
        ),
    }


def _source_manifest(root: Path) -> dict[str, Any]:
    files = [root / "summary.json", root / "manifest.json", root / "generation.log"]
    files += sorted((root / "public").glob("*.json"))
    files += sorted((root / "sender_private").glob("*.json"))
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def _alignment_summary(
    samples: list[dict[str, Any]], frames: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "codebook_mismatches": sum(not f["codebook_agreement"] for f in frames),
        "dictionary_mismatches": sum(not f["dictionary_agreement"] for f in frames),
        "payload_dictionary_mismatches": sum(
            s.get("hashes", {}).get("payload_dictionary_hash")
            != s.get("hashes", {}).get("expected_payload_dictionary_hash")
            for s in samples
            if s.get("hashes")
        ),
    }


def _summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    frames = [f for s in samples for f in s["frames"]]
    return {
        "attempts": len(samples),
        "sample_stages": dict(Counter(s["stage"] for s in samples)),
        "complete_frames": len(frames),
        "frame_stages": dict(Counter(f["stage"] for f in frames)),
        **_alignment_summary(samples, frames),
        "silent_mismatches": sum(
            s["stage"] == "exact_recovery" and not s["payload_match"] for s in samples
        ),
        "identical_prompt_disagreement_frames": sum(
            f["identical_prompt_disagreement"] for f in frames
        ),
        "frames_missing_receiver_user_prompt": sum(
            "receiver_user_prompt" in f["missing_fields"] for f in frames
        ),
        "frames_missing_receiver_system_prompt": sum(
            "receiver_system_prompt" in f["missing_fields"] for f in frames
        ),
        "receiver_replay": "recorded_outputs_through_real_receiver_no_llm_calls",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--require-all-recovered", action="store_true")
    args = parser.parse_args()
    configure_api_logging(log_file=args.out_dir / "diagnosis.jsonl", log_stderr=False)
    sources = _source_manifest(args.run_dir)
    calls = _sample_calls(_event_rows(args.run_dir / "generation.log"))
    records = _load(args.run_dir / "summary.json")["records"]
    samples = [_audit_sample(args.run_dir, r, calls[r["sample_index"]]) for r in records]
    report: dict[str, Any] = {"sources": sources, "summary": _summary(samples), "samples": samples}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _LOG.info(
        "saved_recovery_diagnosis", **report["summary"], report=str(args.out_dir / "report.json")
    )
    return int(args.require_all_recovered and any(s["stage"] != "exact_recovery" for s in samples))


if __name__ == "__main__":
    raise SystemExit(main())
