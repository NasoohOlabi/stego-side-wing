# Parent-fit labeling (Nasouh)

Blind 80-card audit of **actual selected parents**, not the concatenated comment corpus.

## Use
1. Open `cards.jsonl` (or `annotator_items.jsonl`). Each card has a post, the selected parent comment, and the selected angle fields.
2. Write answers only to `nasouh_labels.jsonl` in this folder.
3. Do **not** open `sealed_key.jsonl`, `joined.jsonl`, or `labels.jsonl` until you finish. `labels.jsonl` annotator `a1` is **not** you. Do not copy it.

## Labels (true/false)
- `post_relevant`: this distinction could plausibly belong somewhere in this post's discussion.
- `parent_relevant`: this distinction is a natural thing to say **as a reply to this parent**, not merely on-topic for the post.
- `ordinary_reply_expressible`: a person could express the distinction in one ordinary Reddit reply under this parent, without announcing an analytical task.

Lexical overlap numbers on the card are automatic. They are **not** relevance labels.

Keep `sealed_key.jsonl` sealed. After labels exist, join with `scripts/join_wren_parent_fit_labels.py` against `nasouh_labels.jsonl` only.

## CLI

```
uv run python scripts/label_wren_packets.py parent_fit
```

One card at a time. `y`/`n`, `s` skip item, `q` quit. Resume skips completed ids. Writes `nasouh_labels.jsonl` only. Never opens `sealed_key.jsonl`.
