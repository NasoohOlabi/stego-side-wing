"""W2 post-hoc carrier edits: opener, structure, and length controls."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, validate_call

LENGTH_TOLERANCE_WORDS = 3
ConversationalAct = Literal[
    "statement",
    "question",
    "agreement",
    "correction",
    "joke",
    "reaction",
    "other",
]
W2Treatment = Literal["original", "opener_only", "structural", "length_only"]
OPENER_PREFIXES = (
    "honestly",
    "it feels like",
    "i feel like",
    "it felt like",
    "it looks like",
    "it's pretty clear",
    "look,",
    "look ",
    "yeah,",
    "wow,",
    "the real ",
    "at the end of the day",
    "i mean",
    "ngl ",
    "not gonna lie",
)


class WrenEdit(BaseModel):
    """One requested W2 rewrite, with an explicit infeasible flag."""

    model_config = ConfigDict(frozen=True)
    treatment: W2Treatment
    text: str
    word_count: int
    feasible: bool
    infeasible_reason: str = ""


class WrenRhetoricalLabels(BaseModel):
    """Blind W2 constructs. Labels identify a construct, not a cause."""

    emotional_opening: bool
    broad_conclusion: bool
    parent_response: bool | None = None
    supported_specificity: bool
    conversational_act: ConversationalAct
    annotator_id: str = "a1"


def word_count(text: str) -> int:
    return len(text.split())


def _sentences(text: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip()]
    return parts or [text.strip()]


def _matches_opener(text: str) -> bool:
    lowered = text.lstrip().lower()
    return any(lowered.startswith(prefix) for prefix in OPENER_PREFIXES)


def _strip_opener(text: str) -> str:
    lowered = text.lstrip().lower()
    for prefix in OPENER_PREFIXES:
        if lowered.startswith(prefix):
            rest = text.lstrip()[len(prefix) :].lstrip(" ,-")
            return rest[:1].upper() + rest[1:] if rest else text
    return text


def _to_question(text: str) -> str:
    body = text.rstrip(".!? ")
    if not body:
        return text
    if body.endswith("?"):
        return text
    return f"{body}?"


def _fit_length(text: str, target: int, tolerance: int) -> str:
    words = text.split()
    if abs(len(words) - target) <= tolerance:
        return text
    if len(words) > target + tolerance:
        return " ".join(words[: target + tolerance])
    pad = ["yeah"] * (target - len(words))
    return (text.rstrip(".!? ") + " " + " ".join(pad)).strip() + "."


@validate_call
def opener_only_edit(text: str) -> WrenEdit:
    if not _matches_opener(text):
        return WrenEdit(
            treatment="opener_only",
            text=text,
            word_count=word_count(text),
            feasible=False,
            infeasible_reason="no_emotional_opener",
        )
    edited = _strip_opener(text)
    return WrenEdit(
        treatment="opener_only",
        text=edited,
        word_count=word_count(edited),
        feasible=edited != text,
        infeasible_reason="" if edited != text else "opener_strip_noop",
    )


def _structural_rewrite(text: str) -> str:
    sentences = _sentences(text)
    if len(sentences) >= 2:
        last = sentences[-1].rstrip(".!? ")
        first = sentences[0]
        lowered = first[:1].lower() + first[1:] if first else first
        return _to_question(f"{last} — {lowered}")
    return _to_question(text)


@validate_call
def structural_edit(text: str, tolerance: int = LENGTH_TOLERANCE_WORDS) -> WrenEdit:
    target = word_count(text)
    rewritten = _fit_length(_structural_rewrite(text), target, tolerance)
    feasible = abs(word_count(rewritten) - target) <= tolerance and rewritten != text
    return WrenEdit(
        treatment="structural",
        text=rewritten,
        word_count=word_count(rewritten),
        feasible=feasible,
        infeasible_reason="" if feasible else "could_not_separate_structure_and_length",
    )


@validate_call
def length_only_edit(text: str) -> WrenEdit:
    extra = "that's the bit that stands out here"
    edited = f"{text.rstrip('.!? ')} {extra}."
    return WrenEdit(
        treatment="length_only",
        text=edited,
        word_count=word_count(edited),
        feasible=word_count(edited) > word_count(text),
        infeasible_reason="" if word_count(edited) > word_count(text) else "length_pad_failed",
    )


@validate_call
def all_w2_edits(text: str) -> list[WrenEdit]:
    original = WrenEdit(
        treatment="original",
        text=text,
        word_count=word_count(text),
        feasible=True,
    )
    return [original, opener_only_edit(text), structural_edit(text), length_only_edit(text)]


def has_emotional_opening(text: str) -> bool:
    return _matches_opener(text)


def has_broad_conclusion(text: str) -> bool:
    cues = ("the real", "at the end", "bigger picture", "what really matters", "shouldn't")
    return any(cue in text.lower() for cue in cues)


@validate_call
def heuristic_rhetorical_labels(text: str, annotator_id: str = "heuristic") -> WrenRhetoricalLabels:
    act: ConversationalAct = "question" if "?" in text else "statement"
    return WrenRhetoricalLabels(
        emotional_opening=has_emotional_opening(text),
        broad_conclusion=has_broad_conclusion(text),
        supported_specificity=bool(re.search(r"\d", text)),
        conversational_act=act,
        annotator_id=annotator_id,
    )
