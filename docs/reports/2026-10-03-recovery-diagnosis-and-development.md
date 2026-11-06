# Recovery diagnosis and bounded development

Executed after the user's instruction to follow the AstrasReview plan on 3 October 2026. This report separates the saved Qwen diagnosis from the new Luna feasibility experiment. The existing historical artifacts are preserved.

## Saved batch diagnosis

`scripts/diagnose_saved_recovery_batch.py` parses the saved generation log and replays recorded receiver classifications through `ReceiverPipeline`. It makes no LLM calls. The public text and shortlist entries are checked against the saved public carrier and ordered codebook before a recorded decision is returned. Sender-private expected indices and payloads are joined after receiver execution.

| Endpoint | Count |
| --- | ---: |
| Assigned messages | 25 |
| Exact live recoveries | 7 |
| Generation failures | 5 |
| Receiver failures after complete generation | 13 |
| Complete-sequence carriers | 149 |
| Correct topic selections | 124 |
| Confused selections with target present in shortlist | 25 |
| Codebook/dictionary identity disagreements | 0 |
| Observed silent mismatches | 0 |

All 20 complete-sequence replay outcomes match their original saved outcomes and errors. Every receiver-failed message contains at least one confused topic selection. In 23 confused frames, recorded sender and receiver prompts are identical. Two others lack complete prompt records. One receiver user prompt and four system prompts are missing across the 149 frames; per-frame retry counts are not recoverable from these saved records and are explicitly marked missing. The five generation failures retain their failed frame and error; an unemitted sequence has no independent receiver outcome.

The diagnosis supports classification ambiguity and fresh-call disagreement as mechanisms. It does not show a transport, dictionary, or shortlist-coverage root cause for these 13 failed messages. The 25 offline exact transport checks remain distinct from seven live recoveries. Six additional replies in aborted private traces belong in cost accounting.

The structured report includes source hashes, intended and observed indices, shortlist inclusion, bit candidates, identity checks, response text and prompt hashes: [report.json](../../metrics/recovery_diagnosis/oppression25_20261003/report.json).

```powershell
uv run python scripts/diagnose_saved_recovery_batch.py --run-dir metrics/e2e_runs/oppression25_fresh_20261003T113428Z --out-dir metrics/recovery_diagnosis/oppression25_20261003/recheck
```

Adding `--require-all-recovered` returns exit 1 for this historical batch, providing a reproducible failing case. Refactoring the diagnostic left the parsed reports equal.

## Targeted configuration correction

The classifier previously inherited the writer's temperature, 0.7 on balanced. A regression test first failed when writer temperature 0.9 was used instead of independent classifier values. `WORKFLOW_DECODE_LLM_TEMPERATURE` now defaults to 0 and may be explicitly overridden. Sender verification and the receiver use the same decoder getter. Encoding settings signatures include it; writer settings and workflow prompts retain their prior text and values.

Temperature zero is a sampling request, not a guarantee of reproducible model output. This correction has a unit regression but no matched live estimate of its recovery effect.

## Frozen Luna feasibility experiment

The runner requests `gpt-6-luna` through fresh ephemeral Codex CLI sessions with normal MiniLM retrieval. CLI temperature control is unavailable: requested adapter temperatures are recorded but are not applied. Existing system/user strings are concatenated into CLI stdin, which differs from API message-role serialization. The saved `actual_model` field names the requested alias; a server-resolved model revision is unavailable. This experiment cannot estimate a temperature treatment effect or a Qwen-to-Luna effect.

The ten-post development panel includes seven previously diagnosed body posts and three title-only Arctic Shift posts, nested parents, and codebooks of 19, 28 and 32 topics. Payloads are deterministic independent printable strings assigned by post ID; the primary cell has eight UTF-8 bytes (64 storage bits), not a claim of 64 bits of uniform random entropy. There is no dictionary-excerpt selection. Compression and transport overhead are included in planning.

| Original UTF-8 bits | Fit within 8 carriers | Fit within 12 | Fit within 20 |
| ---: | ---: | ---: | ---: |
| 32 | 6/10 | 9/10 | 10/10 |
| 64 | 0/10 | 7/10 | 10/10 |
| 128 | 0/10 | 0/10 | 8/10 |

The primary 64-bit/20-carrier cell freezes one retry after the initial attempt, one classification call per candidate, at most 800 CLI calls and 180 seconds per invocation. The gate requires at least 8/10 exact messages, zero observed silent mismatch, no private receiver inputs and no budget overrun. Three failed messages make that gate unreachable, so collection stops for futility. Unattempted posts remain unattempted.

The first directory, `luna10_20261003`, is an invalid harness canary: the CLI adapter lacked `last_call_metadata`. It failed before receiver execution, was preserved, and was replaced by a newly frozen directory after a regression test and repair. Do not count that engineering failure as a method attempt.

The corrected run is [luna10_20261003_v2](../../metrics/recovery_development/luna10_20261003_v2/manifest.json), signature `c236b26a05589c5c0504fb3234d63c3c37b7bcf92f36a572afc13494ce407847`. Its frozen source archive verifies 270 files against the manifest. Supplemental runtime provenance records dependency versions, the cached MiniLM revision and weight/tokenizer hashes; it was collected after launch and does not amend the original freeze. No-payload controls, naturalness judgments and baseline comparisons are outside this run.

Prepared pretty-printed UTF-8 contexts total 8,035,483 bytes across the ten assigned posts, including research and ordered codebooks. This is storage accounting, not a measured synchronization protocol. Search/acquisition and codebook extraction were reused from saved inputs; their fresh costs are excluded. Those exclusions are recorded in `setup_accounting.json` rather than treated as zero cost.

```powershell
uv run python scripts/run_recovery_development_pilot.py --run-dir metrics/recovery_development/luna10_20261003_v2 --limit 10
uv run python scripts/summarize_recovery_development_pilot.py --run-dir metrics/recovery_development/luna10_20261003_v2
```

The runner rejects source/settings drift. After a source refactor, the archived runner and frozen sources are the experiment version; do not silently resume using changed code.

## Development outcome and decision

The frozen run stopped **no-go** at its third unsuccessful message. Four of seven attempted messages recovered exactly; three remaining assigned posts were unattempted. All seven attempted messages completed generation. Two failed CRC and one could not reconstruct a valid compact framed stream. The three unattempted cases are the title-only posts, whose live feasibility remains unmeasured.

There are 73 completed carriers and four wrong classifications, all with the target in the shortlist. Each wrong classification has a recorded sender response to the identical serialized request that selected the intended index. Wrong frame indices are 5 on sample 1, 5 on sample 2, and 2/6 on sample 6 (zero-based). No private audit field was found in receiver inputs; the declared plain transform is public metadata. No silent mismatch, hidden format character, mojibake marker or model tool invocation was observed in the valid run.

Cost is 372 CLI calls: 299 sender-side calls, including rejected candidates and verification, plus 73 receiver calls. The CLI reports 7,525,935 input tokens, of which 5,521,152 are cached, and 12,613 output tokens. These include CLI overhead and are not directly comparable to an API-only prompt count. Saved carriers contain 2,577 visible words. Summed attempt time is 55.0 minutes. The largest emitted bundle is 12 carriers; the longest invocation is 23.082 seconds. The frozen 20-carrier, 800-call and 180-second limits were respected. The invalid canary's two CLI calls are additional harness cost, outside these valid-run counts.

The complete stage accounting is [analysis.json](../../metrics/recovery_development/luna10_20261003_v2/analysis.json). This is a stopped engineering development result, not a fixed-size 4/10 or 4/7 reliability estimate. It cannot be pooled with Qwen's source-excerpt batch or interpreted as a model/temperature improvement.

Return to selection agreement before another live campaign. The next treatment should address semantic ambiguity and repeated-classification disagreement while holding model/backend, payload assignment and budgets fixed, with capacity loss measured before generation. The existing reply-chain restriction and distinct-angle pruning are candidates, not established repairs. Do not start the untouched 25-post or 400-post campaign, a new paired baseline, or naturalness judgments on this no-go treatment.

## Manuscripts and checks

Both language versions now distinguish the shared-state receiver contract, historical audit reconstruction, source-excerpt live recovery, offline transport and selection capacity. They include an evidence chronology, classification-stage chart, scoped conclusion and closest-mechanism comparison. LLM-Stega's keyword mapping and extraction-feedback rejection overlap was checked against its [primary paper](https://arxiv.org/html/2404.10229v1). The local OPPRESSION codec adapts [author code pinned at 26a68a54](https://github.com/Stego-Punk-Lab/OPPRESSION/blob/26a68a54ad84a6ae929510cb06a922fb8b5dbe4a/Tree_Node/node_id_tree.py); it supplies compression, while reply/topic selection supplies this prototype's carrier.

New numerical macros and the chart share `project_paper/common/data/october_recovery_evidence.json`, including the diagnosis artifact hash. Build with:

```powershell
uv run --with matplotlib==3.10.7 python scripts/build_recovery_evidence.py --diagnosis ../stego-side-wing/metrics/recovery_diagnosis/oppression25_20261003/report.json --development-analysis ../stego-side-wing/metrics/recovery_development/luna10_20261003_v2/analysis.json
./scripts/build-en.ps1
./scripts/build-ar.ps1
```

The 7/25 convenience-batch recovery estimate has a 95% Wilson interval of 14.3–47.6%; it is not a representative population estimate. Both abstracts retain their existing text. Five prompt blocks per language were preserved exactly in appendices, together with four repeated worked figures; the main evaluation keeps one example and the principal result table. Historical judge-figure provenance, human rating and bundle steganalysis remain later work.

The full backend suite passes: 907 passed, one skipped, one existing dependency warning. Repository-wide Pyright reports 104 existing errors. The changed configuration/decoder and experiment scripts pass targeted Pyright and Ruff. English and Arabic XeLaTeX builds succeed; revised tables, diagrams, chart and numeric direction were visually inspected. Existing unrelated font/layout warnings remain.
