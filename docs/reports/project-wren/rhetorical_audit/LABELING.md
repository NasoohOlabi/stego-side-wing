# G0–G3 rhetorical labels (Nasouh)

Blind labels for emitted G0–G3 comments. Method, arm, J1, and decode outcome are in `sealed_key.jsonl` — keep it closed.

## Use
1. Read `items.jsonl`. Each row is one comment plus the post title and parent body.
2. Write answers only to `nasouh_labels.jsonl`.
3. Do not copy heuristic labels from `w2_edits.jsonl`.

## Labels
- `emotional_opening` (true/false): the first clause is an affective frame (Honestly / it feels like / heartbreaking, etc.) rather than a local reply move.
- `broad_conclusion` (true/false): the comment ends in a general thesis about “the whole situation / the real issue / how we treat X” instead of a local act.
- `parent_response` (true/false): the comment answers, questions, jokes with, or otherwise acts on **this parent**, not only the article.
- `supported_specificity` (true/false): a concrete detail already in the post or parent is used, not a generic moral.
- `conversational_act`: one of `statement`, `question`, `agreement`, `correction`, `joke`, `reaction`, `other`.

## CLI

```
uv run python scripts/label_wren_packets.py rhetorical
```

One comment at a time. `y`/`n` for the four booleans; type the `conversational_act` enum. `s` skip item, `q` quit. Resume skips completed ids. Writes `nasouh_labels.jsonl` only. Never opens `sealed_key.jsonl`.
