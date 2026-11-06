# W4 first-vs-accepted labels (Nasouh)

Blind labels on traced G1/G3 texts where the first draft differs from the accepted carrier. Role and arm are in `sealed_key.jsonl` — keep it closed.

## Use
1. Read `items.jsonl`.
2. Write answers only to `nasouh_labels.jsonl`.
3. Do not copy heuristic labels or `parent_fit_audit/labels.jsonl` annotator `a1`.

## Labels
Same constructs as the G0–G3 rhetorical sheet: `emotional_opening`, `broad_conclusion`, `parent_response`, `supported_specificity`, `conversational_act`.

## CLI

```
uv run python scripts/label_wren_packets.py w4
```

One item at a time. `y`/`n` plus the `conversational_act` enum. `s` skip item, `q` quit. Resume skips completed ids. Writes `nasouh_labels.jsonl` only. Never opens `sealed_key.jsonl`.
