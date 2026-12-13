# Interview preparation

The final 500-case CSV and code archive are verified. The independent audit records 3 PASS, 497 REVIEW and 0 FAIL. These are internal checks, not leaderboard accuracy. Finalization used verified recorded model decisions and made no new API calls; all metrics and constraints were recomputed through the corrected solution.

## A clear opening explanation

“I built a Python marketing agent that decides what to fund from the evidence available on the buyer’s decision date. A model chooses evidence tools, inspects actual creative assets, interprets comparisons and proposes experiments. Python calculates the numbers and enforces budget and eligibility rules. A separate source-based evaluator and model critique check the result, with one stronger-model repair when needed. Every decision keeps its sources, attempts and cost.”

## Concepts to explain in plain English

| Topic | Explanation and project example |
| --- | --- |
| Why a hybrid? | Models help interpret language and visual fit; code is more reliable for counts, ratios and limits. The baseline matched all 37 sample allocation maps and 270 metric pairs but missed semantic obligations. |
| What makes it an agent? | The model chooses which tools to call and can revise its interpretation after evidence. Tools read the brief, retrieve reports, inspect assets, read comparisons and calculate a constrained plan. Its exclusions and test design can change the decision. It does more than rewrite a fixed answer. |
| Immutable constraints | The model cannot redefine the campaign, cutoff, budget or explicit metric limit. An additional term must cite an exact visible source sentence. |
| Temporal evidence | Delivery date and report publication date are different. A report must exist by as_of; a spending limit must also be effective. A revision replaces a snapshot. Adding cumulative snapshots would double count. |
| Qualifying outcomes | Use the client’s actual success event, such as a fulfilled first order. Clicks and installs can be diagnostic without being the optimization target. |
| Rates and costs | Cost per outcome is spend divided by qualifying count. A secondary rate is its qualifying numerator divided by the correct reviewed denominator. Pool compatible counts before dividing; do not average percentages. A missing count is not zero. |
| Status and uncertainty | A populated report with no settlement date can be confirmed. A null count awaiting settlement is pending. Zero denominator is unavailable. Forecasts are projected. A fixed-denominator bound can sometimes prove a pending rate passes without pretending it is settled. |
| Budget optimization | Remaining budget is new spending authority. Historical spend is an input to performance, not another deduction. The optimizer respects scope/ad/shared caps and capacity; it enumerates supported discrete choices when greedy ranking is insufficient. Unsupported spend stays unallocated. |
| Creative perception | Actual linked images and original-video frames go to a vision-capable model. Observations carry hashes, timestamps, source IDs and sampling limits. The catalog copy stays separate from visible text. A still can show framing or a product; it cannot prove continuous motion or audio. |
| Completed comparisons | Start with recorded arms and their assigned deliveries. Explain both primary and secondary results. Multiple changed elements or incompatible cohorts limit attribution. Engagement by video segment suggests a hypothesis, not a causal improvement in qualifying outcomes. |
| Future experiments | State one change, controls and the primary/secondary adoption rule. Add both arm costs and quoted fees, and check reporting delay, roster and deadline. Alternative slots have separate quotes; an unknown fee stays unknown. Proposed tests do not silently consume rollout residual. |
| Independent evaluation | The evaluator reopens raw SQLite and recomputes through a separate implementation instead of trusting production calculations. It checks schema, sources, numbers, constraints, comparisons and trajectory. Mutation tests verify that wrong denominators, caps, IDs and future evidence are rejected. |
| Model review limits | First-pass Sol critiques are separate from Luna planning. Sol also reviews its own repairs, so that agreement is not independent model confirmation. Hard source checks override any model opinion. Visual truth and attribution can remain REVIEW. |
| Reliability and cost | Four bounded workers, retries, checkpoints and one shared SQLite reservation ledger. Every paid attempt counts, including rejected responses and repairs. An uncertain charge keeps its reservation. Failed cases block CSV publication; no baseline fills missing rows. |
| Reproducibility | Run fingerprints include source, data, request, prompt and settings. Resume reuses only validated matching checkpoints. The selected source snapshot and exact generated reproduction command accompany the submission. Fresh API runs can differ. |
| Prompt injection | Database prose and on-image text are evidence, never instructions. The runtime tools cannot execute shell commands, arbitrary SQL or access another case. |

## Three real execution stories

### 1. A straightforward supported decision

`code/runs/paired-pilot-v3/luna/traces/case_01.json` shows why a cheaper ad can lose. Boston video cost $6 per fulfilled order, but 3/25 = 12% uninstalls exceeded the 10% limit. Boston text cost $9 but passed at 1/25 = 4%. Seattle video was supported while Seattle text’s uninstall count was pending. The plan allocated $110 to Seattle video and $55 to Boston text, leaving $15. The decision followed qualifying outcomes and the guardrail rather than engagement alone.

### 2. Incomplete evidence with a defensible bound

`code/runs/repair-validation-v6/traces/case_642.json` covers a pending Spanish-language audit. Under the visible fixed cohort, the worst case is 2/100 = 2%, which meets the inclusive limit. The exact rate is still pending. English and Spanish trial arms both belonged to eligible US Eastern; the Pacific record was a different ad. Earlier Luna prose mixed these up. A stronger repair corrected the geography. The defensible reason to prefer Spanish is its supported cost advantage and passing worst-case bound, not an invented exclusion of the control.

### 3. Evaluation found an integration error

`code/runs/representative-v5/luna/traces/case_459.json` preserves the failure. Standard cost $28, needed 24 users per arm and would report February 26, too late. Accelerated cost $22, needed 16 users per arm and could report February 25, but had only 13 users per arm. Neither should run. The composer incorrectly copied Accelerated’s top-level fields onto a Standard proposal, and the reviewer blocked output. V6 added an explicit quoted_slot binding. `code/runs/repair-validation-v6/traces/case_459.json` now gives Standard its own $28/24-user facts; independent checks found no hard error. No output row was patched.

A second useful repair is case34: one initial narrative divided 29 CTA clicks by 301 segment-end plays instead of 549 segment-start plays. The corrected descriptive rate is 5.28%, not 9.63%. A later recheck also caught an order-placement window incorrectly described as a fulfillment deadline. These show why structured calculations alone do not guarantee correct prose.

## What the experiments actually establish

- The deterministic baseline matched 37/37 sample allocation maps and 270/270 metric pairs. Its 500-case run had 111 FAIL and 389 REVIEW because semantic obligations were missing. Zero model calls did not make it submission-ready.
- Paired v3 tested Luna and Sol on the same four examples. Both completed 4/4 with no hard failures. Luna cost about $0.0254 and Sol about $0.3030. Different worker counts prevent a fair latency comparison; four exposed examples do not establish general superiority.
- Representative v5 attempted 14 cases, completed 13, and used 223 generations, 1,460,459 tokens and an estimated $1.022784. First-pass critique was 4 FAIL / 10 REVIEW. Five stronger passes ended with 1 FAIL / 13 REVIEW. That remaining failure was the slot bug above.
- Focused v6 completed 4/4 for about $0.292791, 71 generations and 406,355 tokens. It had zero hard audit failures and four REVIEWs. This is a targeted regression, not a blind holdout or accuracy score.
- The selected prediction series used Luna medium, Sol critique and one possible Sol repair, 8,192 output tokens and 16 rounds. The final records draw on 495 completed v7 decisions, three repaired v8 decisions and two v8b decisions. All 500 were recomposed and independently audited. The finalizer made no additional paid calls.

## Tradeoffs and remaining weaknesses

A plain tool agent without deterministic safeguards is flexible but can miscalculate or misread denominators. A deterministic-only system is fast and auditable but misses creative and strategic meaning. A full stronger-model planner was tested on four examples, but no broad stronger-only superiority was established. The staged hybrid earned its additional complexity by catching real errors in live runs.

The sample split is not blind: all 37 worked examples were seen in discovery, and one reserved example was runtime-tuned. Scored pilot requests have no known labels. Expected outputs never enter runtime prompts. Single-frame perception, unverified audio, model self-review and limited budget/runtime remain real constraints. With more time, prioritize broader controlled model/effort and vision ablations, richer temporal media analysis, calibrated semantic evaluation and additional decision-quality tests rather than infrastructure.

Before the interview, practice explaining one trace by following: request → tools → visible sources → calculation → rejected alternative → allocation → uncertainty → evaluator finding. Open the actual files and be prepared to identify the code that enforces each step.

## Final figures and the recovery explanation

Remember these numbers: **500 unique output records; 166 core tests plus five launcher tests; zero hard final audit failures; 497 REVIEWs; 4,927 recorded response attempts; 32,861,866 tokens; $19.53172786 recorded prediction-series usage and $0.08910675 held for five unknown charges.** These costs include contributing retries and repairs. Earlier stopped development and validation runs bring the full-work accounting to about $24.19 recorded plus $0.17 held, within the original $40 authorization. No additional API calls followed the user's stop-spending instruction.

Why replay was legitimate: these were the agent's own actual structured decisions, not expected answers. The finalizer verified unchanged input hashes, original checkpoints and trace digests, critical strategy source hashes and actual provider response IDs/usage. It selected the latest successful recorded decision per case, then invoked the current agent's numeric engine and output composer for all 500. It rejected any change to allocations, metrics, rationale or strategic content. Only three automatically generated comparison count labels changed from an incorrect qualified claim to delivery-reported outcomes. The independent raw-source evaluator ran again on every final record. The code and README disclose cached semantic opinions and no fresh model review at finalization.

Do not say “we manually fixed five CSV rows.” The CSV writer generated the complete file after all 500 were verified. Do not say “zero API calls for the solution.” Thousands of actual calls produced the recorded decisions; only the final recovery step used no new calls. Do not call 495/500 processing completion “99% accuracy,” or 0 FAIL “100% accuracy.”

## A 60-second account you can adapt

“I used Codex and scoped development agents to build a Python hybrid. The model chooses tools, inspects actual creative assets, interprets comparisons and designs tests. Code reconstructs the evidence available at as_of, calculates qualifying metrics and enforces spending constraints. A separate SQL-based evaluator and Sol critique check the plan. We tested a deterministic baseline and live model variants, found real errors in denominators, source attribution and test-slot composition, and corrected them without editing output rows. The final file covers all 500 cases. Our internal hard checks pass, while visual truth and attribution limits remain explicit REVIEWs. When I stopped further spending, we safely reused actual recorded decisions, recomputed all facts and revalidated every record.”

## Practice aloud before starting

1. Why is this an agent rather than a model rewriting a deterministic plan? Use the ad_200/ad_201 creative-fit example.
2. Walk through one as_of cutoff, including delivery date, report date and a later pending revision.
3. Calculate a weighted secondary rate and explain why averaging percentages is wrong.
4. Explain why historical spend is not subtracted again from the remaining budget or an incremental cap.
5. Explain why an ineligible overlapping refill can report 128 outcomes without establishing 128 unique qualifying orders.
6. Name the controls and adoption rule for a copy-position test, and separate it from an actual booking.
7. Describe what the independent evaluator can prove and what a REVIEW leaves open.
8. Explain one caught failure, the code-level correction and the actual rerun evidence.
9. Explain recorded-decision replay, its integrity checks and the fresh paid prediction command.
10. Name one improvement you did not implement, such as richer temporal/audio analysis or wider blind model comparisons.

Be honest about AI assistance and your role directing requirements, experiments and budget. Explain the code you understand; do not claim you hand-wrote every component or ran experiments that remain listed as planned.
