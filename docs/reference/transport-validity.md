# Paired controls for the local transport study

The [study results](../reports/2026-12-27-transport-validity-results.md)
give the recovery rates, the coverage of each control and the blinded
writing assessments. The [fixed design](../reports/2026-12-27-transport-validity-protocol.md)
defines the unit of analysis and the eligibility rules. The
[archive loss tests](../results/2026-12-27-transport-archive-loss.md)
and [alternate reader](../results/2026-12-27-transport-readers.md) reuse
existing sends. The planned [profile check](../reports/2026-12-27-transport-profile-check.md)
fell outside the time budget.

## Files and local execution

Use the backend checkout, the locked environment, the two cleaned archives
and the earlier private results. All outputs below include private working
files. Keep them outside version control. The commands illustrate a new
run. Change the output path and supply an offset-aware stop time for
the live commands. The four original studies use LM Studio on localhost port 8081.
Preload the named model and use the same local embedding cache. Avoid
switching models in the middle of a phase.

```powershell
$prior = 'D:/Master/code/stego/.transport-local/transport-20261226'
$run = Join-Path $env:LOCALAPPDATA 'stego-transport/reproduction'
$until = [DateTimeOffset]::UtcNow.AddHours(12).ToString('yyyy-MM-ddTHH:mm:sszzz')
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
uv run --locked python scripts/prepare_transport_validity.py --prior-dir $prior --out "$run/panels"
$ids = 0..29
uv run --locked python scripts/run_transport_replications.py --root $run --batches $ids --until $until
uv run --locked python scripts/run_transport_interventions.py --root $run --phase export --until $until
uv run --locked python scripts/run_transport_interventions.py --root $run --phase ordinary --until $until
uv run --locked python scripts/run_transport_interventions.py --root $run --phase edits --until $until
uv run --locked python scripts/analyze_transport_validity.py --root $run
uv run --locked python scripts/summarize_transport_validity.py --root $run --output "$run/transport.json"
```

Preparation refuses to replace an existing panel. The assignment file
pins both inputs, the retained posts and the withheld set in each batch.
Live jobs accept a subset through `--batches`. Disjoint subsets can run
concurrently in separate processes. Never assign one directory to two
writers at the same time. To resume an interrupted process, use the same
inputs, code, model and directory. A file named `STOP` in the active
trial directory stops at the next journal checkpoint. The root-level
stop flag is checked between batches. An explicit stop or deadline can
leave a partial batch. Report that batch separately. Remove a stop flag
only to resume deliberately.

The public export contains text and parent links. It removes sender
targets, timestamps, reply IDs and ordering. The offline analyzer checks
the exact classifier input hashes and replays the unmodified feed before
grading changed feeds. It also checks the actual saved output files.
A text change to a sender reply requires a new classification. A source
change that leaves a frozen topic list intact can reuse a recorded reply
decision. Editing text in a retained source comment does not
simulate an independently regenerated topic list.

## Writing assessment

```powershell
uv run --locked python scripts/review_transport_writing.py --root $run --phase prepare
uv run --locked python scripts/transport_review_packets.py --root $run
# Load qwen/qwen3.5-9b for its review.
uv run --locked python scripts/review_transport_writing.py --root $run --phase qwen --workers 4 --until $until
# Load mistral-7b-instruct-v0.3 for its review.
uv run --locked python scripts/review_transport_writing.py --root $run --phase mistral --workers 4 --until $until
uv run --locked python scripts/summarize_transport_writing.py --root $run
uv run --locked python scripts/summarize_transport_validity.py --root $run --output "$run/transport.json"
```

The default is one worker. Use up to four when enough local server slots
are available. Concurrent workers take every fourth task in the seeded
order when there are four workers. Each process owns a separate log and
can resume its prefix. Keep the same worker count when resuming a review.
The scorer checks the assignment order and prompt of each task as it
merges the logs. Failed calls stay in the record without a model answer.

The same slate feeds both models. Each task is independent. Relevance and
writing are separate 1–5 judgments. Human-likeness is a pairwise preference
with an explicit tie option. A preference must repeat when the candidates
swap sides. The scorer records both kinds of position bias and cases
where one order tied. It verifies the recorded prompts and re-parses the
turns. Pair differences are generated minus historical. The bootstrap
draws whole batches with replacement 10,000 times and retains their
per-pair observations.

### Optional human assessment

The separate local forms are for prospective human review. They do not
supply any human results by themselves. Each set has two versions, X and
Y. They present the same material in different orders with the two
answers swapped. Use only one version of a given set per person. Balance
versions across people and avoid revealing the same materials to a
reviewer twice. Each participant can skip an item. The static form
contains inert discussion text, no topic candidates, no sender metadata
and no answer key. Treat verbatim historical content as sensitive even
without author identifiers. Review suitability before any distribution.

The form saves ratings to a local JSON file. Resume by selecting that file
in the same form. Keep `writing/private-review-key.json` and the labeled
slate separate from the forms. Score a completed response offline with
a new output name. The scores are paired by hidden side. They should
remain separate from model judgments.

```powershell
uv run --locked python scripts/transport_review_packets.py --root $run --ratings $responseFile --output $newScoreFile
```

## Interrupted sessions

The [coverage note](../reports/2026-12-27-transport-coverage.md) records
the secondary queue order and the pairing calculation. To pause a live
batch after the current placement or classification, create a file named
`STOP` in its run directory. Wait for the worker to exit before removing
the file. Resume with the same model, plan, code and arguments, extending
`--until` if needed. Keep a single writer per directory.

If the study ends before all assigned batches finish, supply the finished
IDs to both offline scripts with `--batches`. The writing command accepts
`--phase prepare --completed-only` for exactly that case. The slate locks
every completed source batch and checks its exported replies. An empty
sample or a missing export is an error. Re-run the public replay after
further classifications finish, then recompute the summary. Each paired
condition reports the reference counts on its own completed subset.
Partial journals carry no batch outcome.

The single-sample, single-placement replication runner can also resume
a completed model response whose containing placement or receipt was
interrupted. It checks ordered calls against the raw turns and requires
the role, request text, system message, model, endpoint and sampling
arguments to match. A match consumes the saved answer once. Sender
responses stay with the sender. Failed, missing or ambiguous responses
in the unfinished step require inspection. A request still in flight
when the server stops may have no saved response.

## Supplemental checks

The loss replay and [interleaving check](../reports/2026-12-27-transport-interleaving.md)
use CPU only. The [archive results](../results/2026-12-27-transport-archive-loss.md)
include a short independent calculation for uniform reply losses.
The optional profile check uses Bonsai
again and compares the same posts twice. It shares inputs with the primary
study and does not increase the count of independent batches.

```powershell
uv run --locked python scripts/replay_transport_followups.py --prior-dir $prior --out "$run/followup-loss" --until $until
uv run --locked python scripts/check_transport_interleaving.py --prior-dir $prior --root $run --until $until
uv run --locked python scripts/check_transport_profiles.py --root $run --phase prepare
uv run --locked python scripts/check_transport_profiles.py --root $run --phase run --until $until
uv run --locked python scripts/check_transport_profiles.py --root $run --phase summarize
```

## Bounded second pass on the same sender inputs

The [exploratory pilot](../reports/2026-12-27-transport-repair-pilot.md)
requires the original sender and receiver journals and the verified
public exports. Run it separately after the first pass. The preparation
step replays the original bytes with every new attempt disabled by a
test double. The live step uses the original Bonsai model on localhost.
It keeps the existing logs intact and creates a separate `repair` tree.

```powershell
uv run --locked python scripts/run_transport_repair.py --root $run --phase prepare
uv run --locked python scripts/run_transport_repair.py --root $run --phase run --until $until
uv run --locked python scripts/run_transport_repair.py --root $run --phase summarize
```

Use the same code, prompts, study plan and trial files for all three
steps. Only batches with a sender shortfall need live calls. Use
`--batches` to split those across workers. The summary replays the new
generation journal, rechecks original receiver inputs, binds new decisions
to their requests, compares the released files byte for byte and reports
unfinished batches separately. See the [API guide](multimessage-transport.md)
for the placement cap and the distinction between attempts and model calls.

## Reproduce the separate Luna assessments

The [supplement](../reports/2026-12-27-transport-luna.md) used the
signed-in Codex CLI after the operator approved hosted assessment of
anonymized text. The local experiments above do not use that service.
The following commands score saved answers offline. Run them with
the original private study directories and CLI receipts. They do not
send prompts, start a model or require a provider login.

```powershell
uv run --locked python scripts/audit_transport_supplement.py --root $run --phase reader --output "$run/alternate-reader.json"
uv run --locked python scripts/audit_transport_supplement.py --root $run --phase baseline --output "$run/extended-reader.json"
uv run --locked python scripts/audit_transport_supplement.py --root $run --phase repair --output "$run/alternate-repair.json"
uv run --locked python scripts/audit_transport_supplement.py --root $run --phase writing --output "$run/alternate-writing.json"
uv run --locked python scripts/audit_transport_large_reader.py --root $run --prior-dir $prior --output "$run/alternate-large.json"
```

The reader command defaults to panels 00, 13, 25 and 14. The baseline
command covers the unchanged replies in every assigned panel. Both
accept a completed subset such as `--batches batch-00 batch-13`. The
baseline scorer verifies the public multiset, then binds decisions to
each occurrence, including repeated text. It counts missing bytes and
substitutions only after the actual receiver has finished. The repair
command requires a verified local second pass and its additional hosted
answers. It freezes the original reader's choices and checks every
new request against the public feed. The writing
command requires all six assessments of every selected pair. It reports
agreement with each local review whose merged judgments are available.
The large reader requires the complete prior archive under
`thread-32k-live` and the matching `thread-main/posts` snapshots.

Each CLI group has a local `luna-keys/<group>.json` join, plus
`receipt.json`, `response.schema.json` and `final.txt` under
`luna/<group>/`. Keep them separate from shareable aggregate tables.
The scorer checks completion, model and effort, the input digest on
the receipt against the saved join, the schema and the response digest.
It rejects duplicate labels, unexpected tools and values outside the
question's own choices. These checks detect inconsistent records.
They cannot authenticate a rewritten set of logs. The archived reader
matches repeated inputs by occurrence and verifies every original
observation after stripping reply IDs. It reuses the actual assembler.

To compare loss tolerance on the same emitted replies, first run the
original archive loss replay. Then request a separate set of observations
in emission order. Keep this file private. The offline loop reuses the
same seed, archive identifier and loss masks for the alternate decisions.

```powershell
uv run --locked python scripts/audit_transport_large_reader.py --root $run --prior-dir $prior --output "$run/alternate-large.json" --for-loss "$run/luna-loss-inputs.json"
foreach ($kind in 'reply','post','burst') {
    uv run --locked python scripts/replay_transport_alternate_loss.py --root $run --prior-dir $prior --kind $kind --until $until
}
uv run --locked python scripts/check_transport_loss_budget.py --root $run --prior-dir $prior --until $until
uv run --locked python scripts/check_transport_loss_budget.py --root $run --prior-dir $prior --output "$run/loss-budget.json"
```

Each condition creates one checked file per loss level. A rerun verifies
input and script fingerprints before skipping a finished level. One
thousand random masks or every possible start of a fixed burst describe
the behavior of this one archived transfer. They share the original
sender and cannot increase the replication sample size.

The budget checker independently constructs the same masks and compares
both actual receivers on each one. It verifies the earlier totals. Run
it on disjoint `--kind` and `--sizes` subsets to divide CPU work. Its
`--output` step requires every point. When summarizing results made by
an earlier revision, supply `--recorded-runner` with that exact archived
script. The checker verifies its digest against every point. This option
never runs the archived code and cannot be used to resume a live replay.
The checker also counts the exact fraction
of uniform reply subsets within the error and erasure correction bound.
The output preserves successful decodes outside that sufficient bound
separately. The calculation requires unique, whole-byte packet addresses
and does not apply to the four-bit replication.
