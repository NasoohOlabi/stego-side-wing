"""Small offline independent-recovery pilot under a declared public channel.

The receiver sees the shared frozen snapshot, the shared codebook, and the
caller-supplied frame order. It does not see sender audit bits, the selected
angle index, or the compressed payload. The classifier is exact tangent text
match, not the production LLM decoder. Visible-text ZLG reveal is recorded
only when the local service answers /health.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from infrastructure.config import override_workflow_context_sampler  # noqa: E402
from workflows.pipelines.receiver import ReceiverPipeline  # noqa: E402
from workflows.pipelines.stego_comment_tree import append_comment_to_tree, clone_post  # noqa: E402
from workflows.pipelines.stego_multiframe import plan_payload_frames  # noqa: E402
from workflows.utils.protocol_utils import stable_hash  # noqa: E402
from workflows.utils.stego_codec import (  # noqa: E402
    compress_payload,
    selection_channel_capacity_report,
)
from workflows.utils.text_utils import flatten_comments  # noqa: E402

SENDER_ID = "pilot-sender"
POST_COUNT = 16
MAX_FRAMES_PER_POST = 8
CLEAN_PAYLOADS = ("A", "hi", "note")
PRIVATE_KEYS = {
    "sender_audit",
    "selected_angle_index",
    "compressed_full",
    "compressed_payload",
    "embedding_plan",
    "recoverableBits",
}
CHANNEL_CONTRACT = {
    "snapshot": "shared_frozen",
    "codebook": "shared_frozen",
    "ordered_frame_refs": "external_side_information",
    "payload_length": "carried_in_versioned_frame_stream",
    "payload_transform": "plain",
    "selection_path": "lossless_recoverable_width",
    "sender_selected_index": "sender_private",
    "compressed_payload": "sender_private",
    "sender_audit": "sender_private",
    "classifier": "offline_exact_tangent_match",
    "classifier_note": (
        "Exact match of visible comment text to one shared tangent. "
        "This is not the production LLM decoder."
    ),
    "zlg_visible_text_reveal": "separate_baseline_lane",
}
STEP5_BLOCKED = (
    "Clean cases recover only under the declared exact-match classifier and "
    "shared codebook. Damaged inputs fail closed at classification, parent "
    "lookup, or frame integrity. LLM classification, semantic retrieval, "
    "judge naturalness, and a same-model no-payload control were not measured, "
    "so there is no predeclared naturalness failure stage to intervene on."
)


def _canonical_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _signature(manifest: dict[str, Any]) -> str:
    encoded = json.dumps(manifest, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _write_immutable(path: Path, value: dict[str, Any]) -> None:
    content = _canonical_bytes(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(content)
    except FileExistsError:
        if path.read_bytes() != content:
            raise ValueError(f"Refusing to replace different pilot artifact: {path}") from None


def _private_keys(value: Any, found: set[str] | None = None) -> set[str]:
    found = found if found is not None else set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in PRIVATE_KEYS:
                found.add(str(key))
            _private_keys(item, found)
    elif isinstance(value, list):
        for item in value:
            _private_keys(item, found)
    return found


def _angles(post_id: str) -> list[dict[str, str]]:
    return [
        {
            "source_quote": f"{post_id} quote {index}",
            "tangent": f"{post_id} tangent {index}",
            "category": "pilot",
        }
        for index in range(5)
    ]


def _comments(post_id: str) -> list[dict[str, Any]]:
    """Six choices (root plus five comments), including one nested reply.

    Recoverable comment width is floor(log2(6)) = 2, so indices 0-3 are the
    usable parents: root, a top-level comment, that comment's reply, and the
    next top-level comment.
    """
    return [
        {
            "id": f"{post_id}-a",
            "author": "human",
            "body": f"{post_id} top remark",
            "replies": [
                {
                    "id": f"{post_id}-a1",
                    "author": "human",
                    "body": f"{post_id} nested reply",
                    "parent_id": f"{post_id}-a",
                    "replies": [],
                }
            ],
        },
        {
            "id": f"{post_id}-b",
            "author": "human",
            "body": f"{post_id} second remark",
            "replies": [],
        },
        {
            "id": f"{post_id}-c",
            "author": "human",
            "body": f"{post_id} third remark",
            "replies": [],
        },
        {
            "id": f"{post_id}-d",
            "author": "human",
            "body": f"{post_id} fourth remark",
            "replies": [],
        },
    ]


def frozen_posts() -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    for index in range(POST_COUNT):
        post_id = f"pilot-post-{index + 1}"
        posts.append(
            {
                "id": post_id,
                "title": f"Pilot discussion {index + 1}",
                "selftext": f"Frozen context for {post_id}.",
                "comments": _comments(post_id),
                "angles": _angles(post_id),
            }
        )
    return posts


def _prepare_plain(payload: str) -> dict[str, Any]:
    compressed = compress_payload(payload, [])
    return {
        "payload_transform": "plain",
        "protected_payload": payload,
        "compression": compressed,
        "payload_bits": compressed["compressed"],
    }


def _is_power_of_two(value: int) -> bool:
    return value > 0 and value & (value - 1) == 0


def _nested_comment_ids(post: dict[str, Any]) -> set[str]:
    nested: set[str] = set()

    def walk(nodes: list[Any], *, depth: int) -> None:
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if depth > 0:
                nested.add(str(node.get("id")))
            replies = node.get("replies", [])
            if isinstance(replies, list):
                walk(replies, depth=depth + 1)

    comments = post.get("comments", [])
    if isinstance(comments, list):
        walk(comments, depth=0)
    return nested


def exact_tangent_decode(
    stego_text: str,
    angles: list[dict[str, Any]],
    few_shots: list[dict[str, Any]] | None = None,
    base_url: str | None = None,
    strict_mode: bool = False,
) -> int | None:
    """Map visible text to one shared tangent. Ambiguous or unknown text abstains."""
    text = stego_text.strip()
    hits = [
        index
        for index, angle in enumerate(angles)
        if str(angle.get("tangent") or "").strip() == text
    ]
    if len(hits) == 1:
        return hits[0]
    return None


def _selected_tangent(frame: dict[str, Any]) -> str:
    selected = frame.get("embedding_plan", {}).get("angleEmbedding", {}).get("selectedAngle", {})
    return str(selected.get("tangent") or "")


def _materialize(posts: list[dict[str, Any]], plan: dict[str, Any]) -> dict[str, Any]:
    public_posts = [clone_post(post) for post in posts]
    ordered_refs: list[dict[str, str]] = []
    sender_frames: list[dict[str, Any]] = []
    for index, frame in enumerate(plan["frames"]):
        comment_id = f"mf_{index + 1}"
        comment = {
            "id": comment_id,
            "author": SENDER_ID,
            "body": _selected_tangent(frame),
            "parent_id": frame.get("parent_id"),
            "created_utc": index,
            "replies": [],
        }
        post_index = int(frame["post_index"])
        public_posts[post_index]["comments"] = append_comment_to_tree(
            list(public_posts[post_index].get("comments", []) or []),
            comment,
            frame.get("parent_id"),
        )
        ordered_refs.append({"post_id": str(frame["post_id"]), "comment_id": comment_id})
        sender_frames.append(
            {
                "post_id": frame.get("post_id"),
                "comment_id": comment_id,
                "parent_id": frame.get("parent_id"),
                "selected_angle_index": frame.get("selected_angle_index"),
                "frame_bits": frame.get("frame_bits"),
                "tangent": _selected_tangent(frame),
            }
        )
    public = {
        "posts": public_posts,
        "ordered_frame_refs": ordered_refs,
        "sender_user_id": SENDER_ID,
        "payload_transform": "plain",
    }
    return {"public": public, "sender_frames": sender_frames}


def _damage_visible_text(public: dict[str, Any]) -> dict[str, Any]:
    damaged = json.loads(json.dumps(public))
    for post in damaged["posts"]:
        for comment in flatten_comments(post.get("comments", [])):
            if comment.get("author") == SENDER_ID:
                comment["body"] = f"{comment.get('body', '')} damaged"
                return damaged
    raise RuntimeError("No sender carrier to damage")


def _damage_parent(public: dict[str, Any], sender_frames: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep the carrier visible but point it at a parent the snapshot does not contain."""
    damaged = json.loads(json.dumps(public))
    comment_id = str(sender_frames[0]["comment_id"])
    for post in damaged["posts"]:
        for comment in flatten_comments(post.get("comments", [])):
            if str(comment.get("id")) == comment_id:
                comment["parent_id"] = "missing-parent"
                return damaged
    raise RuntimeError("No carrier comment to detach from its parent")


def _damage_order(public: dict[str, Any]) -> dict[str, Any]:
    damaged = json.loads(json.dumps(public))
    refs = list(damaged["ordered_frame_refs"])
    if len(refs) < 2:
        raise RuntimeError("Need at least two frames to damage order")
    damaged["ordered_frame_refs"] = list(reversed(refs))
    return damaged


def _damage_codebook(public: dict[str, Any]) -> dict[str, Any]:
    damaged = json.loads(json.dumps(public))
    for post in damaged["posts"]:
        for angle in post.get("angles", []):
            angle["tangent"] = f"{angle.get('tangent', '')} drifted"
    return damaged


def _codebook_hashes(posts: list[dict[str, Any]]) -> dict[str, str]:
    return {str(post["id"]): stable_hash(post.get("angles", [])) for post in posts}


def _receive(public: dict[str, Any]) -> tuple[dict[str, Any], float]:
    receiver = ReceiverPipeline()
    receiver.decode.decode = exact_tangent_decode
    started = time.perf_counter()
    with override_workflow_context_sampler("post_level_v1"):
        result = receiver.run_multi_frame(
            public["posts"],
            public["sender_user_id"],
            ordered_frame_refs=public["ordered_frame_refs"],
            payload_transform=public["payload_transform"],
        )
    elapsed_ms = (time.perf_counter() - started) * 1000
    return result, elapsed_ms


def _recovered_bits_match(candidate: str, frame_bits: str) -> bool:
    """Accept the final frame's recoverable codeword when unused tail bits are zero."""
    if candidate == frame_bits:
        return True
    return candidate.startswith(frame_bits) and set(candidate[len(frame_bits) :]) <= {"0"}


def _stage_report(
    *,
    case_id: str,
    payload: str,
    kind: str,
    public: dict[str, Any],
    sender_frames: list[dict[str, Any]],
    frozen_hashes: dict[str, str],
    received: dict[str, Any],
    elapsed_ms: float,
) -> dict[str, Any]:
    observed_hashes = _codebook_hashes(public["posts"])
    codebook_ok = observed_hashes == frozen_hashes
    frames = list(received.get("frames") or [])
    by_comment = {str(frame.get("comment_id")): frame for frame in frames}
    retrieval_hits = 0
    classified = 0
    abstained = 0
    wrong = 0
    bits_ok = 0
    nested_parents = 0
    non_root_parents = 0
    posts_by_id = {str(post["id"]): post for post in public["posts"]}
    for sender_frame in sender_frames:
        post = posts_by_id[str(sender_frame["post_id"])]
        nested_ids = _nested_comment_ids(post)
        parent_id = sender_frame.get("parent_id")
        if parent_id:
            non_root_parents += 1
        if parent_id and str(parent_id) in nested_ids:
            nested_parents += 1
        tangents = [str(angle.get("tangent") or "") for angle in post.get("angles", [])]
        if sender_frame["tangent"] in tangents:
            retrieval_hits += 1
        observed = by_comment.get(str(sender_frame["comment_id"]), {})
        decoded = observed.get("decoded_angle_index")
        if decoded is None:
            abstained += 1
        elif decoded == sender_frame["selected_angle_index"]:
            classified += 1
        else:
            wrong += 1
        candidates = observed.get("frame_candidates") or []
        expected_bits = str(sender_frame["frame_bits"] or "")
        if (
            not observed.get("failed")
            and len(candidates) == 1
            and _recovered_bits_match(str(candidates[0]), expected_bits)
        ):
            bits_ok += 1
    recovered = received.get("payload")
    if received.get("succeeded") and recovered == payload:
        payload_status = "exact"
    elif received.get("succeeded"):
        payload_status = "silent_mismatch"
    else:
        payload_status = "detected_failure"
    capacity = selection_channel_capacity_report(public["posts"][0])
    return {
        "case_id": case_id,
        "kind": kind,
        "payload": payload,
        "payload_bytes": len(payload.encode("utf-8")),
        "frame_count": len(sender_frames),
        "comment_choices": capacity["comment_choices"],
        "tangent_choices": capacity["tangent_choices"],
        "non_power_of_two_codebook": not _is_power_of_two(int(capacity["tangent_choices"])),
        "non_power_of_two_comment_choices": not _is_power_of_two(int(capacity["comment_choices"])),
        "nested_parent_frames": nested_parents,
        "non_root_parent_frames": non_root_parents,
        "private_keys_in_receiver_input": sorted(_private_keys(public)),
        "stages": {
            "codebook_reconstruction": "exact_agreement" if codebook_ok else "mismatch",
            "retrieval": {
                "mode": "shared_frozen_codebook",
                "true_angle_in_shortlist": retrieval_hits,
                "frames": len(sender_frames),
            },
            "classification": {
                "classifier": CHANNEL_CONTRACT["classifier"],
                "correct": classified,
                "abstained": abstained,
                "wrong": wrong,
            },
            "frame_decoding": {
                "correct_parent_and_angle_bits": bits_ok,
                "frames": len(sender_frames),
            },
            "payload_recovery": payload_status,
            "receiver_error": received.get("error"),
        },
        "cost": {
            "preparation_calls": 1,
            "generation_calls": 0,
            "retry_calls": 0,
            "receiver_calls": 1,
            "tokens": 0,
            "latency_ms": round(elapsed_ms, 3),
        },
    }


def _run_case(
    *,
    case_id: str,
    payload: str,
    kind: str,
    public: dict[str, Any],
    sender_frames: list[dict[str, Any]],
    frozen_hashes: dict[str, str],
) -> dict[str, Any]:
    leaked = _private_keys(public)
    if leaked:
        raise RuntimeError(f"Receiver input contains sender-private keys: {sorted(leaked)}")
    received, elapsed_ms = _receive(public)
    return _stage_report(
        case_id=case_id,
        payload=payload,
        kind=kind,
        public=public,
        sender_frames=sender_frames,
        frozen_hashes=frozen_hashes,
        received=received,
        elapsed_ms=elapsed_ms,
    )


def build_pilot() -> dict[str, Any]:
    posts = frozen_posts()
    frozen_hashes = _codebook_hashes(posts)
    manifest = {
        "schema": "independent_recovery_pilot/v1",
        "channel_contract": CHANNEL_CONTRACT,
        "posts": posts,
        "payloads": list(CLEAN_PAYLOADS),
        "max_frames_per_post": MAX_FRAMES_PER_POST,
        "sender_user_id": SENDER_ID,
    }
    signature = _signature(manifest)
    cases: list[dict[str, Any]] = []
    artifacts: dict[str, dict[str, Any]] = {}
    encoded: dict[str, dict[str, Any]] = {}
    for payload in CLEAN_PAYLOADS:
        plan = plan_payload_frames(payload, _prepare_plain(payload), posts, MAX_FRAMES_PER_POST)
        if not plan.get("succeeded"):
            raise RuntimeError(plan.get("error") or f"Could not plan payload {payload!r}")
        materialized = _materialize(posts, plan)
        encoded[payload] = materialized
        case = _run_case(
            case_id=f"clean-{payload}",
            payload=payload,
            kind="clean",
            public=materialized["public"],
            sender_frames=materialized["sender_frames"],
            frozen_hashes=frozen_hashes,
        )
        cases.append(case)
        artifacts[f"public/clean-{payload}.json"] = materialized["public"]
        artifacts[f"sender_private/clean-{payload}.json"] = {
            "payload": payload,
            "frames": materialized["sender_frames"],
            "note": "Sender-private. The receiver call does not read this file.",
        }
    base_payload = "hi"
    base = encoded[base_payload]
    damages = {
        "damaged-text": _damage_visible_text(base["public"]),
        "damaged-parent": _damage_parent(base["public"], base["sender_frames"]),
        "damaged-order": _damage_order(base["public"]),
        "damaged-codebook": _damage_codebook(base["public"]),
    }
    for case_id, public in damages.items():
        cases.append(
            _run_case(
                case_id=case_id,
                payload=base_payload,
                kind="damaged",
                public=public,
                sender_frames=base["sender_frames"],
                frozen_hashes=frozen_hashes,
            )
        )
        artifacts[f"public/{case_id}.json"] = public
    nested_frames = sum(
        int(case["nested_parent_frames"]) for case in cases if case["kind"] == "clean"
    )
    report = {
        "schema": "independent_recovery_pilot_report/v1",
        "run_signature": signature,
        "channel_contract": CHANNEL_CONTRACT,
        "cases": cases,
        "clean_exact_recoveries": sum(
            case["stages"]["payload_recovery"] == "exact"
            for case in cases
            if case["kind"] == "clean"
        ),
        "clean_cases": sum(case["kind"] == "clean" for case in cases),
        "damaged_detected_failures": sum(
            case["stages"]["payload_recovery"] == "detected_failure"
            for case in cases
            if case["kind"] == "damaged"
        ),
        "damaged_cases": sum(case["kind"] == "damaged" for case in cases),
        "silent_mismatches": sum(
            case["stages"]["payload_recovery"] == "silent_mismatch" for case in cases
        ),
        "nested_parent_frames_clean": nested_frames,
        "llm_classification_exercised": False,
        "semantic_retrieval_exercised": False,
        "zlg_visible_text": {
            "status": "not_exercised",
            "reason": "Not requested by this offline receiver run.",
        },
        "step5": {"started": False, "reason": STEP5_BLOCKED},
        "cost_totals": {
            "receiver_calls": sum(int(case["cost"]["receiver_calls"]) for case in cases),
            "generation_calls": 0,
            "tokens": 0,
            "latency_ms": round(sum(float(case["cost"]["latency_ms"]) for case in cases), 3),
        },
    }
    return {"manifest": manifest, "report": report, "artifacts": artifacts}


def _post_json(url: str, body: dict[str, Any], timeout_s: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        parsed = json.loads(response.read().decode("utf-8"))
    if not isinstance(parsed, dict):
        raise RuntimeError(f"Expected a JSON object from {url}")
    return parsed


def probe_zlg_visible_text(
    base_url: str = "http://127.0.0.1:9000", timeout_s: float = 3
) -> dict[str, Any]:
    """One visible-text reveal when /health answers. Do not start the server."""
    root_url = base_url.rstrip("/")
    health_url = root_url + "/health"
    try:
        with urllib.request.urlopen(health_url, timeout=timeout_s) as response:
            status = response.status
            raw = response.read(4096).decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {
            "status": "not_exercised",
            "reason": f"ZLG health check failed for {health_url}: {exc}",
        }
    if status != 200:
        return {
            "status": "not_exercised",
            "reason": f"ZLG /health returned HTTP {status}",
            "health_body_prefix": raw[:240],
        }
    prompt = "Write one short sentence about coffee."
    secret = "hi"
    started = time.perf_counter()
    try:
        hidden = _post_json(
            root_url + "/hide",
            {"prompt": prompt, "secret": secret, "complete_sent": False, "max_new_tokens": 64},
            180,
        )
        revealed = _post_json(
            root_url + "/reveal",
            {
                "prompt": prompt,
                "stegotext": hidden.get("stegotext"),
                "payload_bits_len": hidden.get("payload_bits"),
            },
            180,
        )
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        RuntimeError,
        json.JSONDecodeError,
    ) as exc:
        return {
            "status": "not_exercised",
            "reason": f"ZLG /health was up, but visible-text hide/reveal failed: {exc}",
            "health_http_status": status,
        }
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    return {
        "status": "exercised",
        "recovery_channel": "visible_text",
        "token_ids_supplied": False,
        "payload_length_supplied": True,
        "decode_ok": bool(revealed.get("decode_ok")),
        "exact_secret": revealed.get("secret") == secret,
        "latency_ms": elapsed_ms,
        "health_http_status": status,
        "note": "One local probe. Not a payload-recovery advantage claim.",
    }


def write_pilot(output_dir: Path, built: dict[str, Any]) -> None:
    _write_immutable(output_dir / "manifest.json", built["manifest"])
    _write_immutable(output_dir / "report.json", built["report"])
    for relative, value in built["artifacts"].items():
        _write_immutable(output_dir / relative, value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument(
        "--probe-zlg",
        action="store_true",
        help="Check local :9000 /health and record that visible-text reveal was or was not exercised.",
    )
    args = parser.parse_args()
    built = build_pilot()
    if args.probe_zlg:
        built["report"]["zlg_visible_text"] = probe_zlg_visible_text()
        if built["report"]["zlg_visible_text"]["status"] != "exercised":
            built["report"]["step5"]["reason"] = (
                STEP5_BLOCKED + " Visible-text ZLG reveal was not exercised."
            )
    signature = built["report"]["run_signature"]
    output_dir = args.output_dir or (ROOT / "metrics" / "independent_recovery_pilots" / signature)
    write_pilot(output_dir, built)


if __name__ == "__main__":
    main()
