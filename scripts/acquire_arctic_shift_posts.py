#!/usr/bin/env python3
"""Freeze a Reddit post/comment sample from the Arctic Shift search API."""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from datetime import UTC, date, datetime, time as day_time, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

API_ROOT = "https://arctic-shift.photon-reddit.com/api/"


def _get(endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
    response: requests.Response | None = None
    for attempt in range(3):
        response = requests.get(
            urljoin(API_ROOT, endpoint),
            params={**params, "meta-app": "stego-recovery-pilot"},
            headers={"User-Agent": "stego-research-recovery-pilot/1.0"},
            timeout=45,
        )
        if response.status_code not in {429, 500, 502, 503, 504} or attempt == 2:
            break
        time.sleep(1.0 * (attempt + 1))
    assert response is not None
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("error"):
        raise RuntimeError(f"Arctic Shift {endpoint}: {payload.get('error', 'invalid response')}")
    return payload


def _search_posts(day: date, subreddit: str) -> list[dict[str, Any]]:
    start = int(datetime.combine(day, day_time.min, UTC).timestamp())
    end = int(datetime.combine(day + timedelta(days=1), day_time.min, UTC).timestamp())
    payload = _get(
        "posts/search",
        {
            "subreddit": subreddit,
            "after": start,
            "before": end,
            "limit": 100,
            "sort": "desc",
        },
    )
    return [row for row in payload.get("data", []) if isinstance(row, dict)]


def _eligible(post: dict[str, Any], *, min_comments: int, max_comments: int) -> bool:
    return bool(
        post.get("id")
        and str(post.get("title") or "").strip()
        and str(post.get("selftext") or "").strip() not in {"[deleted]", "[removed]"}
        and not post.get("over_18")
        and not post.get("spoiler")
        and not post.get("locked")
        and min_comments <= int(post.get("num_comments") or 0) <= max_comments
        and int(post.get("score") or post.get("ups") or 0) >= 3
    )


def _comment_tree(
    rows: list[dict[str, Any]], post_id: str
) -> tuple[list[dict[str, Any]], int, int]:
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        comment_id = str(row.get("id") or "")
        body = str(row.get("body") or "").strip()
        if not comment_id or not body or body in {"[deleted]", "[removed]"}:
            continue
        by_id[comment_id] = {
            "id": comment_id,
            "name": f"t1_{comment_id}",
            "parent_id": str(row.get("parent_id") or ""),
            "body": body,
            "score": int(row.get("score") or 0),
            "created_utc": int(row.get("created_utc") or row.get("created") or 0),
            "replies": [],
        }

    roots: list[dict[str, Any]] = []
    unresolved = 0
    for comment in by_id.values():
        parent_id = comment.pop("parent_id")
        if parent_id == f"t3_{post_id}":
            roots.append(comment)
        elif parent_id.startswith("t1_") and parent_id[3:] in by_id:
            by_id[parent_id[3:]]["replies"].append(comment)
        else:
            unresolved += 1

    def sort_tree(nodes: list[dict[str, Any]]) -> None:
        nodes.sort(key=lambda node: (node["created_utc"], node["id"]))
        for node in nodes:
            sort_tree(node["replies"])

    sort_tree(roots)
    return roots, len(by_id), unresolved


def _freeze_post(
    post: dict[str, Any], *, min_comments: int, delay: float
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    post_id = str(post["id"])
    try:
        payload = _get(
            "comments/search",
            {"link_id": f"t3_{post_id}", "limit": 100, "sort": "desc"},
        )
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in {404, 422}:
            return None, {
                "post_id": post_id,
                "status": "archive_rejected_thread",
                "status_code": exc.response.status_code,
            }
        raise
    roots, available, unresolved = _comment_tree(
        [row for row in payload.get("data", []) if isinstance(row, dict)], post_id
    )
    if delay:
        time.sleep(delay)
    if available < min_comments or not roots:
        return None, {"post_id": post_id, "status": "insufficient_archived_comments", "available": available}
    frozen = {
        "id": post_id,
        "name": f"t3_{post_id}",
        "title": str(post.get("title") or "").strip(),
        "selftext": str(post.get("selftext") or "").strip(),
        "subreddit": str(post.get("subreddit") or ""),
        "created_utc": int(post.get("created_utc") or post.get("created") or 0),
        "score": int(post.get("score") or post.get("ups") or 0),
        "num_comments": int(post.get("num_comments") or 0),
        "permalink": str(post.get("permalink") or ""),
        "url": str(post.get("url") or ""),
        "comments": roots,
    }
    return frozen, {
        "post_id": post_id,
        "status": "frozen",
        "subreddit": frozen["subreddit"],
        "created_utc": frozen["created_utc"],
        "reported_comment_count": frozen["num_comments"],
        "archived_comment_count": available,
        "unresolved_parent_count": unresolved,
        "top_level_comment_count": len(roots),
        "nested_reply_count": available - len(roots),
    }


def _round_robin(
    buckets: dict[tuple[str, str], list[dict[str, Any]]], limit: int
) -> list[dict[str, Any]]:
    keys = sorted(buckets)
    selected: list[dict[str, Any]] = []
    depth = 0
    while len(selected) < limit:
        added = False
        for key in keys:
            if depth < len(buckets[key]):
                selected.append(buckets[key][depth])
                added = True
                if len(selected) == limit:
                    break
        if not added:
            break
        depth += 1
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", required=True, help="Inclusive UTC date, YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="Exclusive UTC date, YYYY-MM-DD")
    parser.add_argument("--subreddits", nargs="+", default=["AskReddit", "NoStupidQuestions"])
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--min-comments", type=int, default=20)
    parser.add_argument("--max-comments", type=int, default=90)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--request-delay-sec", type=float, default=0.1)
    args = parser.parse_args()

    start = date.fromisoformat(args.start_date)
    end = date.fromisoformat(args.end_date)
    if end <= start or args.count < 1:
        parser.error("end-date must follow start-date and count must be positive")

    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    seen: set[str] = set()
    day = end - timedelta(days=1)
    candidate_target = args.count + max(20, args.count // 5)
    while day >= start and sum(map(len, buckets.values())) < candidate_target:
        for subreddit in args.subreddits:
            rows = _search_posts(day, subreddit)
            key = (day.isoformat(), subreddit)
            eligible = [
                row
                for row in rows
                if _eligible(row, min_comments=args.min_comments, max_comments=args.max_comments)
                and str(row["id"]) not in seen
            ]
            eligible.sort(
                key=lambda row: (
                    -int(row.get("score") or row.get("ups") or 0),
                    -int(row.get("num_comments") or 0),
                    str(row["id"]),
                )
            )
            buckets[key] = eligible
            seen.update(str(row["id"]) for row in eligible)
            if args.request_delay_sec:
                time.sleep(args.request_delay_sec)
        day -= timedelta(days=1)

    candidates = _round_robin(buckets, candidate_target)
    if len(candidates) < args.count:
        raise SystemExit(
            f"Only {len(candidates)} eligible posts found; widen the date range or reduce the count."
        )

    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    selection: list[dict[str, Any]] = []
    frozen_ids: list[str] = []
    for index, post in enumerate(candidates, start=1):
        if len(frozen_ids) >= args.count:
            break
        frozen, record = _freeze_post(
            post, min_comments=args.min_comments, delay=args.request_delay_sec
        )
        selection.append(record)
        if frozen is None:
            continue
        post_id = frozen["id"]
        (output / f"{post_id}.json").write_text(
            json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        frozen_ids.append(post_id)
        print(f"[{index}/{len(candidates)}] frozen {post_id} ({record['archived_comment_count']} comments)", flush=True)

    (output / "selection.json").write_text(
        json.dumps(
            {
                "source": "Arctic Shift search API",
                "source_url": "https://arctic-shift.photon-reddit.com/search",
                "retrieved_at_utc": datetime.now(UTC).isoformat(),
                "start_date_inclusive_utc": start.isoformat(),
                "end_date_exclusive_utc": end.isoformat(),
                "subreddits": args.subreddits,
                "requested_count": args.count,
                "frozen_count": len(frozen_ids),
                "frozen_post_ids": frozen_ids,
                "selection_records": selection,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Frozen {len(frozen_ids)}/{args.count} posts in {output}")
    return 0 if len(frozen_ids) == args.count else 2


if __name__ == "__main__":
    raise SystemExit(main())
