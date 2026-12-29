# Two files across changing conversations

The local receiver recovered both files in **19 of 30 transfers**. It returned 46 of
the 60 files byte for byte and released no incorrect file. Recovery varied sharply by
archive. The sender fell short of the required number of complete bytes on every
failed file. The result also depended on preserving the source order and using the
same reading procedure.

These experiments use local copies of archived threads. No live account or forum was
involved. The [fixed design](2026-12-27-transport-validity-protocol.md) and [coverage
note](2026-12-27-transport-coverage.md) distinguish the original outcomes from the
follow-ups. The [hosted supplement](2026-12-27-transport-luna.md) records the later
permission to submit anonymized inputs to GPT-6 Luna at high effort through the Codex
CLI. The original model runs stayed local.

The operator reports that the downloaded archive was already anonymized. Before
hosted inference, the study also omitted identifiers and masked visible links,
handles and contact patterns. The model received no private payloads or answer key.

## What the sample establishes

The 30 transfers use disjoint post IDs, normalized titles, ordered topic lists and
input files. Each batch contains 28 active threads from one archive. Four historical
comments were held out per thread before topic extraction. The sender and receiver
share the remaining ordered topics, public post roster and sender identity. They use
the title and bounded comment tree without the article or question body. Neither the
number of replies nor the number of simulated edits increases the independent sample
size.

The samples establish feasibility under these conditions and expose repeatable
failure modes. The interval for the recovery rate is wide, even before accounting for
shared authors, events and service conditions. A mix with different proportions of
the two archives could have a different success rate. There is no basis here for a
general delivery guarantee.

For planning, a two-sided 95% Wilson interval has its largest half-width near a 50%
success rate. Under independent draws, 93 batches give at most a ten-point half-width
and 381 give at most five points. With zero false releases, 73 independent negative
batches are needed for the Wilson upper limit to fall below 5%. A new study should
specify its target mix and apply the precision goal in each archive of interest.

## Practical implications

The local second pass recovered five additional pairs on the original material. A
repeat with a different reader saw no gain. Of the 15 news transfers all 15 succeeded
on the original local reader. Only four of the 15 JavaHelp transfers did. Report
those rates separately whenever the intended use favors one archive.

Retain an agreed source snapshot. Prepending one root on seven of the 28 posts
eliminated every complete pair under live ordering. Restoring the saved order
preserved all 19 original successes. The saved view cannot recreate removed replies.

Keep the test identity and its ordinary activity explicit. With four additional
historical replies per post, complete transfers changed from 13 to 1 on the same 22
panels. Shortening replies on seven posts changed the fresh-reader result from 13 to
7 on 23 panels. Each comparison reuses the same transmissions.

## Two-file recovery

The primary unit is one 28-post batch with two different uncompressed eight-byte
files. All 840 source threads in these 30 completed batches are distinct. The 833
threads with at least one accepted draft produced 2,727 replies and 92,304
whitespace-separated words. A batch passes only if the receiver returns both original
files byte for byte.

| Archive | Posts | Both files | 95% Wilson | Correct files | Replies emitted | Wrong files |
|:---|---:|---:|---:|---:|---:|---:|
| News | 420 | 15/15 (100.0%) | 79.6–100.0% | 30/30 | 1,459/1,680 | 0 |
| JavaHelp | 420 | 4/15 (26.7%) | 10.9–52.0% | 16/30 | 1,268/1,680 | 0 |
| Combined | 840 | 19/30 (63.3%) | 45.5–78.1% | 46/60 | 2,727/3,360 | 0 |

19 batches returned both files, 8 returned one and 3 returned neither. Batch-level
intervals are descriptive. Threads can share events and authors. This selection
favors active threads, and each archive supplies a different kind of conversation.

Bonsai 27B ran through LM Studio. The sender used anchored, structured generation at
temperature 0.7 with ranked validation, one placement per slot and no retries. A
separate strict receiver classified each emitted reply at temperature zero. Both used
the same local model, which favors agreement with the sender's acceptance filter. The
sender was unable to place 633 of 3,360 fragments. Of the 10,377 recorded primary
calls, 3,360 were for generation, 4,290 for validation and 2,727 for fresh reception.
No recorded primary call failed at the API boundary.

These transfers test repeated sends of short uncompressed files. In the separate
[large-file experiment](../results/2026-12-27-transport-readers.md), two 32 KiB files
compressed to 3,098 bytes before framing. That result represents one send. Both
procedures operate on the plain payload profile. The study assesses recovery and
unintended releases. It makes no claim about confidentiality, authentication or
detection by people.

## Where the files failed

Each file includes an eight-byte header and twelve parity bytes. Each of the 28
encoded bytes needs two four-bit fragments. Even 32 accepted replies can leave fewer
than 16 usable bytes. With no substitution errors, 16 intact bytes suffice.
Corrections can require additional bytes.

| Archive | Files | Under 32 replies | 32+ but short of pairs | Failed after threshold | Reached 16 bytes | Uniform reference |
|:---|---:|---:|---:|---:|---:|---:|
| News | 30 | 0 | 0 | 0 | 30 | 29.68 |
| JavaHelp | 30 | 0 | 14 | 0 | 16 | 15.41 |
| Combined | 60 | 0 | 14 | 0 | 46 | 45.08 |

The two shortage columns count mutually exclusive failures before classification at
the receiver. Across all streams, 8 had exactly 15 complete bytes. The last column
gives the expected number of files reaching 16 usable bytes if the same number of
emitted halves were placed uniformly within each file. This [exploratory
calculation](2026-12-27-transport-coverage.md) describes pairing only.

The receiver counted 2,721 plausible packets in 2,727 replies and corrected 3 bytes
in the original feeds. Its packet check and the byte-for-byte release criterion
measure different things.

The 14 missing files each had 36–43 accepted fragments, enough in total for at least
16 bytes if they had paired. All were from JavaHelp. They lacked a combined 31
complete bytes at the sender. Eight were short by just one. There were 449 single
halves across all 60 files. Counting accepted replies alone would have hidden the
failure.

An independent comparison against the assigned codewords found 2,717 exact fragments,
six unreadable fragments and four wrong values. Three wrong values affected otherwise
complete bytes and were corrected. The fourth sat beside a missing half. Together,
545 bytes were unavailable at the receiver. The [alternative
reader](../results/2026-12-27-transport-readers.md) returned both files in 8 of 30
batches and 22 of 60 individual files from the same replies. It returned no incorrect
file. That procedure used masked, grouped topic questions and had no role in
accepting the original drafts.

## A targeted second pass

After the original results were known, the [exploratory
pilot](2026-12-27-transport-repair-pilot.md) revisited deficient blocks. The sender
kept the original replies and prioritized a missing half that could complete a byte.
It used the same placement and requested at most two additional drafts per required
byte. It stopped as soon as the block reached the data threshold. The [sender
option](../reference/multimessage-transport.md#optional-second-pass-on-deficient-roster-blocks)
is off by default.

The comparison covers 30 of the 30 original panels. The sender revisited 11 panels
and accepted 27 replies in 49 additional placements, with a cap of 62. Its shortfall
went from 31 to 4 complete bytes. The local service made 151 additional calls,
including 49 generations, 75 validations and 27 fresh classifications. The other
decisions were reused only on identical classifier inputs.

| Reader | Both before | Both after | Files before | Files after | Files gained | Files lost | Wrong after |
|:---|---:|---:|---:|---:|---:|---:|---:|
| Bonsai | 19/30 | 24/30 | 46/60 | 53/60 | 7 | 0 | 0 |
| Luna | 8/30 | 8/30 | 22/60 | 22/60 | 0 | 0 | 0 |

The supplemental reader kept the original Luna decisions and classified 27 new inputs
in 10 grouped Codex CLI requests. Bonsai read all 27 new replies as intended. Luna
agreed on 21. The seven files still missing on Bonsai included four that were short
at the sender, two that lost a necessary byte on reading and one that had enough
complete bytes but too many errors. The [paired reconstruction
audit](../results/2026-12-27-transport-readers.md#additional-placements-on-the-same-transfers)
confirmed the file counts for each reader.

Among the 11 revisited panels, 7 reached the sender threshold for both files and 5
yielded both originals on the local receiver. Reaching the threshold leaves no
protection against a further mistake in that block. This comparison shares the first
pass with the main result and was designed after observing its failures. It does not
estimate the success rate on fresh inputs.

## Changes to the thread

Each entry in the three middle columns gives complete batches using **live / saved**
source order, out of the same 30. All replays kept the ordered topic lists. Applying
a change to seven, fourteen or twenty-eight posts used nested subsets. Each unchanged
feed reproduced its live receiver before replay.

| Operation | 7 posts | 14 posts | 28 posts | Live files at 28 | Saved files at 28 |
|:---|---:|---:|---:|---:|---:|
| Append a root | 19 / 19 | 18 / 19 | 18 / 19 | 43/60 | 46/60 |
| Prepend a root | 0 / 19 | 0 / 19 | 0 / 19 | 0/60 | 46/60 |
| Reverse roots | 5 / 19 | 0 / 19 | 0 / 19 | 0/60 | 46/60 |
| Shorten first root | 19 / 19 | 19 / 19 | 19 / 19 | 46/60 | 46/60 |
| Delete subtree | 4 / 15 | 0 / 5 | 0 / 0 | 0/60 | 1/60 |

The saved view supplies original ordering. It cannot replace deleted replies. When
the first source subtree was deleted everywhere, the feeds lost 1,051 generated
replies. Another 420 survived on threads that no longer fit the packet layout and
were skipped by the live receiver. 792 of 840 threads actually changed order under
reversal. The source-text control kept comment IDs and topics fixed, so it leaves
re-extraction of topics untested.

Appending at the end can still change how many bits the parent choice uses. The extra
root increased that width on 37 of 840 posts, containing 123 generated replies.
Adding it only to those 37 reproduced the full append result in each of the 30
batches. Adding it only to the other 803 reproduced each unchanged result. This was
an exploratory check after the first file loss was observed.

In 23 batches, paired reclassification covered 526 generated replies on seven
assigned posts per batch. Shortening a reply to its first half changed 135/526
(25.7%) classifications, counting missing classifications as a possible change.
Reclassifying identical originals changed 1. Both files survived in 13/23
fresh-original batches and 7/23 shortened batches. This comparison lost 10 files and
gained 0.

## Coverage of the live controls

The time limit applied to live model work. Each comparison uses its own unchanged
reference on the same completed batches. The partial journals are retained. The
pending rows supply no endpoint, and the 30 original transfers all remain in the
primary analysis.

| Control | Complete batches | Partial batches | Individual readings in partial batches | Unstarted |
|:---|---:|---:|---:|---:|
| Historical comments | 22 | 2 | 95 | 6 |
| Shortened replies | 23 | 1 | 22 | 6 |

Historical comments covered 11 news and 11 JavaHelp batches.

Shortened replies covered 11 news and 12 JavaHelp batches.

The completed-batch interval below makes no allowance for missing work. Across all 30
assigned historical feeds, the number of batches with a false release can only be
bounded between 0 and 8 without assumptions about the 8 unfinished feeds.

No separate [split-byte versus whole-byte
comparison](2026-12-27-transport-profile-check.md) was run. The required three-hour
window after the main sender work was unavailable.

## Historical comments and false releases

The 30 empty feeds released 0 files. Historical replies alone produced 822/2,464
(33.4%) plausible packets and 123 conflicting positions. The receiver released 0
files. The batch rate for any false release was 0/22 with a 95% Wilson interval of
0.0–14.9%. A single false file would have counted even if the second stream failed.

The best historical-only stream furnished 7 complete, unambiguous bytes before
correction. 0/44 streams reached 16 bytes. This control measures the whole receiver
under the tested account construction. It has limited power to assess the final
integrity check in isolation.

| Spare bits per reply | Historical replies | Plausible packets | Share |
|:---|---:|---:|---:|
| 0 | 928 | 531 | 57.2% |
| 1 | 648 | 185 | 28.5% |
| 2 | 556 | 83 | 14.9% |
| 3 | 232 | 21 | 9.1% |
| 4 | 80 | 2 | 2.5% |
| 5 | 20 | 0 | 0.0% |

The mixed conditions use the same historical replies and the same completed batches
as their unchanged reference. Each historical comment keeps its original parent but
uses the simulated sender identity.

| Historical replies per post | Both files | Correct files | Conflicts | Wrong files |
|:---|---:|---:|---:|---:|
| None | 13/22 | 32/44 | 0 | 0 |
| 1 | 6/22 | 20/44 | 152 | 0 |
| 2 | 2/22 | 15/44 | 286 | 0 |
| 4 | 1/22 | 8/44 | 495 | 0 |

## Wording and blinded review

Normalized eight-word spans matched the retained source in 796/2,681 (29.7%)
sufficiently long generated replies and 81/2,842 (2.9%) sufficiently long held-out
replies. 45 generated replies matched an entire retained comment after normalization.
These counts cover the full source sample, including posts outside the classified
ordinary controls. Shared phrases can include stock wording, quotations and code.

Of 840 threads, 337 had a generated and historical reply to the same parent within
the length bounds. The blinded sample contains 120 distinct threads across 30
batches, with 60 news and 60 JavaHelp pairs. Median lengths were 35 and 32 words
respectively for generated and historical replies.

Qwen 3.5 9B and Mistral 7B Instruct scored each side locally. The third reviewer,
GPT-6 Luna at high effort, scored the same material in 24 grouped hosted calls after
additional masking. All three used a 1–5 scale. Differences subtract the historical
score from the generated score. Intervals use 10,000 resamples of whole batches among
usable pairs.

| Judge and measure | Pairs | Generated | Historical | Difference | 95% interval |
|:---|---:|---:|---:|---:|---:|
| Qwen writing | 120 | 3.35 | 2.67 | +0.68 | +0.23 to +1.11 |
| Qwen relevance | 120 | 2.95 | 3.00 | -0.05 | -0.37 to +0.26 |
| Mistral writing | 116 | 2.42 | 1.87 | +0.55 | +0.31 to +0.79 |
| Mistral relevance | 117 | 1.42 | 1.31 | +0.11 | -0.15 to +0.38 |
| Luna writing | 120 | 3.52 | 3.32 | +0.20 | -0.07 to +0.48 |
| Luna relevance | 120 | 3.79 | 4.48 | -0.69 | -0.94 to -0.43 |

For the human-likeness question, the first three count columns require agreement
across both orders. Always choosing the first or second position is order-sensitive.
A tie in just one order is also unstable.

| Judge | Generated | Historical | Tied twice | First twice | Second twice | Tied once | Invalid |
|:---|---:|---:|---:|---:|---:|---:|---:|
| Qwen | 43 | 24 | 0 | 44 | 3 | 0 | 6 |
| Mistral | 8 | 2 | 0 | 103 | 0 | 0 | 7 |
| Luna | 17 | 88 | 0 | 8 | 7 | 0 | 0 |

The two local models gave usable pairwise responses in 107 pairs. Both were
order-stable in 9, agreeing on the outcome in 8. They both preferred the historical
reply in 2 and the generated reply in 6. These judgments provide no human ratings or
independent fact checking.

The sensitivity check removed any pair with an eight-word match to the retained
source on either side, a complete source match by the generated reply, or identical
replies after normalization. The remaining 90 pairs for Qwen cover the original 30
batches. The remaining writing and relevance differences were +0.82 and -0.02.

Removing observed source matches kept 90 pairs for Mistral. The remaining writing and
relevance differences were +0.63 and +0.19.

Removing observed source matches kept 90 pairs for Luna. The remaining writing and
relevance differences were +0.29 and -0.76.

## Agreement across reviewers

Each row is restricted first to pairs with a valid preference in both orders from
each listed reviewer, then to those with stable answers. The last three columns count
unanimous preferences within this smaller subset.

| Reviewers | Valid | Stable | Historical | Generated | Tie |
|:---|---:|---:|---:|---:|---:|
| Qwen and Mistral | 107 | 9 | 2 | 6 | 0 |
| Qwen and Luna | 114 | 57 | 21 | 13 | 0 |
| Mistral and Luna | 113 | 9 | 2 | 3 | 0 |
| All three | 107 | 8 | 2 | 3 | 0 |

Qwen had 6 unscorable responses and Mistral had 17 in 720 requests each. A missing
score excludes only that matched comparison. A preference that changed with
presentation order remains visible in the full 120-pair table.

Mistral chose the first reply in both orders on 103 pairs and Qwen did this on 44.
Luna consistently preferred the historical reply on 88. Only eight pairs had stable
choices from all three models. Five of those eight were unanimous. Pooling votes
would conceal substantial differences in how the reviewers used the prompt.

Both local reviewers scored generated writing higher on average. Their intervals for
relevance included zero. Luna gave the generated replies lower relevance scores, with
no clear writing advantage. Removing pairs with observed source overlap left the same
directions for Luna. A positive writing score difference alone gives little evidence
about how well a reply fits its conversation.

Luna consistently picked the historical reply in 44 of 60 pairs in each archive. The
mean relevance difference was -0.80 on news and -0.58 on JavaHelp. News achieved
perfect file recovery in this sample despite that relevance gap. This exploratory
breakdown uses the same matched pairs and gives no independent replication.

The 12 offline forms contain two counterbalanced versions of each of six sets of 20
pairs. No human ratings were collected.

## Recorded local model work

| Phase | Calls | Prompt tokens | Response tokens | API errors | Length limit | Empty |
|:---|---:|---:|---:|---:|---:|---:|
| edits | 1,052 | 1,598,953 | 3,865 | 0 | 0 | 0 |
| ordinary | 2,464 | 3,783,525 | 11,845 | 0 | 1 | 0 |
| replication | 10,377 | 12,709,310 | 491,054 | 0 | 0 | 0 |
| qwen | 720 | 138,416 | 35,088 | 0 | 0 | 0 |
| mistral | 720 | 167,760 | 40,558 | 0 | 0 | 0 |

These totals cover 15,333 logged calls in completed phases. Work in unfinished
journals is excluded. They exclude the separate second pass and hosted assessments.
The source selection and exclusion manifest were fixed before generation. The plan
SHA-256 is `851cd5986fad686c1296cdd2eff54f7ffd0ab42553d602e03b8971c52feeb26e`.

## Execution and reproducibility

The main study ran on the ASUS desktop. During periods of high memory pressure the
number of serving slots and the requested cache settings varied. Two four-worker
trials slowed the service. They stopped at journal boundaries. The original
four-slot, 8,192-token Bonsai settings were restored in the morning. An interruption
at approximately 07:46 UTC stopped active clients. Recovery used the saved prefix,
matching prompt and response records and resuming unfinished work. Stochastic
generation, contention and the varying server configuration rule out interpreting
wall-clock throughput as a controlled benchmark.

The source assignment was independently rebuilt and checked. It matched all 932 files
of the prepared study. Topic checks covered 16,549 source quotations. The 30
untouched public feeds reproduced their original receiver outputs after removing
reply IDs and timestamps and shuffling the feed. File scoring checks the actual saved
bytes. The [commands and audit rules](../reference/transport-validity.md) describe
the private working files, journal checks and participant forms. Only aggregate
results and code belong in the repository.

The local controls paused at 14:00 UTC. About ten minutes elapsed before the pilot
started. The second pass and the two sequential writing reviews used the same local
server. The remaining controls could use only the time left in the 12-hour window.
The queue order and the inclusion rule stayed fixed.

The expanded backend suite passed 1,119 tests, including the optional large-transfer
and snapshot tests. One test required a missing local reasoning capture and was
skipped. The environment emitted a dependency compatibility warning from Requests.
Ruff and strict Pyright passed on the checked transport files.

The hosted supplement recorded 339 successful Codex CLI requests to GPT-6 Luna at
high effort, including grouped questions and two checks on aggregate counts. Usage
records list 8,787,079 input tokens, including 306,720 cached tokens, and 171,672
output tokens. These totals describe the workload only.

## What to test next

The second pass needs a fresh test on unseen panels, especially JavaHelp. Freeze the
placement rule before acquiring new posts, keep the same files within each
comparison, and record both reader outcomes and request counts. The current
comparison reused the original drafts and its stopping rule was chosen after
observing failures.

The large-file evidence still covers one compressible pair. A separate live send with
two incompressible 32 KiB files would address raw capacity. Preserve the compressed
length, planned placements, accepted replies and exact output comparisons as separate
counts. Keep the restored source snapshot and the live thread as separate conditions.

For writing, compare the counterbalanced forms with real readers and keep the order
check. Count the fraction of generated replies that can be matched before
interpreting preference. A test of 120 matched pairs cannot describe the unmatched
threads.
