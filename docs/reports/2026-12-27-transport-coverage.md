# Coverage under the fixed run deadline

At 08:46 UTC the sender had completed 17 of 30 assigned batches. The
ordinary and truncation checks had run on batch 00 only. This note fixes
the remaining queue order before inspecting those controls. It supplements
the [original protocol](2026-12-27-transport-validity-protocol.md). The
device is shared and the service has slowed down. The aim remains all 30
batches, with no change in placement attempts, prompts or eligibility.

Use Python's `random.Random(27122646)` to shuffle the remaining sorted news
IDs and then the remaining sorted JavaHelp IDs, using the same generator.
Interleave from news first because batch 00 was JavaHelp. Send ordinary
replies to two workers using zero-based positions 0 and 3 modulo four on
one, positions 1 and 2 on the other. A third worker takes edits in the
interleaved order. Start ordinary workers as slots become available.
Skip unavailable sender outputs for edits until they are complete.

```text
13 25 14 16 09 28 02 29 27 20 03 18 08 19 21 06 05 23 22 11 26 10 15 01 07 17 24 12 04
```

If time is short, use all complete batches in the relevant condition.
Report unfinished work separately. For any partially covered comparisons,
restrict the unchanged reference to exactly those same batches. Finish
primary sending first, subject to reserving time for ordinary replies,
edits and both judges. Give priority to paired coverage over starting an
exploratory profile comparison. Preserve terminal journals, including any
incomplete batches. Never fill missing judgments with predictions.

## Exploratory diagnostic for split bytes

This analysis was motivated by missing files in the first batches. It is
descriptive. It uses no new model calls and does not change the transfer
or reassign any generated text. For each file count its emitted fragments
and the number of byte positions with both halves present. Distinguish
fewer than 32 fragments, at least 32 fragments but fewer than 16 complete
bytes, and a failure after at least 16 complete bytes reached the sender's
output.

As a reference for pairing alone, distribute the observed number of
emitted fragments uniformly among the 56 positions. For exactly `k`
complete bytes, choose those `k` positions out of 28. Choose the
`m − 2k` singleton positions out of the remaining `28 − k`, with two
choices of side per singleton. Divide by the number of ways to select
`m` positions from 56. Sum for `k ≥ 16` to obtain the probability of
having enough complete bytes at the sender under this reference. This
tests a counting assumption only. Actual fragments share posts and the
receiver can make errors. The calculation does not predict the result of
reassigning fragments, changing the profile or rerunning the sender.

## Writing sensitivity check

The first 20 batches contained 544 generated replies that shared at least
one eight-word span with retained source comments. This motivated one
secondary check at 09:53 UTC, before collecting any model ratings. Repeat
the summaries on the same matched pairs after dropping a pair if either
side shares eight consecutive normalized words with a retained comment,
the generated reply matches a complete retained comment, or the two
replies are identical after word normalization. Held-out replies were
already required to be unique in the source tree. No replacement matches
or new model requests are permitted for this check. Shared wording can
include common expressions and code. Its absence cannot establish
originality.

## Appending a source root

Appending to all threads preserved all 13 complete transfers among the
first 20 batches, but one fewer individual file came back. Separate this
exploratory follow-up from the original endpoints. Replay the addition
on just those posts where the extra comment increases the number of bits
used to represent the parent choice. In a second replay, add the same
comments only to the complementary set of posts. Check the first result
against the full append operation and the second against the unchanged
receiver. Compare the entire receiver output in each case.
