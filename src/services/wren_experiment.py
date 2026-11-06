"""WREN measurement record: content-addressed tasks, slate checks, stealth accounting."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, validate_call

from workflows.utils.protocol_utils import stable_hash, stable_json_dumps

WREN_PROTOCOL_VERSION = "wren-j1-v2"
LEGACY_PROTOCOL_VERSION = "codex-judge-v1"
J1_CANDIDATE_COUNT = 10
STANDALONE_J4_KEY_DISALLOWED = (
    "Do not join new WREN data using a standalone J4 answer-key file when it "
    "disagrees with embedded judgment answers."
)


class WrenImmutabilityError(ValueError):
    """Refuses to overwrite a locked experiment artifact with different bytes."""


class WrenSlateError(ValueError):
    """J1 slate failed an explicit boundary or pairing check."""


class WrenAttributionKeyError(ValueError):
    """Standalone J4 keys disagree with embedded answers and must not be reused."""


class CarrierOutcome(StrEnum):
    EMPTY_OUTPUT = "empty_output"
    GENERATION_FAILURE = "generation_failure"
    MALFORMED_OUTPUT = "malformed_output"
    RECEIVER_FAILURE = "receiver_failure"
    JUDGE_FAILURE = "judge_failure"
    SUCCESSFUL_CARRIER = "successful_carrier"


J1_UNDEFINED = frozenset({CarrierOutcome.EMPTY_OUTPUT, CarrierOutcome.GENERATION_FAILURE})


class WrenTaskIdentity(BaseModel):
    """Fields that uniquely identify one isolated judge task."""

    model_config = ConfigDict(frozen=True)
    protocol_version: str
    metric: str
    pair_id: str
    method: str
    rendered_prompt_sha256: str
    template_sha256: str
    schema_sha256: str
    judge_backend: str
    resolved_judge_model: str
    reasoning_effort: str
    slate_seed: str
    repeat_id: str
    slate_fingerprint: str = ""


class WrenCandidate(BaseModel):
    """One numbered slate entry with explicit 1-based index boundaries."""

    index: int = Field(ge=1)
    text: str


class WrenAttempt(BaseModel):
    """One generation or judgment attempt kept in reliability accounting."""

    outcome: CarrierOutcome
    detected: bool | None = None
    arm: str = ""


class DetectionReport(BaseModel):
    """J1 detection that cannot improve by counting empty carriers as misses."""

    reliability_n: int
    j1_undefined_n: int
    j1_scored_n: int
    detections: int
    detection_rate: float | None
    malformed_emitted_n: int
    empty_n: int
    judge_failure_n: int
    receiver_failure_n: int
    generation_failure_n: int


class JudgeBudget(BaseModel):
    """Hard cap on isolated judge calls for a WREN experiment."""

    max_tasks: int = Field(ge=0)
    reserved_for_canary: int = Field(default=0, ge=0)


class WrenExperimentSpec(BaseModel):
    """Immutable experiment identity written once into the run directory."""

    protocol_version: str = WREN_PROTOCOL_VERSION
    metric: str = "standout"
    repeat_id: str = "r0"
    resolved_judge_model: str = ""
    judge_backend: str = "codex"
    reasoning_effort: str = "high"


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def slate_fingerprint(texts: Sequence[str]) -> str:
    return stable_hash(list(texts))


@validate_call
def historical_v1_task_id(
    metric: str,
    pair_id: str,
    method: str,
    prompt_hash: str,
    schema_hash: str,
    backend: str,
    model: str,
    reasoning_effort: str,
) -> str:
    """Frozen pre-WREN identity; omits rendered text, slate seed, and repeat ID."""
    identity = (
        f"{metric}:{pair_id}:{method}:{prompt_hash}:"
        f"{schema_hash}:{backend}:{model}:{reasoning_effort}"
    )
    return sha256_text(identity)


@validate_call
def wren_task_id(identity: WrenTaskIdentity) -> str:
    return sha256_text(stable_json_dumps(identity.model_dump(mode="json")))


def identity_task_id(
    identity: WrenTaskIdentity,
) -> str:
    if identity.protocol_version == LEGACY_PROTOCOL_VERSION:
        return historical_v1_task_id(
            identity.metric,
            identity.pair_id,
            identity.method,
            identity.template_sha256,
            identity.schema_sha256,
            identity.judge_backend,
            identity.resolved_judge_model,
            identity.reasoning_effort,
        )
    return wren_task_id(identity)


def parse_numbered_slate(text: str, count: int = J1_CANDIDATE_COUNT) -> list[str]:
    matches: list[re.Match[str]] = []
    for match in re.finditer(r"(?m)^(\d+)\. ", text):
        if int(match[1]) == len(matches) + 1 and len(matches) < count:
            matches.append(match)
    if len(matches) != count:
        raise WrenSlateError(f"expected {count} numbered candidates, found {len(matches)}")
    ends = [matches[i + 1].start() if i + 1 < count else len(text) for i in range(count)]
    return [text[match.end() : end].strip() for match, end in zip(matches, ends, strict=True)]


def structured_candidates(numbered_comments: str) -> list[WrenCandidate]:
    texts = parse_numbered_slate(numbered_comments)
    return [WrenCandidate(index=index, text=text) for index, text in enumerate(texts, 1)]


def _duplicate_texts(texts: Sequence[str]) -> set[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for text in texts:
        if text in seen:
            duplicates.add(text)
        seen.add(text)
    return duplicates


@validate_call
def validate_j1_slate(
    candidates: Sequence[WrenCandidate],
    inserted_index: int,
    inserted_text: str,
) -> None:
    if len(candidates) != J1_CANDIDATE_COUNT:
        raise WrenSlateError(f"J1 requires {J1_CANDIDATE_COUNT} candidates")
    indexes = [item.index for item in candidates]
    if indexes != list(range(1, J1_CANDIDATE_COUNT + 1)):
        raise WrenSlateError("candidate indexes must be 1..10 with explicit boundaries")
    if not 1 <= inserted_index <= J1_CANDIDATE_COUNT:
        raise WrenSlateError("inserted_index out of range")
    actual = candidates[inserted_index - 1].text
    if actual != inserted_text.strip():
        raise WrenSlateError("inserted text does not match the carrier")
    if _duplicate_texts([item.text for item in candidates]):
        raise WrenSlateError("duplicate human/insert text is not allowed")


def _pair_key(task: dict[str, Any]) -> tuple[str, str]:
    return str(task.get("pair_id")), str(task.get("repeat_id") or "r0")


def _slot_and_distractors(task: dict[str, Any]) -> tuple[int, list[str]]:
    candidates = structured_candidates(str(task["prompt_fields"]["numbered_comments"]))
    slot = int((task.get("answer") or {})["inserted_index"])
    others = [item.text for item in candidates if item.index != slot]
    return slot, others


@validate_call
def validate_paired_distractor_parity(tasks: list[dict[str, Any]]) -> None:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for task in tasks:
        if task.get("metric") != "standout":
            continue
        grouped.setdefault(_pair_key(task), []).append(task)
    for pair_tasks in grouped.values():
        _assert_shared_distractors(pair_tasks)


def _assert_shared_distractors(pair_tasks: list[dict[str, Any]]) -> None:
    if len(pair_tasks) < 2:
        return
    first_slot, first_rest = _slot_and_distractors(pair_tasks[0])
    for task in pair_tasks[1:]:
        slot, rest = _slot_and_distractors(task)
        if slot != first_slot or rest != first_rest:
            raise WrenSlateError("paired arms must share distractors and insertion slot")


@validate_call
def classify_attempt(
    generated_text: str | None,
    generation_error: str | None = None,
    malformed: bool = False,
    receiver_ok: bool | None = None,
    judge_error: str | None = None,
) -> CarrierOutcome:
    if generation_error:
        return CarrierOutcome.GENERATION_FAILURE
    if generated_text is None or not str(generated_text).strip():
        return CarrierOutcome.EMPTY_OUTPUT
    if malformed:
        return CarrierOutcome.MALFORMED_OUTPUT
    if receiver_ok is False:
        return CarrierOutcome.RECEIVER_FAILURE
    if judge_error:
        return CarrierOutcome.JUDGE_FAILURE
    return CarrierOutcome.SUCCESSFUL_CARRIER


def _count(attempts: Sequence[WrenAttempt], outcome: CarrierOutcome) -> int:
    return sum(item.outcome == outcome for item in attempts)


@validate_call
def detection_report(attempts: list[WrenAttempt]) -> DetectionReport:
    scored = [item for item in attempts if item.outcome == CarrierOutcome.SUCCESSFUL_CARRIER]
    detections = sum(bool(item.detected) for item in scored)
    scored_n = len(scored)
    return DetectionReport(
        reliability_n=len(attempts),
        j1_undefined_n=sum(item.outcome in J1_UNDEFINED for item in attempts),
        j1_scored_n=scored_n,
        detections=detections,
        detection_rate=(detections / scored_n) if scored_n else None,
        malformed_emitted_n=_count(attempts, CarrierOutcome.MALFORMED_OUTPUT),
        empty_n=_count(attempts, CarrierOutcome.EMPTY_OUTPUT),
        judge_failure_n=_count(attempts, CarrierOutcome.JUDGE_FAILURE),
        receiver_failure_n=_count(attempts, CarrierOutcome.RECEIVER_FAILURE),
        generation_failure_n=_count(attempts, CarrierOutcome.GENERATION_FAILURE),
    )


def floor_log2(choice_count: int) -> int:
    return int(math.log2(choice_count)) if choice_count > 1 else 0


def write_immutable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") != text:
        raise WrenImmutabilityError(f"refusing to mutate locked artifact: {path}")
    if not path.exists():
        path.write_text(text, encoding="utf-8")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def dump_jsonl(rows: Iterable[dict[str, Any]]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def completed_task_ids(judgments: Sequence[dict[str, Any]]) -> set[str]:
    return {
        str(row["task_id"])
        for row in judgments
        if row.get("task_id") and row.get("error") is None
    }


def pending_tasks(
    tasks: Sequence[dict[str, Any]], completed: set[str]
) -> list[dict[str, Any]]:
    return [task for task in tasks if str(task.get("task_id")) not in completed]


def remaining_budget(budget: JudgeBudget, scheduled: int) -> int:
    usable = max(0, budget.max_tasks - budget.reserved_for_canary)
    return max(0, usable - scheduled)


HIDDEN_TASK_FIELDS = {"answer", "carrier_text"}


def has_j1_carrier(task: dict[str, Any]) -> bool:
    return bool(str(task.get("carrier_text") or "").strip())


def public_task(task: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in task.items() if key not in HIDDEN_TASK_FIELDS}


def private_answer(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": task["task_id"],
        "answer": task["answer"],
        "inserted_text": _inserted_text(task),
    }


def _inserted_text(task: dict[str, Any]) -> str:
    index = int((task.get("answer") or {}).get("inserted_index") or 0)
    candidates = task.get("candidates") or []
    if 1 <= index <= len(candidates):
        return str(candidates[index - 1].get("text") or "")
    return ""


@validate_call
def assert_attribution_keys_agree(
    judgments: list[dict[str, Any]], standalone_keys: list[dict[str, Any]]
) -> None:
    by_id = {str(row["task_id"]): row.get("answer") for row in standalone_keys}
    disagreements = [
        str(row.get("task_id"))
        for row in judgments
        if str(row.get("task_id")) in by_id and row.get("answer") != by_id[str(row.get("task_id"))]
    ]
    if disagreements:
        raise WrenAttributionKeyError(STANDALONE_J4_KEY_DISALLOWED)


def experiment_dir(root: Path, experiment_id: str) -> Path:
    return root / "metrics" / "experiments" / "wren" / experiment_id


def experiment_id_for(spec: WrenExperimentSpec) -> str:
    return stable_hash(spec.model_dump(mode="json"))[:16]


def lock_experiment(directory: Path, spec: WrenExperimentSpec) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    payload = spec.model_dump(mode="json")
    write_immutable(directory / "manifest.json", json.dumps(payload, indent=2) + "\n")
    return directory


ProtocolName = Literal[
    "j1-standout-v1",
    "j1-parent-aware-v1",
    "j1-unconstrained-authorship-v1",
    "pointwise-hvg-v1",
]


def attach_parent_to_every_candidate(
    candidates: Sequence[WrenCandidate], parents: Sequence[str]
) -> list[dict[str, str]]:
    if len(candidates) != len(parents):
        raise WrenSlateError("parent-aware protocol requires a parent for every candidate")
    if any(not parent.strip() for parent in parents):
        raise WrenSlateError("parent-aware protocol cannot leave any candidate without ancestry")
    return [
        {"index": str(item.index), "text": item.text, "parent": parent}
        for item, parent in zip(candidates, parents, strict=True)
    ]
