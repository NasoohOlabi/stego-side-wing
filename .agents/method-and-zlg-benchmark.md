# Method, ZLG Baseline, and ASUS GPU Workflow

## Host layout (canonical)

This entire workspace (`D:\Master\code\stego`) runs **on the ASUS GPU desktop**.
Do not SSH to a remote `asus` host, open an SSH tunnel for `:9000`, or use the
old paths `D:\Master\code\zero-shot\zero-shot-GLS` /
`D:\Master\code\stego-side-wing`. Those describe the pre-move OMEN→ASUS split.

| Role | Path / URL |
| --- | --- |
| Our method + runners | `D:\Master\code\stego\stego-side-wing` |
| Live ZLG service | `D:\Master\code\stego\zero-shot-GLS` |
| Vendored codec reference | `D:\Master\code\stego\tmp_zero_shot_gls_official` |
| LM Studio | `http://127.0.0.1:8081` |
| llama-server (ZLG) | `http://127.0.0.1:8090` |
| ZLG `/hide` + `/reveal` | `http://127.0.0.1:9000` |

## Our method: visible selection channel

`stego-side-wing` hides a payload by selecting ordinary visible linguistic
choices rather than inserting invisible Unicode or modifying token sampling.
For a source post, the payload selects a target parent/comment and an angle.
The candidate engine generates or revises a visible reply, then accepts only a
candidate whose angle can be decoded from it. `ReceiverPipeline` locates the
parent context and decodes the candidate angle using the same codec contract.

Key implementation boundaries:

- `src/workflows/pipelines/stego.py` orchestrates the sender.
- `src/workflows/pipelines/receiver.py` rebuilds context and decodes.
- `src/workflows/utils/stego_codec.py` is the shared sender/receiver contract.
- `src/services/zlg_comparison_service.py` runs the official-baseline lane.

In the current lossless selection mode, recoverable capacity for one frame is

```text
floor(log2(comment choices)) + floor(log2(tangent choices))
```

This is intentionally lower than the physical index width when a choice count
is not a power of two: only uniquely decodable selections count. Larger
payloads require multiple independently recoverable frames/carriers. Do not
claim padding or aliased bit patterns as useful payload.

## Comparison design

The vendored reference implementation lives in `tmp_zero_shot_gls_official`
(sibling of `stego-side-wing`); do not modify it for normal project work. Live
benchmarks call the versioned HTTP service in sibling `zero-shot-GLS`, which
must preserve the official token-probability hide/extract behavior—not a
generic text-generation endpoint. ZLG embeds bits across generated tokens, so
it has a different and potentially much higher capacity profile than this
selection channel. See
[`docs/zlg_endpoint_capacity_spec.md`](../docs/zlg_endpoint_capacity_spec.md)
for the service contract and accounting requirements.

Use the paired publication runner for research-grade comparisons:

```powershell
uv run python scripts/run_publication_benchmark.py `
  --manifest <frozen-manifest.json> `
  --angles-dir metrics/benchmark/prepared_angles `
  --run-dir metrics/benchmark/runs/<run-name> `
  --stage pilot `
  --comparison-mode capacity_matched `
  --zlg-server-url http://127.0.0.1:9000
```

`capacity_matched` sends the same useful payload to each method. Use
`max_capacity` only as a separate capacity experiment, never as evidence that
one method is more fluent at equal payload. Keep failed generations and decode
failures in the attempt data; report both intention-to-treat and
successful-output-only results. With `--stage pilot`, the runner evaluates the
first 25 frozen posts; `--stage auto` expands to all 100 only after its
predeclared gate passes. A normal run requires a clean worktree, a manifest of
at least 100 unique posts, and matching frozen angle hashes.

## Run the GPU ZLG service (on this machine)

Work from the live service checkout:

```powershell
$ZlgRoot = 'D:\Master\code\stego\zero-shot-GLS'
Set-Location $ZlgRoot
```

Start `llama-server` and the ZLG API (see `start_llama.bat` / `start_stego_api.bat`,
or the protocol in [`STEGO_API_SERVER.md`](../../STEGO_API_SERVER.md)). Verify:

```powershell
Invoke-RestMethod http://127.0.0.1:9000/health
```

Run paired benchmarks from this local `stego-side-wing` checkout with
`--zlg-server-url http://127.0.0.1:9000`. Supply
`--zlg-server-version <commit-or-image-digest>` if `/health` does not return a
version.

The single RTX GPU cannot cold-load both LM Studio’s 9B and ZLG’s 9B at once.
Unload LM Studio before bringing up `:8090` + `:9000`, and vice versa.

Before any long run, record the Git revision in `zero-shot-GLS`, model
identifier, service version/digest, GPU configuration, and exact command. The
benchmark requires `/health` to identify the loaded model and a service version
(or an explicit `--zlg-server-version`). Keep `attempts.jsonl`, summaries,
manifest, and `zlg_server_identity.json` together under the local run directory
before opening them in `stego-results-viewer`.

## Independent recovery pilot

Payload-recovery evidence that is not audit-assisted comes from:

```powershell
uv run python scripts/run_independent_recovery_pilot.py --probe-zlg
```

The runner freezes a small offline context, encodes with the lossless multi-frame path, and decodes with `ReceiverPipeline.run_multi_frame`. The receiver gets the shared snapshot, the shared codebook, and the caller-supplied frame order. It does not get sender audit bits, the selected angle index, or the compressed payload. The offline classifier is exact tangent match, not the production LLM decoder. `--probe-zlg` checks `http://127.0.0.1:9000/health` and, only when that responds, runs one visible-text reveal that omits sender token IDs. It does not start llama-server. A successful offline pilot is not a payload-recovery advantage over ZLG. Historical audit-assisted rows stay labeled as they were.

Artifacts land in `metrics/independent_recovery_pilots/<signature>/` as `manifest.json`, `report.json`, `public/`, and `sender_private/`. The signature covers the frozen manifest. `sender_private/` is not a receiver input.

## Metrics: what they mean

| Metric | Interpretation | Reporting caution |
| --- | --- | --- |
| Useful recovered bits / bits per word | Verified hidden information and efficiency | Count only payload recovered by the real receiver; show failures separately. |
| Generation success and exact recovery | Reliability of producing and decoding a carrier | Failure is method performance, not missing data. |
| Perplexity | Causal-LM predictability proxy | It is not human-likeness; report median and token-weighted values alongside a mean when possible. |
| KL / JSD | Unigram distribution shift from matched post or corpus | Strongly affected by comment length, vocabulary sparsity, smoothing, and corpus leakage; use length-matched held-out controls. |
| BLEU / ROUGE / BERTScore | Lexical/semantic similarity to a selected human reference | An open-ended Reddit reply has many valid answers, so these are proxies, not naturalness ground truth. |
| G-Eval and thread-grounded factuality | Judge-scored quality and support by thread evidence | Cache prompts/model/version, randomize paired order, and treat factuality as thread evidence—not canonical FActScore. |
| Synthetic detection rate | How often a blinded judge or detector labels output synthetic | Preserve the exact protocol and aggregate by source post; lower is preferable. |
| Passive-detector ROC-AUC | Classifier separability of human and stego text | Split by source post to prevent carrier leakage across train/test; 0.5 is chance-level. |
| Robustness recovery | Decode success after deletion, substitutions, reorder, paraphrase, or context mutation | Attack with the real corresponding receiver and retain attack settings. |

Report synthetic-detection rate and passive-detector ROC-AUC separately. The
former is a rate from a fixed detection protocol; the latter measures a
classifier's separability, where 0.5 is chance-level. Both must be split or
aggregated by source post to avoid carrier leakage.

The current historical audit is `docs/reports/zlg-benchmark-audit-2026-07-26.md`.
It covers 304 accepted pairs aggregated into 47 independent post clusters. In
that artifact, ZLG led on conditional capacity, GPT-2 perplexity, KL/JSD, and
unadjusted G-Eval; our method had lower synthetic detection. These are not
final general claims: the arms had unequal trial structure, our outputs
repeated across trials, and several metrics are length-confounded. Prefer a
fresh symmetric, frozen-manifest rerun.

The sample-level audit is `docs/reports/zlg-sample-audit-2026-07-27.md`, with the
measured baseline dossier in `docs/reports/zlg-baseline-weaknesses-2026-07-27.md`
and reproducible statistics from `scripts/audit_paired_sample_artifacts.py`. It
corrects the capacity figure: the enrichment step in
`scripts/build_zlg_method_comparison_dataset.py` reads a post snapshot without
`angles`, so the stored `selection_bits` covers only the comment channel.
Corrected post-clustered recoverable capacity for that run is **18.66
bits/comment, not 10.66**. Quote the corrected figure, and do not read
`selection_bits` from that artifact until the enrichment defect is fixed.
