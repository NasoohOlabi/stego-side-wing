# Plan audit — `project-wren-j1-standout`

Date: 2026-09-20. Branch: `project-wren-j1-standout`. No commit. Status values: **proven** / **incomplete** / **no-go-with-evidence** / **skipped-by-Nasouh**.

Goal closed under the plan’s own closures: human annotation is **skipped-by-Nasouh**; W6 is **no-go-with-evidence**. Packets stay on disk unlabeled. Did not fill labels, copy `a1`, or run the labeling CLI.

This turn: Nasouh refused interactive labeling (2026-09-20). Marked W1 rhetorical, W2 dual-annotator, W3 parent-fit, and W4 subset annotation **skipped-by-Nasouh**. Re-read the full plan against the tree. No remaining required machine work. Did not rerun finished 48-post screens.

## Evidence table

| ID | Requirement | Status | Evidence |
| --- | --- | --- | --- |
| P-audit | Replay frozen J1 126/244 vs 69/244; joins; McNemar; bootstrap 15.2–31.1 pp | proven | This-turn `python docs/reports/project-wren/audit_j1.py`: ours 126/244, ZLG 69/244, cells 84/27/42/91, McNemar p=5.46e-8, CI [0.152, 0.311]. `evidence.json` |
| P-command | `python docs/reports/project-wren/audit_j1.py` | proven | Replay this turn, no network/model calls |
| P-samples | 17 qualitative dossiers, not prevalence | proven | `evidence.json` sample dossiers; plan names the six illustrative posts |
| P-links | Local plan links resolve | proven | 18/18 local links exist |
| P-barb-empty | 100 empty balanced + 184 empty BARB inserts; 3 and 7 identified | proven | Audit `historical_barb.rates`: `balanced:nonempty=False` n=100 hits=3; `barb:nonempty=False` n=184 hits=7 (284 empty) |
| P-judge | `gpt-5.6-luna`, high, 488 tasks | proven | Audit `judge_provenance` n=488 |
| P-parity | 488 unique tasks; text/slate parity; nine shared distractors | proven | Audit `checks` string; middle-rank 105 posts 55/105 vs 33/105 |
| P-accept | Draft 123/237; sharpen 3/7; style `natural` 244/244 | proven | Audit `acceptance_provenance`; `w4_acceptance_traces.json` draft_n=237 sharpen_n=7 |
| P-dashboard | Keep historical numbers; hedges are not detector changes | proven | Frozen 126/244 vs 69/244 retained; HVG/parent-aware/unconstrained are named separately |
| P-prompt-rule | Experimental prompts only; production `stego_encode` unchanged | proven | `wren2_prompt_diffs.md`; `offline_workstreams.json` `g1_matches_production: true`; backup `backups/workflow_llm_prompts.pre-g0-g3.json` |
| P-lucid-freeze | No contaminated August LUCID admission change | proven | Parent-quota/codebook runs reuse frozen LUCID candidates; no admission rewrite in this tree |
| H1-prompt | Natural recipe (reflective / SAE / generic cue) is a testable cause | proven | Arms exist; G0 vs G2 J1 both 12/48 (`g0_g3_j1_screen48_summary.json`). Recipe is not the J1 driver on this screen |
| H2-angle | Target-angle pressure is a testable cause | proven | G1 12/24 and G3 15/29 vs G0/G2 12/48. Payload arms ~50% vs controls 25% |
| H3-structure | Structural edits beat opener-only and length-only | proven as J1; skipped-by-Nasouh as human construct | W2 J1: original 20/48, opener 5/12, structural 16/47, length 37/48 (`remaining_workstreams_summaries.json` `w2_j1_screen48`). Beats length-only; opener n=12 is too small to claim a win. Dual-annotator labels skipped 2026-09-20 |
| H4-parent | Parent-incompatible codebook | proven as machine result; skipped-by-Nasouh as human construct | Frozen parent-LUCID K8/16 exact 0/48; conversational K8 frame-0 exact 23/48. Human parent-fit skipped 2026-09-20. Do not use `a1` |
| H5-accept | Acceptance/order amplifies style | proven | Traced pool G1 first 20/43 vs selected 29/43 exact. First-vs-accepted J1 tied 33/61. Filtering raises exact recovery, not J1 on this subset |
| W0-id | Task IDs include rendered-prompt hash, protocol, repeat, resolved model | proven | `src/services/wren_experiment.py` `wren-j1-v2`; `test_v2_task_id_changes_with_candidate_slot_or_repeat` |
| W0-slate | Ten candidates, exact insert, no dup human/insert, private keys, paired distractors | proven | `validate_j1_slate`, `public_task`; `test_wren_experiment.py` |
| W0-outcomes | Separate empty / gen-fail / malformed / receiver-fail / judge-fail / successful; empty cannot improve stealth | proven | `classify_attempt`, `detection_report`; `test_init_and_account_exclude_empty_from_stealth` |
| W0-j4 | Do not reuse stale J4 key | proven | `assert_attribution_keys_agree`; J4 not joined into new screens |
| W0-capture | Rendered generator prompt, model/quant, sampler, payload, codebook hashes, **all candidates**, rejection, costs, receiver | proven | Traced rerun `g0_g3_traced_screen48_20260920`: 177/192 arms with traces, 531 texts, 379 rejected, costs on 192. Live `g0_g3_live_20260919` was not overwritten |
| W0-tests | New ID if candidate/slate/repeat changes; resume; empty stealth; audit still reproduces | proven | pytest this turn on Wren tests; audit replay this turn |
| W1-g0g3 | 48-post factorial G0–G3, shared parent/codebook/model | proven | `metrics/experiments/wren/g0_g3/g0_g3_live_20260919`; snapshot G1 exact 24/48, G3 29/48 |
| W1-recovery | Exact recovery + failure types | proven | Live: G0 emit 48; G1 exact 24/48 (2 gen-fail, 22 receiver-fail); G2 emit 48; G3 exact 29/48. Residual HTTP 400 on `1lxjls6`, `1m0l9lz` in later runs |
| W1-j1 | J1 on accepted carriers and emitted drafts | proven | Accepted 149/149: G0 12/48, G1 12/24, G2 12/48, G3 15/29. Emitted 176/176 (`g0_g3_j1_sibling176_summary.json`) |
| W1-g4g5barb | Unlock G4/G5/BARB after G0–G3 | proven | `g4_g5_barb_screen48_20260919`; J1 87/87. G4 2/44; G5 exact 28/48 J1 10/28; BARB exact 15/48 J1 11/15 |
| W1-examples | Three disjoint human style examples; not J1 distractors / target refs / copied candidates; matched by community and reply depth | proven (with pool limit) | Hardcoded `_WREN_STYLE_EXAMPLES` in `workflow_llm_prompts.py`. Not in `standout_tasks.jsonl` or W5 tasks. Occur in `paired_rows.thread_context` of `1lootoa`, `1lp3emo`, `1lqdbns` (diagnosis pool, **not** `screen_48`). No community/depth matcher in code |
| W1-first-vs-acc | Score first drafts and accepted separately | proven | `first_draft_decode_summary.json`; `first_draft_j1_summary.json` 133/133 |
| W1-costs | Costs per arm | proven | Traced: 188 LLM calls, 1,491,896 prompt / 15,608 completion tokens, 856.6 s. Log harvest `w0_w1_token_costs.json`. Live 20260919 arm JSON still has no costs (not overwritten) |
| W1-rhetoric | Blind rhetorical labels for every factorial arm | skipped-by-Nasouh | 2026-09-20: user refused interactive labeling. Packet `rhetorical_audit/` n=188 remains empty and valid later. Schema `emotional_opening`, `broad_conclusion`, `parent_response`, `supported_specificity`, `conversational_act`. `nasouh_labels.jsonl` all null. G4/G5/BARB were never packed (extra vs G0–G3 factorial) |
| W1-diffs | Exact prompt diffs + arm manifest | proven | `wren2_prompt_diffs.md`; `answers/g0-g3-prompt.diff`; live `manifest.json` |
| W1-g3-gate | If G3 improves J1 but loses recovery → W3, not a weaker channel | proven | G3 J1 15/29 vs G1 12/24 (does not improve). Recovery 29/48 vs 24/48. Paired accepted G1∩G3: 8/19 vs 9/19 (`paired_accepted_j1_arms.json`) |
| W2-edits | Original / opener-only / structural / length-only; log infeasible; ±3 words | proven | `w2_edits.jsonl`; opener feasible 12/48; structural 47/48; `test_w2_logs_infeasible_opener_and_keeps_structural_length` |
| W2-decode | Receiver on every edit before acceptance | proven | `w2/w2_screen48_20260919` decode: original 40/48, opener 11/12, structural 43/47, length 40/48 |
| W2-j1 | All-edit J1 and joint exact ∧ miss | proven | J1 155/155. Joint exact∧miss: original 23, opener 6, structural 28, length 9 |
| W2-annot | Two annotators ≥60 texts incl. human controls; blind; then adjudicate | skipped-by-Nasouh | 2026-09-20: user refused interactive labeling. Packet `w2_annotation/` n=96 (48 original + 48 human) remains empty and valid later. `nasouh_labels.jsonl` and `annotator2_labels.jsonl` all null. `adjudicated_labels.jsonl` empty. Heuristic labels in `w2_edits.jsonl` are not answers |
| W3-80 | Blind 80 parent-angle cards: post relevance, parent relevance, ordinary-reply | skipped-by-Nasouh | 2026-09-20: user refused interactive labeling. `parent_fit_audit/cards.jsonl` n=80 remains empty (`nasouh_labels.jsonl` all null) and valid later. `labels.jsonl` `a1` is filled (80) and **must not be used** |
| W3-quota | `floor(log2(C))+floor(log2(K))`; freeze eligibility before bits; underfull ineligible | proven | `src/services/wren_parent_fit.py`; `test_wren_parent_fit.py`; diagnostic `answers/parent_quota_screen48/` |
| W3-parity | Sender/receiver same codebook hash; no easier angle after payload | proven | `test_sender_and_receiver_reconstruct_the_same_parent_codebook`; `consume_quota_bits` after freeze |
| W3-gen | Parent-specific K∈{8,16,32} vs post-wide | proven | Frozen LUCID: K8/16 exact 0/48 J1 21/37 and 24/37; K32 exact 2/48 J1 16/27. Post-wide G1 exact 24/48 J1 12/24. `parent_codebook_generation_j1_summary.json` |
| W3-conv | Observable conversational distinctions, not instruction-verb LUCID slices | proven | Conversational K=8: eligible 42/48; frame-0 exact 23/48; all-frame exact 85/192; J1 41/142. `conversational_k8_generation_j1_summary.json`. K=16/32 conversational not run; frozen LUCID already covered those quotas |
| W3-curves | Same-carrier capacity + equal-useful-payload comment counts | proven | Mean bits 9.88 / 9.62 / 7.73. Comments for 32-bit 3.73 / 3.83 / 4.85. `parent_quota_capacity_curves.json` |
| W3-bundle | If more comments, report bundle detectability | proven | Conversational 4-frame: any-hit 26/42, all-hit 0/42. Frozen-LUCID K8/16/32 remain single-carrier; independence estimates 0.965 / 0.985 / 0.989 are **not** measured bundles |
| W4-hist | Historical acceptance traces | proven | `w4_acceptance_traces.json`: 237 draft / 7 sharpen; candidate_index 97/80/67 |
| W4-fd | First-draft decode + J1 vs accepted | proven | Live G1 21 vs 24 exact; J1 first-draft G1 12/33, G3 14/35, G5 7/33, BARB 13/32 |
| W4-pool | Same pool: first, seeded random, all exact-decodable, selected, random accepted | proven | Traced G1 n=43: 20 / 16 / 29 / 29 / 28. G3: 23 / 13 / 35 / 34 / 34. Conversational frame-0 n=39: 23 / 18 / 29 / 23 / 27 |
| W4-subset-j1 | Judge balanced subset before/after acceptance | proven | Traced 20260920 only. 99/99 J1, shared slate. Combined first 33/61 = accepted 33/61. Differ-only 19/38 = 19/38. `w4_first_vs_accepted_j1_summary.json`. Not pooled with live 20260919 |
| W4-subset-annot | Annotate that subset | skipped-by-Nasouh | 2026-09-20: user refused interactive labeling. Packet `w4_annotation/` n=76 (38 differ pairs × first/accepted) remains empty and valid later. `nasouh_labels.jsonl` all null. Blind items have no `arm`/`role` |
| W4-sharpen | Sharpening as separately randomized ablation | proven | Screen coin-flip n=19/48: exact 13 vs live G1 12 (sharpen accepted 1). J1 8/16. `w4_sharpen_ablation_summary.json` |
| W4-opt | Same parent context on sender verifier and real receiver | proven | Existing G1 drafts. Screen: 22 vs 21 exact on 46 texts; recovered 4, lost 5. `w4_parent_context_verifier_summary.json` |
| W5-slates | 48 posts × 3 independent paired slates; do not pick easiest | proven | `w5/w5_screen48_20260919` **384/384** (original + s1 + s2 + s3). Pooled 91/192 vs 63/192, bootstrap [1.0, 27.6] pp. Builder `w5_slates/manifest.json` still says `judge_not_run: true` (stale builder output; judged run is in `metrics/experiments/wren/w5/`) |
| W5-slot | Counterbalance insertion positions | proven | `slot_shift=index` in `run_wren_w5_rejudge.py` |
| W5-repeat | Repeat one unchanged task for judge variation | proven | Stronger than one task: original-slate rejudge on all 48. Ours 20/48 vs historical screen 24/48; ZLG 21/48 vs 24/48 |
| W5-parent | Parent-aware protocol; humans also get parents | proven | 31/48 vs 23/48. Prompt `config/evaluation_prompts/standout_parent_aware_v1.txt` |
| W5-hvg | Pointwise HVG; T frozen on held-out humans; all-human controls | proven | T=65 on 124 held-out. Extra-human 3/48. Screen_48 ours 8/48 vs ZLG 14/48 (direction reverses). `hvg_summary.json` |
| W5-allhuman-fc | Forced-choice all-human slate is not an FPR | proven | Not run as a detection endpoint. Plan text is a protocol warning. All-human control is HVG extra-human 3/48 |
| W5-unconst | Unconstrained authorship prompt, versioned, not pooled with J1 | proven | 21/48 vs 13/48. `standout_unconstrained_v1.txt` |
| W5-judge2 | One independent model family; report disagreement, do not pool | proven | Claude original-slate 37/48 vs 12/48; not pooled with Codex. Agreement vs historical: ours 31/48, ZLG 34/48 |
| W6-split | Freeze development/test by post ID | proven | `wren_split.json`: screen 48, expansion 120, held-out 124, `confirmatory_posts: []` |
| W6-power | Freeze sample-size from development discordance | proven | discordance 0.4549; `n_80_power=358`; planned 400; `adequate_for_10pt: true` |
| W6-gates | 10-pt J1, recovery, payload, quality, cost, ZLG | no-go-with-evidence | `evaluate_gates` on G3 vs G1: `j1_gate_failed` (51.7% vs 50.0%). G5 vs G1 accepted-only 10/28 vs 12/24 is not a passing ITT 10-pt CI. Paired accepted G1∩G5 8/17 vs 5/17 (n=17). Do not generate 400 |
| W6-120 | At most two treatments on 120 before confirmatory | no-go-with-evidence | No treatment passed the 48-post J1 gate. G3∩G5 accepted J1 8/21 vs 8/21 |
| W6-zlg | Sequential GPU ZLG confirmatory | no-go-with-evidence | Confirmatory set empty by design |
| W6-prereg | Lock code/prompts/analysis before 400 | no-go-with-evidence | `wren6_preregistration.md` exists as draft; run not opened |
| H-wren1 | Isolated runner + identities | proven | `scripts/run_wren_experiment.py`; tests above |
| H-wren2 | Prompt diffs, rubric, pilot with real recovery | proven / skipped-by-Nasouh | Diffs + recovery proven. Rubric packets unlabeled; labeling skipped 2026-09-20 |
| H-wren3 | Parent-fit audit, capacity, parity, isolated candidate impl | proven / skipped-by-Nasouh | Capacity + parity + parent-quota gen + conversational K8 proven. Human parent-fit skipped 2026-09-20 |
| H-wren4 | Trace audit, preregistration, go/no-go | no-go-with-evidence | Traces + W4 subset J1 proven. First vs accepted J1 tied. Recommendation: do not confirm |

## Plan questions (answered from files, not labels)

| Q | Answer | Status | Evidence |
| --- | --- | --- | --- |
| Is the 23.4-pt gap sampling noise? | No under this frozen judge/set | proven | 126/244 vs 69/244; p=5.46e-8; CI 15.2–31.1 pp |
| Disable sharpening first? | No | proven | 237/244 drafts already 123/237 = 51.9% detected |
| Does the natural recipe cause the form (H1)? | Not as a J1 driver | proven | G0 J1 12/48 = G2 12/48. Human rhetoric skipped-by-Nasouh 2026-09-20 |
| Does target-angle pressure add distortion (H2)? | Yes on J1 | proven | Payload ~50% vs no-payload 25% |
| If G3 improves J1 but loses recovery? | Branch does not fire | proven | Recovery +10.4 pp; J1 does not improve |
| Run G4/G5/BARB? | Yes, after G0–G3 | proven | G4 2/44; G5 10/28; BARB 11/15 |
| Do structure/openers cause detection (H3)? | Length-only hurts; structural is a small drop; opener inconclusive | proven | 37/48 vs 16/47 vs 5/12 vs original 20/48. Human dual-annotator skipped-by-Nasouh 2026-09-20 |
| Are parent–angle pairs poor fits (H4)? | Machine: frozen parent-LUCID collapses recovery. Human construct skipped | skipped-by-Nasouh | 2026-09-20: user refused interactive labeling. Do not cite `a1`. Conversational K8 recovers 23/48 |
| Recoverable bits? | `floor(log2(C))+floor(log2(K))` | proven | Tests + capacity curves |
| Does acceptance amplify style (H5)? | Recovery yes; J1 no on traced subset | proven | Pool first 20/43 vs selected 29/43 exact; J1 33/61 = 33/61 |
| Does J1 survive slate/protocol/judge change? | Direction holds on pooled Codex slates and Claude; HVG reverses | proven | Pooled 91/192 vs 63/192; Claude 37/48 vs 12/48; HVG 8/48 vs 14/48 |
| Run 400-post W6 now? | No | no-go-with-evidence | J1 gate failed; `confirmatory_posts: []` |

## Nasouh packets (skipped-by-Nasouh 2026-09-20 — do not fill)

User refused interactive labeling. Packets remain in place, empty, and valid later if wanted. CLI may stay. Did not copy `a1`. The plan’s three packets plus the W4 first-vs-accepted packet all exist and match the plan schema.

| Packet | Path | n | Schema | Label files |
| --- | --- | --- | --- | --- |
| W3 parent-fit | `docs/reports/project-wren/parent_fit_audit/` | 80 | `post_relevant`, `parent_relevant`, `ordinary_reply_expressible` | `nasouh_labels.jsonl` all null. Keep `sealed_key.jsonl` closed. Do not copy `labels.jsonl` `a1` |
| W1 rhetorical G0–G3 | `docs/reports/project-wren/rhetorical_audit/` | 188 | five rhetorical fields + `conversational_act` | `nasouh_labels.jsonl` all null. Blind `items.jsonl` (no arm) |
| W2 dual annotators | `docs/reports/project-wren/w2_annotation/` | 96 (48 original + 48 human) | same rhetorical fields | `nasouh_labels.jsonl` and `annotator2_labels.jsonl` all null. `adjudicated_labels.jsonl` empty. `parent_body` now populated |
| W4 first vs accepted | `docs/reports/project-wren/w4_annotation/` | 76 | same rhetorical fields | `nasouh_labels.jsonl` all null. Blind items; role/arm only in sealed key |

Builder: `scripts/build_wren_annotation_packets.py`.

Labeling CLI (does not fill labels; writes only the chosen annotator file):

```
uv run python scripts/label_wren_packets.py parent_fit
uv run python scripts/label_wren_packets.py rhetorical
uv run python scripts/label_wren_packets.py w2
uv run python scripts/label_wren_packets.py w2 --annotator annotator2
uv run python scripts/label_wren_packets.py w4
```

Keys: `y`/`n` for booleans; `statement`/`question`/`agreement`/`correction`/`joke`/`reaction`/`other` for `conversational_act`; `s` skip item; `q` quit. Resume skips already-labeled ids and saves after each item. Never opens `sealed_key.jsonl`. Do not copy `labels.jsonl` annotator `a1`.

## Remaining

Nothing required that is not (a) **skipped-by-Nasouh** or (b) **W6 no-go-with-evidence**.

**READY_FOR_COMPLETE**

Proof pointers:

- Frozen J1 replay: `python docs/reports/project-wren/audit_j1.py` → 126/244 vs 69/244; `docs/reports/project-wren/evidence.json`
- W0–W5 machine screens: `metrics/experiments/wren/` (g0_g3, g4_g5_barb, w2, w3, w4, w5) and `docs/reports/project-wren/answers/`
- W6 no-go: `evaluate_gates` G3 vs G1 `j1_gate_failed` (51.7% vs 50.0%); `docs/reports/project-wren/wren_split.json` `confirmatory_posts: []`; no 400-post run
- Empty packets left in place: `rhetorical_audit/` n=188, `w2_annotation/` n=96, `parent_fit_audit/` n=80, `w4_annotation/` n=76; all `nasouh_labels.jsonl` null
- G4/G5 rhetorical packing was extra vs the G0–G3 factorial packet, not a missing screen
