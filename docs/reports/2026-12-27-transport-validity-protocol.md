# Replication, conversation changes, writing quality and negative controls

Fixed on 27 December 2026 before running the new sender. All inputs are local
archive snapshots. No social account is used and no reply leaves the machine.
Run on the ASUS desktop between 03:05 and 15:05 UTC. Keep partial trials and
record service interruptions. Finish at a journal boundary before the end of
the window. Reissue unfinished requests only, never replace a failed batch
with another draw. Keep the existing workflow and evaluation prompts.

## Sampling and units

Use `scripts/prepare_transport_validity.py` with seed 27122026 to prepare
30 disjoint 28-post panels. Shuffle the cleaned news archive, take up to 15
complete panels and use cleaned JavaHelp threads for the other panels.
The latter archive has many short threads, so skip files below 7,000 bytes.
Exclude the December 26 transport manifests and all four prepared panels,
the older benchmark angle directories, prepared news and the August fresh
paired comparison IDs. Store the exact exclusion list. Require unique IDs,
normalized titles and ordered angle lists within the new study. Check ordered
angle lists against the previous four prepared panels. Independence here
means separate source IDs and messages. Authors, topics, execution periods
and the server may be shared.

Use the existing public title and bounded comment tree, without article
bodies, question bodies or web results. Retain up to 127 comments using the
existing tree validity rules. Hold out four genuine historical comments from
each thread **before** extracting up to 32 topics. Select one root, preferring
a small subtree, and three leaves outside it. Omit the root's descendants.
Each withheld text must occur once after word normalization in the bounded
tree and have 3–150 words. Preserve the parent of every leaf. Require at
least six usable selection bits and two topic choices in the remaining
snapshot. This selects sufficiently active threads. Shared titles may still
cover similar events. The results only describe these local panels.

## Study 2. Replication

Each batch gets two different seeded eight-byte alphanumeric files. Use the
uncompressed transport with one eight-byte header and one 16-data-byte,
12-parity-byte block per file. Split each byte into two four-bit fragments.
Use one stream bit and one slot bit with a sorted roster. That gives two
slots per post per stream, four planned replies per post, 112 per batch,
3,360 in all. This profile admits smaller unseen threads from both archives.
It tests repeated independent sends of short files, separately from the
earlier 32 KiB case.

Use the local Bonsai 27B model, structured anchored generation at temperature
0.7, ranked strict sender validation and fresh strict reception at zero,
reasoning disabled per request. Use a single placement with zero retries and
no source-overlap filter. Do not select batches by acceptance. Count each
assignment even if nothing is emitted. Keep model logs and separate
generation and reception journals. Run separate batches concurrently within
the local server's slot limit. Model sampling remains stochastic.

The primary endpoint is exact recovery of **both** input files, compared
byte for byte. Also report individual files, failures, incorrect releases,
accepted placements and uncertainty by batch. Use a 95% Wilson interval
for the batch proportion as a descriptive reference under independent
Bernoulli draws. Give the domain breakdown and avoid treating the 60 files
or thousands of replies as independent replications.

## Study 4. Conversation changes

Use the same published replies for all paired comparisons, retaining empty
slots. Strip reply IDs and timestamps, retain visible parent links, shuffle
with a reproducible seed and keep the original public roster and topic
lists. Replay strict receiver decisions only for identical text, ordered
topic lists and strict mode. Verify the untouched reconstruction against the
live receiver before applying a change.

On nested seeded subsets of 7, 14 and all 28 posts per batch, apply each
change separately. Append the withheld root, prepend it, reverse the root
order, shorten the first source root without changing its ID, or delete
that root with its descendants. Measure the effect on both files and on
valid packet counts. Re-evaluate the same feeds with the original source
snapshots supplied separately. Deleted replies stay gone. An edit to the
source with a fixed topic list is a control for dependence on ordering.
It cannot measure fresh topic extraction.

Separately, on the seven-post subset, shorten each generated reply of
at least four whitespace-separated words to its first half (round down).
Run fresh strict classifications on the originals and the shortened replies
in a seeded order. Hold all unaffected decisions fixed. Report paired
message outcomes and topic changes. This is a controlled truncation,
not an estimate of actual user edits.

## Study 6. Negative controls and ordinary activity

Test each empty feed and four withheld ordinary replies per post (112 per
batch). Reassign the ordinary replies to the local test identity without
changing the text or parent, remove IDs and timestamps, and classify them
afresh. This is a constructed active account. It is not a trace of a single
real person. The primary false positive is any payload released from a
negative batch, including individual successful streams in incomplete
batches. Count plausible packets and conflicts separately. A packet passing
a local check is not a message. Report batch-level uncertainty even at zero.

For a paired interference test, mix the generated replies with one, two or
all four held-out comments per post, using a fixed shuffled control order.
Reuse decisions only on identical classifier inputs. Count correct files,
incorrect releases, collisions and complete batches. These conditions share
the same replies and cannot increase the replication denominator.

## Study 5. Blinded writing assessment

Match a generated reply with a withheld historical reply to the same parent
in the same thread. Require at least three words and at most a twofold word
count ratio. Use the closest length ratio within each post with seeded
tie-breaking. Select one pair per post and up to four posts per batch,
then fill any vacancies from the other eligible posts in seeded order,
capped at 120 pairs. Report how many posts had a match. Keep copies and
report normalized source overlap. The comparisons apply to matchable replies.

Use local models independent of the sender as blinded reviewers. Plan Qwen
3.5 9B and Mistral 7B Instruct, sequentially if required by GPU memory. Use
the unchanged thread relevance, writing quality and human-likeness templates,
temperature zero, random task order and both presentation orders for each
pair. Reveal neither source labels nor transport information. Score writing
and relevance separately on 1–5 scales. For the pairwise question distinguish
consistent historical preferences, generated preferences, consistent ties
and order-sensitive answers. Keep invalid responses in the denominator
and record the usable subset. Summarize paired score differences with
seeded intervals resampling whole batches. Report cross-reviewer agreement
on the common valid subset. These are model judgments and cannot substitute
for human ratings or factual verification.

## Time and audit rules

Finish the assigned replication batches first while developing the other
analyses. Reserve time for each of the other three studies. If local load
or service interruptions constrain time, retain completed work and report
the exact coverage of each planned condition. Keep raw comments and model
turns private. Only aggregate counts, assumptions, code and local paths
belong in the research report. No model selection, sampling quotas, error
correction or prompt changes based on measured success.
