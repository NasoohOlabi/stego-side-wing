#!/usr/bin/env python3
"""Generate frozen angle codebooks from Arctic Shift post/comment snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from workflows.pipelines.gen_angles import GenAnglesPipeline  # noqa: E402


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--post-ids", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    input_dir = Path(args.input_dir).resolve()
    post_ids_path = Path(args.post_ids).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    post_ids = [line.strip() for line in post_ids_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not post_ids or len(post_ids) != len(set(post_ids)):
        raise ValueError("post-ids must contain unique, non-empty IDs")

    pipeline = GenAnglesPipeline()
    records: list[dict[str, Any]] = []
    for index, post_id in enumerate(post_ids, start=1):
        source_path = input_dir / f"{post_id}.json"
        output_path = output_dir / f"{post_id}.json"
        started = time.perf_counter()
        try:
            post = _read_json(source_path)
            if str(post.get("id") or "") != post_id:
                raise ValueError(f"Source post ID does not match filename: {post_id}")
            processed = pipeline.preview_post(post, allow_fallback=False)["post"]
            angles = processed.get("angles")
            if not isinstance(angles, list) or len(angles) < 2:
                raise RuntimeError("Generated codebook has fewer than two angles")
            content = (json.dumps(processed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            if output_path.exists() and output_path.read_bytes() != content:
                raise FileExistsError(f"Refusing to overwrite frozen angle artifact: {output_path}")
            if not output_path.exists():
                output_path.write_bytes(content)
            report = processed.get("angle_artifact") or {}
            records.append(
                {
                    "post_id": post_id,
                    "status": "prepared",
                    "source_sha256": _sha256(source_path),
                    "angle_sha256": hashlib.sha256(content).hexdigest(),
                    "angle_count": len(angles),
                    "generation_mode": report.get("generation_mode"),
                    "reported_model": report.get("model"),
                    "provider": report.get("provider"),
                    "input_hash": report.get("input_hash"),
                    "elapsed_ms": round((time.perf_counter() - started) * 1000),
                }
            )
            print(f"[{index}/{len(post_ids)}] prepared {post_id}: {len(angles)} angles", flush=True)
        except Exception as exc:
            records.append(
                {
                    "post_id": post_id,
                    "status": "failed",
                    "source_sha256": _sha256(source_path) if source_path.exists() else None,
                    "error": f"{type(exc).__name__}: {exc}",
                    "elapsed_ms": round((time.perf_counter() - started) * 1000),
                }
            )
            print(f"[{index}/{len(post_ids)}] failed {post_id}: {type(exc).__name__}: {exc}", flush=True)

    summary = {
        "schema_version": 1,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "codebook_source": "frozen original post and archived public comments only",
        "angle_generation_mode": "extractive_zero_kld",
        "model_requested_by_user": "prism-ml/bonsai-27b",
        "post_ids_sha256": hashlib.sha256("\n".join(post_ids).encode()).hexdigest(),
        "requested_posts": len(post_ids),
        "prepared_posts": sum(row["status"] == "prepared" for row in records),
        "failed_posts": [row for row in records if row["status"] == "failed"],
        "records": records,
    }
    summary_path = output_dir / "angle_preparation.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared {summary['prepared_posts']}/{len(post_ids)} angle artifacts in {output_dir}")
    return 0 if summary["prepared_posts"] == len(post_ids) else 2


if __name__ == "__main__":
    raise SystemExit(main())
