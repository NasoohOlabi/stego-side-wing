# W2 dual-annotator sheet (Nasouh + second annotator)

Blind labels on original carriers **and** human controls. Treatment, method, and J1 are in `sealed_key.jsonl` — keep it closed. Heuristic labels in `docs/reports/project-wren/w2_edits.jsonl` are **not** answers.

Plan: two independent annotators on at least 60 texts, including human controls; adjudicate disagreements later. Do not fill the other annotator's file.

## Use
1. Read `items.jsonl`.
2. Nasouh writes `nasouh_labels.jsonl` only.
3. Second annotator writes `annotator2_labels.jsonl` only.
4. After both files are complete, a third pass adjudicates disagreements into `adjudicated_labels.jsonl` (leave that file empty for now).

## Labels
Same constructs as the G0–G3 rhetorical sheet: `emotional_opening`, `broad_conclusion`, `parent_response`, `supported_specificity`, `conversational_act`.

## CLI

```
uv run python scripts/label_wren_packets.py w2
uv run python scripts/label_wren_packets.py w2 --annotator annotator2
```

One item at a time. `y`/`n` plus the `conversational_act` enum. `s` skip item, `q` quit. Resume skips completed ids. Nasouh writes `nasouh_labels.jsonl` only; the second annotator writes `annotator2_labels.jsonl` only. Never opens `sealed_key.jsonl`.
