# Project WREN: make decodable replies belong in the conversation

Date: 2026-09-19. Status: experiments in progress on `project-wren-j1-standout`. Answers with evidence: [answers.md](../reports/project-wren/answers.md). Frozen J1 remains 126/244 vs 69/244.

## My assessment

Your method has a real disadvantage under the frozen J1 protocol. I independently reproduced **126/244 detections, 51.6%, versus ZLG's 69/244, 28.3%**. The paired difference is 23.4 percentage points, with a post bootstrap 95% interval of 15.2 to 31.1 points. This is too large to dismiss as sampling noise within this evaluation. It remains a result about one judge and a selected set of r/news outputs.

My leading explanation is a conflict between what the channel needs and what a normal reply needs. The channel asks a short comment to express a predetermined semantic distinction clearly enough for a decoder. A normal reply can be partial, implicit, narrow, or dependent on its parent. The generator often resolves that conflict by writing a small opinion essay: an emotional opening followed by a broad explanatory conclusion. That form can be fluent, topically identifiable, and easy to decode while still being conspicuous.

There is a more concrete upstream concern. The implementation can select a parent and an angle from a post-wide codebook without establishing that this particular combination supports a natural reply. Some inspected outputs follow their angle while barely answering their actual parent. Adding slang cannot repair that mismatch.

**I would first test simpler initial writing instructions and parent-compatible angles, while measuring the cost in exact recovery.** I would keep candidate generation and receiver verification, but make the codebook easier to express naturally before demanding stronger signals from the prose. I would not start by disabling sharpening: 237/244 final outputs were accepted as drafts and already had 51.9% detection. Only seven final outputs came from sharpening.

WREN is a code name, not a new method claim. The experiments below are designed to find which part of this assessment is wrong before changing the architecture.

## What I verified

The [read-only audit](../reports/project-wren/audit_j1.py) and its [saved evidence](../reports/project-wren/evidence.json) accompany this plan. The evidence contains artifact hashes, all aggregate results, source-file hashes, and 17 sample dossiers. Twelve samples were selected deterministically across all four paired outcomes, with five additional illustrative cases declared separately. These samples are qualitative evidence, not an unbiased prevalence estimate.

Run from `stego-side-wing`:

```powershell
python docs/reports/project-wren/audit_j1.py
```

The script reads saved files and prints JSON. It makes no network or model calls. It asserts the historical counts and validates the joins. It is a reproduction check, not a test that a future fix must preserve a bad detection rate.

Verification completed for this handoff: the audit replay exactly reproduced the saved evidence, every local link in this plan resolved, and a separate task-level check confirmed all 284 empty BARB/control inserts. Production source and prompts were not edited.

| Check | Observed result |
| --- | --- |
| J1 task/judgment/key joins | 488 unique tasks, complete joins, embedded answers agree with the standalone key |
| Text and slate parity | All 488 inserted texts match paired rows after trimming outer whitespace; both arms share nine distractors and insertion position |
| Judge | `gpt-5.6-luna`, high reasoning, all 488 tasks |
| Paired outcomes | 84 ours-only detected, 27 ZLG-only detected, 42 both detected, 91 neither detected |
| Paired exact McNemar test | Exploratory two-sided p = 5.46e-8; assesses this frozen comparison, not the causal explanation |
| Same posts, both inserts at length ranks 4 through 7 | Ours 55/105, 52.4%; ZLG 33/105, 31.4% |
| Acceptance provenance | Draft 123/237 detected; context sharpening 3/7 detected |
| Saved encoder style | `natural` on 244/244 exact source-text matches |

The middle-rank analysis improves on the earlier note's separate 178-post and 135-post slices by using the same 105 posts. It still is not a length intervention or exact length matching.

The source campaign records commit `7d9a618d2e274371641e3a3e078b4db7e374504c` with a dirty worktree. Current source inspected here is backend `3e521ae089a208377f873c635b9922eab84b283f`, viewer `2e46ee1f51835a9215f6dd46d89625ff940ad7af`, and live ZLG checkout `e87a1d9fd25acdca2bf6e2048298af3ee03f9895`. Current code explains plausible mechanisms; it does not establish the exact historical prompt bytes. Recover those from saved prompt logs before a historical replay.

The [August judge report](../reports/2026-08-29-independent-llm-judge-results.md) states the selection rule: first complete pair per post with a globally unique ZLG output, yielding 244 posts from a 339-post source pool. The other 95 posts are excluded. This is conditional fixed-text evidence, not the performance of every attempted transmission.

## Why the architecture can produce this behavior

| Stage | Selection-channel method | ZLG lane | Consequence to test |
| --- | --- | --- | --- |
| What the payload controls | Parent/comment selection and semantic angle | Choices among generated tokens through the stego codec | Ours imposes a semantic destination; ZLG need not announce an angle |
| Writing context | Selected chain, post, angle, source quote, research match | Example comments; current HTTP prompt asks for one more sentence in the same voice | Example continuation may match local register better than an instruction-heavy reply task |
| Acceptance | Exact strict angle decode plus contextuality gates | Hide/reveal verification and output-quality checks | Each system changes the distribution of surviving outputs differently |
| Capacity | Finite recoverable parent and angle choices | Token-level capacity | Fewer angle choices may improve fit at a real capacity cost |

Implementation references: [sender](../../src/workflows/pipelines/stego.py), [candidate engine](../../src/workflows/pipelines/stego_candidates.py), [codec](../../src/workflows/utils/stego_codec.py), [context gate](../../src/workflows/pipelines/stego_contextuality.py), [LUCID codebook](../../src/workflows/utils/lucid_tangent_db.py), [angle preparation](../../src/workflows/pipelines/gen_angles.py), and [ZLG integration](../../src/services/zlg_comparison_service.py). The upstream ZLG paper describes in-context learning as part of its approach; our local prompt, model and service settings are additional experimental choices. [Lin et al., NAACL 2024](https://aclanthology.org/2024.naacl-long.289/).

Four details deserve direct experiments:

1. The current natural prompt explicitly asks for writing that is "grounded, and reflective" and requires subject, action, and emotion. It also tells the model to turn a distant angle into a generic cue. Those instructions plausibly encourage the repeated emotional-opening and broad-conclusion form. The [prompt configuration](../../config/workflow_llm_prompts.json) is evidence of the current instruction, not proof that any one sentence caused the historical result.
2. `parent_context_text` combines top-level comment bodies. The LUCID builder uses that combined text as parent context. Its `reply_expressible` check tests for nonempty token sets in subject, relation and cue; it does not demonstrate that a person could naturally express the intent in the selected parent conversation. The codec then selects from the post's angles. Post-level relevance can therefore pass while a particular parent-angle pair is poor.
3. The contextuality gate includes the angle and research match in its support vocabulary. A word can count as supported because it occurs in the supplied angle, without belonging naturally in the parent exchange. Current generic-tone checks catch a short list of phrases, not an abstract rhetorical structure.
4. Candidate selection sorts accepted candidates using context support and then group/candidate indices. It has no measured objective for matching the local distribution of human replies. The sender's decoder receives carrier text and angles, without an explicit parent-context argument. That may favor self-contained angle statements. A decoder-context change would require receiver parity, not a sender-only adjustment.

Conceptually, accepted text comes from generation conditioned on a chosen angle and on passing the decoder. Neither condition guarantees the human reply distribution for that parent. Even a perfect natural-language generator cannot make every arbitrary parent-angle combination equally plausible. This is a hypothesis about the source of distribution shift, not a security theorem.

## Samples that changed my view

Full texts, slates, selected angles, parents and judgments are in the evidence attachment. These examples were inspected as saved artifacts, not regenerated.

| Post | What is visible | What it suggests, with its limit |
| --- | --- | --- |
| `1lqu69t`, Everglades detention center | Ours says, "It feels like we are just spinning wheels by assuming opposition inevitably creates enemies without looking at the actual outcomes of these policies." The selected angle is a critique of that logic. Humans discuss tents, FEMA money, heat and political outrage. Ours is caught. | The output follows an analytical task more than a conversational act. There are specific details available; adding one mechanically may still leave the same analytical shape. |
| `1mnnv15`, Uvalde records | Parent: "Where 21 people were murdered". Angle: critique whether geography dictates morality. Ours ends, "geography shouldn't define how we treat victims or hold people accountable." Both arms are caught; ZLG contains a survey widget. | The strange geography turn has a concrete origin in the chosen angle. This is stronger evidence for angle pressure than simply calling the prose polished. |
| `1lqc72m`, Columbia accreditation | Parent discusses the endowment-per-student ratio. Angle concerns Columbia replying with a SYBAU meme. The output follows the meme and adds "an endless cycle of bureaucratic drama." Ours is missed. | A parent-angle mismatch can coexist with a J1 miss. This is an architectural counterexample to treating misses as evidence of good conversational fit. |
| `1moamim`, disease at a detention center | Parent makes a Lord of the Rings joke about Florida mosquitoes. Ours recommends ventilation and hygiene. Both arms are caught. | Topic relevance and reasonable advice do not necessarily preserve the conversational act. |
| `1luclxs`, airport footwear | Ours says "Honestly, the real cost-benefit analysis..." and is missed; the judge selects a human's Texas REAL ID tangent. | The proposed rhetorical tell is not sufficient for detection. Slate competitors matter. |
| `1lxjls6`, Grok | Ours is caught for an abstract anti-woke thesis. ZLG says "Continue the discussion on Facebook by posting a comment" and is missed. | The judge can miss obvious boilerplate. ZLG's lower J1 rate is real under this protocol, but it is not a blanket endorsement of its outputs. |

I would describe the recurring form as a strong candidate explanation. I would not call it the established cause. The current dashboard goes beyond what the evidence warrants in several places:

- High confidence on wrong answers does not rule out guessing or establish calibration.
- A human receiving the judge's vote does not prove that our inserted comment was also suspicious, or that J1 understates the between-method gap. Pointwise scores or changed slates are needed.
- A feature common among humans can still matter in combination with other features. Human reply markers alone do not refute a parent-context effect.
- A fifteen-character minimum does not rule out short fragments. The actual length measurements are the useful evidence.
- The previous hedge-then-thesis claim comes from a small qualitative sample. Its own report states it was not a validated corpus-wide classifier.

Keep the historical numbers. Treat these explanation changes as proposed editorial corrections after review, not changes made by this task. Prior analyses: [length](../../../stego-results-viewer/docs/docket/research/j1-length-and-slate-composition.md), [reply shape](../../../stego-results-viewer/docs/docket/research/j1-reply-shape-hypothesis.md), [adversarial sample read](../../../stego-results-viewer/docs/docket/research/j1-adversarial-sample-read.md).

## Existing BARB evidence: useful, but the headline is misleading

BARB already asks for a concrete detail and a pointed emotional reaction. Reuse it as an experimental comparator before inventing another elaborate prompt.

I checked `metrics/experiments/barb/runs/barb_campaign_500_20260808`. It includes 500 pairs over 167 distinct posts. Its J1 tasks include **100 empty balanced inserts and 184 empty BARB inserts**. Only 3 and 7 of those empty slots were identified. Counting them in a stealth denominator rewards failing to emit text.

| Historical slice | Balanced detection | BARB detection |
| --- | --- | --- |
| All 500 tasks per arm, including empty inserts | 237/500, 47.4% | 166/500, 33.2% |
| Nonempty outputs within each arm | 234/400, 58.5% | 159/316, 50.3% |
| Same 279 pairs with both outputs nonempty | 160/279, 57.3% | 138/279, 49.5% |

The historical comparison summary records success/recovery at 80.0% balanced versus 63.2% BARB. These are descriptive historical values with repeated posts and selection effects, not evidence that a prompt-only change will improve the clean 244-post result. The main J1 dataset audited above has nonempty, matched texts throughout; the empty-insert problem is in this BARB comparison.

## Ranked hypotheses and experiments

Every experiment retains the original J1 definition as its primary detection endpoint. Alternative prompts and displays get separate names and separate results. All numbers below are proposed design choices, not completed experiments.

### W0. Establish a trustworthy experiment record

Owner scope: judge runner and offline accounting. Complete before new judging.

- Create immutable experiment directories and content-addressed task identities. Current `_task_id` in [run_codex_judge.py](../../scripts/run_codex_judge.py) includes pair, method, metric, template/schema hashes and model, but omits rendered content, slate seed and repeat ID. Changing text or slate inside a resumed directory can silently reuse an old judgment. Include rendered-prompt hash, protocol version and repeat identifier; record resolved model identity. This is a future-experiment hazard, not evidence that the audited J1 keys are wrong.
- Preserve task inputs with structured candidate arrays and explicit boundaries. Embedded `Comments:` and numbered text in a ZLG output already confused a previous parser. Verify ten candidates, exact inserted text, no duplicate human/insert text, private answer keys, and paired distractor parity.
- Separate empty output, generation failure, malformed output, receiver failure, judge failure, and successful carrier. J1 is undefined for no carrier. Keep all attempts in reliability denominators; report malformed emitted carriers rather than silently discarding them.
- Reconcile historical J4 task content before reusing it as a guardrail. Its separate answer-key file disagrees with some embedded judgment answers, as documented in the docket. Do not join new data using that stale key.
- Capture the actual rendered generator prompt, model/backend/quantization, sampler, payload, codebook and context hashes, all candidates, reasons for rejection, costs, and real receiver output. Saved audit-assisted full payload recovery is not proof that those bits traveled through the visible channel.

Done when changing one candidate, slate position or judge repeat produces a new task ID, an unchanged task resumes correctly, empty carriers cannot improve a stealth score, and the historical audit still reproduces the frozen results. These are focused regression tests worth writing.

### W1. Separate generation style from semantic payload pressure

Priority: highest. Hypotheses H1 and H2: the instruction package itself produces the recognizable form, and target-angle conditioning adds further distortion.

On 48 development posts, fix parent, codebook, model, temperature and generation budget. Run a small factorial comparison:

| Writing treatment | No target angle, no payload | Original payload-selected angle with exact receiver verification |
| --- | --- | --- |
| Existing natural instructions | G0 | G1, baseline |
| Minimal parent-reply instructions | G2 | G3 |
| Same minimal instructions plus three disjoint human style examples | G4 | G5 |

The minimal treatment removes the mandatory reflective/subject-action-emotion recipe and requests one local conversational act. Let the post and parent determine whether the act is a correction, question, joke, agreement or reaction. Hold output parsing, model settings and candidate count fixed. Style examples come from a frozen separate pool matched by community and reply depth; they cannot be J1 distractors, target references, or copied candidate text.

Add existing BARB as one diagnostic payload-bearing arm, with its original gate state recorded. If budget is tight, run G0-G3 first and unlock G4-G5 and BARB after that comparison.

Score first drafts and final accepted outputs separately. The no-payload arms are diagnostic controls, never competitors in the steganographic performance table. If G0 is already highly detectable, the writing setup is a major problem. If G0 is much lower than G1 under otherwise matched settings, target-angle pressure matters. If G3 improves J1 but loses recovery, move to W3 instead of accepting a weaker channel. G4 versus G2 isolates example conditioning.

Done when the factorial contrasts, exact recovery, failure types, costs and blind rhetorical annotations are reported for every arm. A before/after showcase without those controls is incomplete.

### W2. Test sentence structure, not the judge's explanation of itself

Priority: high. H3: broad conclusions and emotional framing cause part of the signal beyond an opener token or length.

On 48 diagnostic posts, produce four versions of each saved carrier: original, opener-only edit, meaning-preserving structural edit, and length-only edit. Hold the intended angle and supported claims fixed. The structural edit changes the conversational act and clause organization without adding facts; match original length within a preregistered tolerance, initially three words. The length-only edit preserves the broad rhetorical structure. Log cases where the requested separation cannot be achieved rather than forcing an unnatural rewrite.

Blind annotators to method, J1 outcome and treatment. Label emotional opening, broad conclusion, parent response, supported specificity and conversational act. Use two independent annotators on at least 60 texts, including human controls, and adjudicate disagreements before estimating feature prevalence. Labels identify a construct; they do not prove its causal role.

Run the receiver on every edit before acceptance. Keep both all-edit detection and joint detection/recovery outcomes so discarding edits that lose the angle cannot create a false win. A structurally edited text that no longer decodes diagnoses a tradeoff, not a fix. These post-hoc edits test a mechanism; successful edits still need reproduction through the sender.

Prediction: structural edits reduce detection more than opener-only and length-only edits. Failure to beat those controls downgrades the sentence-structure explanation.

### W3. Make the angle codebook compatible with the actual parent

Priority: high; run after the W1 pressure comparison. H4: the codebook contains distinctions that are plausible somewhere in the post but unnatural in the chosen reply.

First perform a blind audit of 80 development parent-angle pairs, including hits and misses. Distinguish post relevance, parent relevance, and whether the distinction can be expressed in one ordinary reply. Check actual selected parents, not the concatenated comment corpus. Lexical overlap alone is not a semantic relevance label.

Compare current post-wide codebooks with frozen parent-specific codebooks at 8, 16 and 32 angle entries where feasible. Build entries around observable conversational distinctions, not instructions such as "analyze", "explore" or "evaluate" sliced into subject/relation fields. Keep supported external knowledge separate from evidence that a reply belongs under this parent.

Freeze eligibility, ordering and codebooks before consuming payload bits. Start with a fixed power-of-two quota per eligible parent so capacity remains easy to audit. If there are C eligible parent choices and K angle choices for each, count only `floor(log2(C)) + floor(log2(K))` uniquely recoverable bits under that codec. If a later design enumerates M valid parent-angle pairs, it needs a shared deterministic enumeration and a new codec with at most `floor(log2(M))` fixed-width bits. Do not silently substitute that accounting into the old codec.

Sender and receiver must reconstruct the same codebook from allowed shared context, with stable IDs and matching hashes. Do not pick an easier angle after seeing the payload or rejection unless the mapping explicitly permits it. An underfull parent fails the eligibility rule and remains in coverage accounting.

Report both same-carrier capacity curves and a separate equal-useful-payload comparison. If smaller codebooks require more comments, report total comments, words, latency and bundle detectability. A lower per-comment J1 rate can still cost more exposure per message.

Prediction: parent-compatible angles lower detection and improve direct parent response at similar decoder accuracy. If only reducing bit rate helps, the result is a capacity/stealth tradeoff, not a free improvement.

### W4. Measure how acceptance changes the generated distribution

Priority: medium, using saved traces first. H5: decode filtering or deterministic candidate order amplifies the stylistic signal.

Log every draft in generation order, decode outcome and rejection cause. Compare the first draft, a fixed seeded random draft, all exact-decodable drafts, the existing selected draft, and a seeded random selection among accepted drafts. Keep the same generated candidate pool and budget for selection comparisons. Cross-validation against the payload remains mandatory for an emitted carrier.

Annotate and judge a balanced subset before and after acceptance. If accepted candidates are more detectable than the original pool, filtering contributes. If first and third candidates differ and random accepted selection helps, order is relevant. These comparisons do not establish causality where text and decode success change together; W1 and W3 supply the interventions.

Keep sharpening as a separately randomized secondary ablation on attempts eligible for it. Its low final-output share rules it out as the sole explanation for this historical corpus, but repeated drafting and rejection can still matter. Disabling it may reduce yield.

Optional extension only if the traces support it: provide the same actual parent context to both sender-side verification and the real receiver, then test whether implicit replies become recoverable without extra prose. Never give the sender verifier context unavailable to the receiver.

### W5. Test whether the J1 result survives reasonable measurement changes

Priority: medium; independent of changing the generator.

- Rejudge identical frozen text on 48 posts using three independently sampled, paired distractor sets. Counterbalance insertion positions and repeat one unchanged task to estimate judge variation. Do not select the easiest slate for publication.
- Preserve original J1 as primary. Add a distinct parent-aware protocol where every candidate has comparable parent/ancestry information, including human candidates. Showing a parent only for our insert would reveal its identity.
- Add pointwise human-versus-generated scoring with a threshold frozen on separate development human data, plus all-human controls. A forced-choice all-human slate measures which human is selected, not a binary false-positive rate. An abstention-capable task is a different protocol.
- Compare the original "ignore length or polish" instruction with a clearly versioned unconstrained authorship-detection prompt. Neither result replaces the other. A warden can use polish; an experiment that forbids it is measuring a narrower task.
- Use the historical judge configuration where available and one fixed independent model family. Run clean isolated judge sessions with only task context; no workspace tools or answer access. Preserve exact resolved model versions and prompt hashes. Report disagreement rather than pooling judges into extra independent samples.

LLM judging research documents position, verbosity and self-preference biases. It motivates these controls but does not show which bias caused this J1 result. [Zheng et al., 2023](https://arxiv.org/abs/2306.05685).

Done when the method difference has uncertainty estimates across posts, slates and judges, and the parent-aware result is clearly separated from original J1. Do not change the detector to make the method look better.

### W6. Confirm one candidate on unseen posts and real decoding

Use the existing 244-post corpus for diagnosis only. Freeze development and test membership by source-post ID, with related articles and duplicate threads grouped together. Development examples, prompt examples, codebooks, judge calibration and final test posts must not overlap in ways that reveal test text.

After the 48-post screen, take at most two promising treatments to 120 development posts. Select one treatment using the predeclared joint criteria below. Then lock code, prompts and analysis before generating a new 400-post confirmatory set. Use the same payload schedule and attempt budget for baseline, selected treatment and ZLG. Distinguish the practically deployed system comparison from a same-model/settings mechanism comparison; sharing a model family name does not establish identical weights, quantization or generation behavior.

Use two payload seeds per post if affordable, aggregated at the post level. Judge one prespecified slate per seed as primary; repeated slates belong to sensitivity analysis. Start with a generation canary before allocating the full GPU run. This host has one GPU: follow the [method and benchmark guide](../../.agents/method-and-zlg-benchmark.md) and switch LM Studio and llama-server sequentially.

For a 10-point paired difference with roughly 40% discordance, a simple normal approximation suggests about 314 independent posts for 80% power at two-sided 5%. Four hundred is a planning choice, not a promise of adequate precision for every endpoint. Use development discordance to freeze a simulation-based sample-size calculation before opening the test set. Do not extend the run opportunistically after seeing a p-value.

Proposed success criteria, to approve before running:

| Endpoint | Gate |
| --- | --- |
| Primary J1 improvement | At least 10 percentage points lower detection than the rerun baseline, with paired 95% interval excluding zero |
| Cross-judge robustness | Improvement direction agrees on the independent judge; disclose magnitude and interval for each |
| Real exact recovery per attempted message | Point loss no worse than 3 points; lower 95% bound of treatment-minus-baseline above -5 points. Otherwise inconclusive or rejected |
| Payload | Same verified useful bits in the equal-payload comparison; include framing, codebook communication if required, all carriers and attempts |
| Conversational quality | No more than 0.25-point J5 mean loss or 5-point attribution loss; report human-rated parent fit on a blinded subset |
| Practical cost | Report attempts, tokens, latency, codebook preparation and carrier count; initial budget ceiling twice the baseline generation cost |
| ZLG comparison | Report paired difference; reaching within 5 points of ZLG is an aspirational secondary target, not a claim based on the old 28.3% |

The quality and cost limits are research choices, not established constants. If intervals cannot establish a gate, say inconclusive. Report all randomized attempts, emission rate, exact recovery, conditional J1, and joint probability of emitting an exactly decodable carrier that J1 misses. The last quantity is protocol-specific utility, not security. For multi-carrier messages, require complete recovery and separately define bundle-level detection.

Use paired post bootstrap intervals and a paired binary test where appropriate. Keep all seeds, judges and slates within the post cluster. Apply Holm correction to multiple confirmatory treatment contrasts if more than one is retained; label the exploratory W1-W5 searches as exploratory. Publish failure counts and selection rules alongside successful-text examples.

## Handoffs after review

These are bounded assignments for agents the researcher starts later. No agents were started for this investigation.

| Assignment | Inputs and scope | Required deliverable |
| --- | --- | --- |
| WREN-1, measurement | W0 and W5; judge runner, slate builder, historical BARB accounting | Reproduction report, isolated experiment runner with content identities, protocol fixtures and judge budget |
| WREN-2, writing mechanism | W1 and W2; source samples, saved prompt logs, existing BARB variant | Exact proposed prompt diffs, arm manifest, annotation rubric, pilot results with real recovery |
| WREN-3, codebook and receiver | W3; actual selected parents, codebook builder, codec and receiver | Parent-fit audit, capacity calculation, sender/receiver parity tests and isolated candidate implementation |
| WREN-4, acceptance and confirmation | W4, then W6 after the other reports | Candidate-trace audit, preregistered analysis, cost/recovery tradeoff and final go/no-go recommendation |

WREN-2 and WREN-3 can investigate independently; shared protocol and generation runs depend on WREN-1. WREN-4 confirmation waits for a chosen treatment. Coordinate shared files in the existing checkout. Do not create worktrees without asking the researcher.

The repository's [AGENTS.md](../../AGENTS.md) says, "Never change workflow/system LLM prompts without double-checking with the user first" and requires explicit confirmation twice for prompt edits. This plan supplies experimental specifications, not permission to edit those prompts. Future agents should present exact diffs and follow that rule unless the researcher explicitly supersedes it. The LUCID freeze concerned contaminated August inputs; establish fresh input provenance before any admission change. No approval is needed to read or audit the saved evidence.

## What I would do first

Start WREN-1 and the read-only portion of WREN-3. Then run the four-arm G0-G3 pilot. This can distinguish a writing-instruction problem from a semantic-channel problem before paying for a larger campaign.

My preferred outcome is a smaller, parent-compatible set of naturally expressible distinctions, combined with a simpler reply generator. If that lowers capacity, report the cost honestly. If simpler prompting alone wins while preserving recovery, stop there. Do not add a judge-driven rewriting loop merely because J1 is available: it risks optimizing for one detector while repeating the same acceptance pressure elsewhere.
