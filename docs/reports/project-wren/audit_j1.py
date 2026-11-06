"""Read frozen J1 artifacts; print reproducible evidence, without calling a model.

Run from the stego-side-wing root: python docs/reports/project-wren/audit_j1.py
This is an analysis attachment, not a benchmark runner or a product change.
"""

import collections
import hashlib
import json
import math
import random
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "metrics/zlg_comparison_runs/zlg_lucid_fresh_6x_20260815_independent_unique_judge/comparison_dataset"


def read(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def indexed(rows):
    result = {r["task_id"]: r for r in rows}
    assert len(result) == len(rows), "Duplicate task IDs"
    return result


def slate(text):
    # Embedded numbered text exists in a ZLG cover. Accept only sequential 1..10.
    matches = []
    for match in re.finditer(r"(?m)^(\d+)\. ", text):
        if int(match[1]) == len(matches) + 1 and len(matches) < 10:
            matches.append(match)
    assert len(matches) == 10, "Malformed slate"
    return [text[m.end():matches[i + 1].start() if i < 9 else len(text)].strip()
            for i, m in enumerate(matches)]


def rate(values):
    return {"n": len(values), "hits": sum(values), "rate": statistics.fmean(values) if values else None}


def main():
    rows = read("paired_rows.jsonl")
    judgments = indexed(read("codex_judgments/standout_judgments.jsonl"))
    tasks = indexed(read("codex_judgments/standout_tasks.jsonl"))
    keys = indexed(read("codex_judgments/standout_answer_key.jsonl"))
    assert judgments.keys() == tasks.keys() == keys.keys()
    pairs = collections.defaultdict(dict)
    source_groups = collections.defaultdict(list)
    provenance = collections.Counter()
    source_issues = []
    source_hashes = {}
    source_info = {}
    for row in rows:
        pairs[row["post_id"]][row["method"]] = {"row": row}
    for tid, j in judgments.items():
        assert not j.get("error")
        assert keys[tid]["answer"] == j["answer"]
        t = tasks[tid]
        assert (t["post_id"], t["method"], str(t["pair_id"])) == (j["post_id"], j["method"], str(j["pair_id"]))
        comments = slate(t["prompt_fields"]["numbered_comments"])
        index = j["answer"]["inserted_index"] - 1
        item = pairs[j["post_id"]][j["method"]]
        assert comments[index] == item["row"]["stegotext"].strip(), (tid, "inserted text mismatch")
        item.update(hit=j["result"]["inserted_index"] == index + 1,
                    rank=sum(len(c.split()) < len(comments[index].split()) for c in comments)
                    + (sum(len(c.split()) == len(comments[index].split()) for c in comments) + 1) / 2,
                    comments=comments, slot=index, judgment=j, task=t)
        provenance[(j.get("judge_backend"), j.get("judge_model"), j.get("reasoning_effort"))] += 1
    for post_id, arms in pairs.items():
        a, b = arms["our_method"], arms["zlg"]
        assert a["slot"] == b["slot"]
        assert [c for i, c in enumerate(a["comments"]) if i != a["slot"]] == [c for i, c in enumerate(b["comments"]) if i != b["slot"]]
        row = a["row"]
        path = Path(row["source_output_file"])
        if not path.exists():
            source_issues.append({"post_id": post_id, "issue": "source file missing"})
            continue
        raw = path.read_bytes()
        source_hashes[str(path.relative_to(ROOT))] = hashlib.sha256(raw).hexdigest()
        objects = json.loads(raw)
        if not isinstance(objects, list):
            objects = [objects]
        exact = [o for o in objects if o.get("stegoText") == row["stegotext"]]
        if len(exact) != 1:
            source_issues.append({"post_id": post_id, "issue": "no unique exact source text match", "objects": len(objects)})
            source_groups["unmatched_source_text"].append(a["hit"])
            continue
        e = exact[0].get("embedding", {})
        audit = e.get("senderAudit", {})
        validation = audit.get("candidate_validation", {})
        chain = e.get("commentEmbedding", {}).get("pickedCommentChain", [])
        info = {"parent": chain[-1].get("body", "") if chain else "",
                "angle": e.get("angleEmbedding", {}).get("selectedAngle", {}),
                "candidate_validation": validation, "encoding": audit.get("encoding", {}),
                "generation": e.get("generationMeta", {})}
        source_info[post_id] = info
        source_groups["acceptance:" + str(validation.get("acceptance_source"))].append(a["hit"])
        source_groups["prompt_style:" + str(info["encoding"].get("stego_prompt_style"))].append(a["hit"])
    cells = collections.Counter((a["our_method"]["hit"], a["zlg"]["hit"]) for a in pairs.values())
    n_discordant = cells[True, False] + cells[False, True]
    p = min(1.0, 2 * sum(math.comb(n_discordant, i) for i in range(min(cells[True, False], cells[False, True]) + 1)) / 2**n_discordant)
    deltas = [int(a["our_method"]["hit"]) - int(a["zlg"]["hit"]) for _, a in sorted(pairs.items())]
    rng = random.Random(20260919)
    bootstrap = sorted(statistics.fmean(rng.choices(deltas, k=len(deltas))) for _ in range(10000))
    middle = [a for a in pairs.values() if all(4 <= a[m]["rank"] <= 7 for m in ("our_method", "zlg"))]
    selected = []
    for cell in [(True, False), (True, True), (False, False), (False, True)]:
        pool = sorted(post for post, a in pairs.items() if (a["our_method"]["hit"], a["zlg"]["hit"]) == cell)
        selected.extend(random.Random(20260919).sample(pool, 3))
    selected = list(dict.fromkeys(selected + ["1lqc72m", "1lqu69t", "1m9vtya", "1mnnv15", "1lw4su3"]))
    samples = []
    for post in selected:
        a = pairs[post]
        samples.append({"post_id": post, "pair_id": a["our_method"]["row"]["pair_id"],
                        "title": a["our_method"]["task"]["prompt_fields"]["post_title"],
                        "our_source": source_info.get(post),
                        "arms": {m: {"text": x["row"]["stegotext"], "hit": x["hit"], "slot": x["slot"] + 1,
                                     "result": x["judgment"]["result"], "comments": x["comments"]} for m, x in a.items()}})
    names = ["paired_rows.jsonl", *["codex_judgments/standout_" + x + ".jsonl" for x in ("tasks", "judgments", "answer_key")]]
    result = {
        "date": "2026-09-19", "dataset": str(DATA.relative_to(ROOT)),
        "artifact_sha256": {n: hashlib.sha256((DATA / n).read_bytes()).hexdigest() for n in names},
        "checks": "488 unique joined tasks, embedded keys, inserted texts, shared slots and distractors verified",
        "judge_provenance": [{"backend": k[0], "model": k[1], "effort": k[2], "n": v} for k, v in provenance.items()],
        "rates": {m: rate([a[m]["hit"] for a in pairs.values()]) for m in ("our_method", "zlg")},
        "paired_cells": {str(k): v for k, v in cells.items()}, "mcnemar_exact_two_sided": p,
        "our_minus_zlg": statistics.fmean(deltas), "paired_bootstrap_95_ci": [bootstrap[249], bootstrap[9749]],
        "both_arms_middle_length_rank": {m: rate([a[m]["hit"] for a in middle]) for m in ("our_method", "zlg")},
        "acceptance_provenance": {k: rate(v) for k, v in source_groups.items()},
        "source_issues": source_issues, "source_file_sha256": source_hashes,
        "sample_rule": "Three posts per outcome cell, sorted post IDs, random.Random(20260919) independently per cell; then five declared illustrative posts",
        "samples": samples,
    }
    barb_dir = ROOT / "metrics/experiments/barb/runs/barb_campaign_500_20260808/comparison_dataset"
    barb_rows = {(str(x["pair_id"]), x["method"]): x for x in
                 map(json.loads, (barb_dir / "paired_rows.jsonl").read_text(encoding="utf-8").splitlines())}
    barb_judgments = list(map(json.loads, (barb_dir / "codex_judgments/standout_judgments.jsonl").read_text(encoding="utf-8").splitlines()))
    barb_groups = collections.defaultdict(list)
    for j in barb_judgments:
        key = str(j["pair_id"]), j["method"]
        hit = j["result"]["inserted_index"] == j["answer"]["inserted_index"]
        nonempty = bool(barb_rows[key]["stegotext"])
        barb_groups[j["method"] + ":nonempty=" + str(nonempty)].append(hit)
        if all(barb_rows[str(j["pair_id"]), m]["stegotext"] for m in ("balanced", "barb")):
            barb_groups[j["method"] + ":both_nonempty"].append(hit)
    result["historical_barb"] = {
        "dataset": str(barb_dir.relative_to(ROOT)),
        "artifact_sha256": {n: hashlib.sha256((barb_dir / n).read_bytes()).hexdigest()
                            for n in ("paired_rows.jsonl", "codex_judgments/standout_judgments.jsonl")},
        "rates": {k: rate(v) for k, v in barb_groups.items()},
        "distinct_posts": len({j["post_id"] for j in barb_judgments}),
        "warning": "Repeated posts and empty inserts; these are descriptive rates, not a fresh paired experiment.",
    }
    assert result["rates"]["our_method"]["hits"] == 126
    assert result["rates"]["zlg"]["hits"] == 69
    assert len(pairs) == 244 and len(judgments) == 488
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
