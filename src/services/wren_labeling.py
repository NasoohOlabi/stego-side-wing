"""Interactive Wren packet labeling. Writes only chosen annotator jsonl files."""

from __future__ import annotations

import textwrap
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, validate_call

from infrastructure.json_logging import bind_trace_id, get_trace_id
from services.wren_experiment import dump_jsonl, load_jsonl

CONVERSATIONAL_ACTS: tuple[str, ...] = (
    "statement",
    "question",
    "agreement",
    "correction",
    "joke",
    "reaction",
    "other",
)
ALLOWED_WRITE_NAMES = frozenset({"nasouh_labels.jsonl", "annotator2_labels.jsonl"})
NEVER_WRITE_NAMES = frozenset(
    {
        "sealed_key.jsonl",
        "labels.jsonl",
        "joined.jsonl",
        "cards.jsonl",
        "items.jsonl",
        "annotator_items.jsonl",
        "adjudicated_labels.jsonl",
        "summary.json",
        "manifest.json",
    }
)
_TRUE = frozenset({"y", "yes", "true", "t", "1"})
_FALSE = frozenset({"n", "no", "false", "f", "0"})
_SKIP = frozenset({"s", "skip"})
_QUIT = frozenset({"q", "quit"})
PACKET_ALIASES = {
    "parent_fit": "parent_fit",
    "parent_fit_audit": "parent_fit",
    "w3": "parent_fit",
    "rhetorical": "rhetorical",
    "rhetorical_audit": "rhetorical",
    "w1": "rhetorical",
    "w2": "w2",
    "w2_annotation": "w2",
    "w4": "w4",
    "w4_annotation": "w4",
}


class WrenLabelWriteError(ValueError):
    """Refuses writes to sealed keys, a1 labels, or any non-annotator file."""


class WrenLabelSchemaError(ValueError):
    """Refuses answers that do not match the packet label schema."""


class LabelField(BaseModel):
    """One label column on a packet row."""

    model_config = ConfigDict(frozen=True)
    name: str
    kind: Literal["bool", "enum"]
    choices: tuple[str, ...] = ()

    def hint(self) -> str:
        if self.kind == "bool":
            return "y/n"
        return "/".join(self.choices)


class FieldPrompt(BaseModel):
    """Parsed keypress for one label field."""

    model_config = ConfigDict(frozen=True)
    action: Literal["value", "skip", "quit", "invalid"]
    value: bool | str | None = None


class PacketSpec(BaseModel):
    """One annotation packet the CLI may label without opening sealed keys."""

    model_config = ConfigDict(frozen=True)
    name: str
    relative_dir: str
    items_file: str
    id_field: str
    fields: tuple[LabelField, ...]
    display: tuple[tuple[str, str], ...]
    annotators: dict[str, str]
    overlap_note: tuple[tuple[str, str], ...] = Field(default_factory=tuple)

    def label_file_for(self, annotator: str) -> str:
        filename = self.annotators.get(annotator)
        if filename is None:
            raise WrenLabelWriteError(f"packet {self.name} does not write annotator {annotator}")
        return filename


def _bool_fields(*names: str) -> tuple[LabelField, ...]:
    return tuple(LabelField(name=name, kind="bool") for name in names)


def _rhetorical_fields() -> tuple[LabelField, ...]:
    return (
        *_bool_fields(
            "emotional_opening",
            "broad_conclusion",
            "parent_response",
            "supported_specificity",
        ),
        LabelField(name="conversational_act", kind="enum", choices=CONVERSATIONAL_ACTS),
    )


def _carrier_display() -> tuple[tuple[str, str], ...]:
    return (
        ("post_title", "POST TITLE"),
        ("parent_body", "PARENT"),
        ("comment_text", "COMMENT"),
    )


def _parent_fit_spec() -> PacketSpec:
    return PacketSpec(
        name="parent_fit",
        relative_dir="docs/reports/project-wren/parent_fit_audit",
        items_file="cards.jsonl",
        id_field="audit_id",
        fields=_bool_fields("post_relevant", "parent_relevant", "ordinary_reply_expressible"),
        display=(
            ("title", "POST TITLE"),
            ("post_body", "POST"),
            ("parent", "PARENT"),
            ("subject", "ANGLE SUBJECT"),
            ("relation", "ANGLE RELATION"),
            ("cue", "ANGLE CUE"),
            ("tangent", "ANGLE TANGENT"),
        ),
        annotators={"nasouh": "nasouh_labels.jsonl"},
        overlap_note=(("lex_post", "post"), ("lex_parent", "parent")),
    )


def _carrier_spec(name: str, relative_dir: str, annotators: dict[str, str]) -> PacketSpec:
    return PacketSpec(
        name=name,
        relative_dir=relative_dir,
        items_file="items.jsonl",
        id_field="item_id",
        fields=_rhetorical_fields(),
        display=_carrier_display(),
        annotators=annotators,
    )


def packet_catalog() -> dict[str, PacketSpec]:
    nasouh = {"nasouh": "nasouh_labels.jsonl"}
    w2 = {"nasouh": "nasouh_labels.jsonl", "annotator2": "annotator2_labels.jsonl"}
    return {
        "parent_fit": _parent_fit_spec(),
        "rhetorical": _carrier_spec(
            "rhetorical", "docs/reports/project-wren/rhetorical_audit", nasouh
        ),
        "w2": _carrier_spec("w2", "docs/reports/project-wren/w2_annotation", w2),
        "w4": _carrier_spec("w4", "docs/reports/project-wren/w4_annotation", nasouh),
    }


@validate_call
def resolve_packet(name: str) -> PacketSpec:
    key = PACKET_ALIASES.get(name.strip().lower())
    catalog = packet_catalog()
    if key is None or key not in catalog:
        allowed = ", ".join(sorted(set(PACKET_ALIASES)))
        raise WrenLabelSchemaError(f"unknown packet {name!r}; use one of: {allowed}")
    return catalog[key]


@validate_call
def assert_writable_label_path(path: Path) -> Path:
    name = path.name
    if name in NEVER_WRITE_NAMES or name not in ALLOWED_WRITE_NAMES:
        raise WrenLabelWriteError(f"refusing to write {name}; allowed {sorted(ALLOWED_WRITE_NAMES)}")
    return path


@validate_call
def resolve_label_path(spec: PacketSpec, annotator: str, packet_dir: Path) -> Path:
    return assert_writable_label_path(packet_dir / spec.label_file_for(annotator))


def is_complete(row: Mapping[str, Any], fields: Sequence[LabelField]) -> bool:
    return all(row.get(field.name) is not None for field in fields)


def empty_label_row(
    item_id: str, id_field: str, fields: Sequence[LabelField], annotator_id: str
) -> dict[str, Any]:
    row: dict[str, Any] = {id_field: item_id}
    for field in fields:
        row[field.name] = None
    row["annotator_id"] = annotator_id
    row["blind"] = True
    return row


def labels_in_item_order(
    items: Sequence[Mapping[str, Any]],
    labels: Sequence[Mapping[str, Any]],
    id_field: str,
    fields: Sequence[LabelField],
    annotator_id: str,
) -> list[dict[str, Any]]:
    by_id = {str(row[id_field]): dict(row) for row in labels if row.get(id_field) is not None}
    ordered: list[dict[str, Any]] = []
    for item in items:
        key = str(item[id_field])
        ordered.append(by_id.get(key) or empty_label_row(key, id_field, fields, annotator_id))
    return ordered


def _unique_enum(token: str, choices: Sequence[str]) -> str | None:
    lowered = token.lower()
    exact = [choice for choice in choices if choice == lowered]
    if exact:
        return exact[0]
    if len(lowered) < 2:
        return None
    hits = [choice for choice in choices if choice.startswith(lowered)]
    return hits[0] if len(hits) == 1 else None


def parse_field_input(raw: str, field: LabelField) -> FieldPrompt:
    token = raw.strip().lower()
    if token in _QUIT:
        return FieldPrompt(action="quit")
    if token in _SKIP:
        return FieldPrompt(action="skip")
    if field.kind == "bool":
        if token in _TRUE:
            return FieldPrompt(action="value", value=True)
        if token in _FALSE:
            return FieldPrompt(action="value", value=False)
        return FieldPrompt(action="invalid")
    matched = _unique_enum(token, field.choices)
    if matched is None:
        return FieldPrompt(action="invalid")
    return FieldPrompt(action="value", value=matched)


@validate_call
def apply_answers(row: dict[str, Any], answers: dict[str, bool | str]) -> dict[str, Any]:
    updated = dict(row)
    for key, value in answers.items():
        if key not in updated:
            raise WrenLabelSchemaError(f"refusing unknown label field: {key}")
        updated[key] = value
    return updated


@validate_call
def save_labels(path: Path, rows: list[dict[str, Any]]) -> None:
    assert_writable_label_path(path)
    path.write_text(dump_jsonl(rows), encoding="utf-8")


def _block(heading: str, text: Any, width: int = 88) -> str:
    raw = str(text or "").strip() or "(empty)"
    wrapped = [_wrap_line(line, width) for line in raw.splitlines()] or [_wrap_line(raw, width)]
    return f"{heading}\n" + "\n".join(wrapped) + "\n"


def _wrap_line(line: str, width: int) -> str:
    return textwrap.fill(line, width=width) if line else ""


def format_item(item: Mapping[str, Any], spec: PacketSpec, index: int, total: int) -> str:
    item_id = str(item.get(spec.id_field) or "")
    chunks = [f"=== {spec.name} {index + 1}/{total}  ({spec.id_field}={item_id}) ===\n"]
    for key, heading in spec.display:
        chunks.append(_block(heading, item.get(key)))
    if spec.overlap_note:
        bits = [f"{label}={item.get(key)}" for key, label in spec.overlap_note]
        chunks.append("Lexical overlap (not a label): " + " ".join(bits) + "\n")
    chunks.append("Keys: y/n (or enum), s skip item, q quit. Sealed key is not shown.\n")
    return "\n".join(chunks)


class WrenLabelingSession:
    """Drives one-item-at-a-time labeling and persists only the chosen annotator jsonl."""

    def __init__(
        self,
        spec: PacketSpec,
        packet_dir: Path,
        annotator: str,
        *,
        read_line: Callable[[str], str],
        write: Callable[[str], None],
    ) -> None:
        trace_id = get_trace_id() or str(uuid4())
        if get_trace_id() is None:
            bind_trace_id(trace_id)
        self._log = logger.bind(component="WrenLabelingSession", trace_id=trace_id)
        self._spec = spec
        self._annotator = annotator
        self._read_line = read_line
        self._write = write
        self._items_path = packet_dir / spec.items_file
        self._labels_path = resolve_label_path(spec, annotator, packet_dir)

    def run(self) -> int:
        items = load_jsonl(self._items_path)
        if not items:
            self._write("No items found.\n")
            return 1
        labels = labels_in_item_order(
            items,
            load_jsonl(self._labels_path),
            self._spec.id_field,
            self._spec.fields,
            self._annotator,
        )
        remaining = sum(1 for row in labels if not is_complete(row, self._spec.fields))
        self._log.bind(packet=self._spec.name, remaining=remaining).info("labeling_start")
        return self._label_pending(items, labels)

    def _label_pending(self, items: list[dict[str, Any]], labels: list[dict[str, Any]]) -> int:
        for index, label in enumerate(labels):
            if is_complete(label, self._spec.fields):
                continue
            action, answers = self._collect_item(items[index], index, len(items))
            if action == "quit":
                return 0
            if action == "skip":
                item_id = str(items[index][self._spec.id_field])
                self._log.bind(item_id=item_id).debug("label_skipped")
                continue
            labels[index] = apply_answers(label, answers)
            save_labels(self._labels_path, labels)
            item_id = str(items[index][self._spec.id_field])
            self._log.bind(item_id=item_id).info("label_saved")
        self._write("No unlabeled items remaining.\n")
        return 0

    def _collect_item(
        self, item: Mapping[str, Any], index: int, total: int
    ) -> tuple[str, dict[str, bool | str]]:
        self._write(format_item(item, self._spec, index, total))
        answers: dict[str, bool | str] = {}
        for field in self._spec.fields:
            parsed = self._prompt_field(field)
            if parsed.action in {"quit", "skip"}:
                return parsed.action, {}
            answers[field.name] = parsed.value if parsed.value is not None else False
        return "save", answers

    def _prompt_field(self, field: LabelField) -> FieldPrompt:
        while True:
            try:
                raw = self._read_line(f"{field.name} [{field.hint()}]: ")
            except EOFError:
                return FieldPrompt(action="quit")
            parsed = parse_field_input(raw, field)
            if parsed.action != "invalid":
                return parsed
            self._write(f"  expected {field.hint()} (or s skip / q quit)\n")
