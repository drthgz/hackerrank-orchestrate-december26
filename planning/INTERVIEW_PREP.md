# Interview preparation — living notes

Actual offline, paired4-case and representative14-case live traces now exist. Both v3 models completed4/4 and representative v4 completed14/14 plans plus14/14 independent critiques. These are development observations, not a selected final scored run. Do not describe planned comparisons or prompt fixes as measured improvements.

| Concept | Plain-English explanation | Project example / evidence |
|---|---|---|
| Agent | A model chooses which tools/evidence it needs and makes strategic decisions | Live case_01 retrieved the brief, evidence and comparisons, inspected ad_13, calculated, then proposed an opening experiment |
| Hybrid | Code calculates facts; model interprets what they mean and what to test | Counts/caps are deterministic, creative fit and test design require grounded judgment |
| Temporal retrieval | Reconstruct what the buyer could know on the decision date | Visible pending audit replaces older settled rate; future cap cannot authorize spend |
| Qualified outcome | Count the exact client result, not an attractive upstream action | Fulfilled first order differs from clicks, installs or starts |
| Weighted rate | Add underlying counts before dividing | Uninstalls are sum(uninstalls)/sum(reviewed installs), not average market percentages |
| Net contribution | Value minus incentive and media cost, with no duplicate deductions | Sample case_12 ranks net per observed spend: Midwest 329/61 vs Northeast 343/73 |
| Constraints | Budget and inventory are permission to spend, not proof an ad is effective | Sample case_16: $30 ad cap inside $75 London scope, alternative can receive $45 |
| Experiment vs observation | A controlled change can identify a cause; a full-ad comparison cannot isolate every detail | Hold audience/offer/copy fixed when changing opening; pooled cohorts need disjoint rosters |
| Uncertainty | Unknown final results stay unknown; bounds can sometimes authorize limited action | Pending 100-checkout audit may yield range, not a falsely settled percentage |
| Vision grounding | Describe only what the model actually inspected | Original-video timestamps, frame hashes, copy variant and image order in observation trace |
| Independent evaluator | Recompute from source data through a separate path | Separate raw-SQL implementation; mutation tests must reject wrong denominator/future report |
| Cost and reliability | Count actual paid attempts and preserve completed case work | Call/cost reservation, retries, immutable checkpoints, same-run usage report |

Architecture rationale: choose a small Python core because sources are relational, exact arithmetic is critical, and infrastructure does not create decision quality. Hybrid is provisional until compared. Numeric sample agreement is useful but samples omit some semantic obligations; no official score is inferred.

Three stories to fill with trace paths, source IDs, exact error/correction and measured result:

1. **Successful numerical and strategic ordering:** actual `code/runs/pilot-luna-v1/traces/case_12.json`. The model retrieved the brief/evidence and used deterministic calculation to prioritize Midwest ad_53:329/61=$5.39 net per observed dollar, then Northeast343/73=$4.70. Allocation75+50 exhausted125 within scope caps. Other variants failed the return limit or were pending. Independent evaluator matched the maps and metrics but retains semantic-review limitations.
2. **Incomplete evidence and guardrail:** actual `code/runs/pilot-luna-v1/traces/case_01.json`. Boston video's$6 per order lost authorization because3/25=12% uninstalls exceeded10%; text passed1/25=4% at$9. Seattle video15 outcomes/$90 and1/30 passed, while Seattle text's null uninstall numerator remained pending. AllocationSeattle110/Boston text55 left15 unallocated. Both completed Boston arms were reported; the proposed follow-up location still needs strategic review.
3. **Evaluator caught an error; correction awaiting re-test:** actual `code/runs/pilot-luna-v1/traces/case_34.json` computed0.71 vs5.28 CTA clicks per100 segment-start plays correctly, but its rationale discounted populated confirmed reports because settles_on was null. The independent evaluator rejected that contradiction. Promptv2 now explains populated counts/null settlement semantics and bounded repair; real improvement is not yet measured. The separate636 failure demonstrates fail-closed CSV publication and why full drafts must be logged. Its exact fatal cause was not preserved by v1; do not invent it.

Measured pilot: 42 actual provider calls, 267933 tokens, $0.02516148 and 109.725 seconds, with 3/4 end-to-end completions. Smoke separately used 48 tokens at approximately $0.000010. Six rejected economic-term calls consumed 29.1% of pilot spend, motivating prompt/schema simplification. Cost projections are ranges, not promises.

Be ready to explain failure modes: stale operational exports, overlapping cohorts, wrong outcome definition, unlimited extrapolation, funded peer/ineligible scope, unaffordable or late test, and uninspected creative. Describe which checks are hard failures and which semantic claims still require review. More time would go to calibrated uncertainty, richer media/audio coverage, and broader paired runtime-model evaluation after measured pilots—not additional infrastructure.

## New empirical explanation — representative v4

The judge is a second opinion, not ground truth. It correctly found a wrong arm geography and an unsupported fee, but two critiques imposed extra conditions. We calibrated against the original requests and preserved its old findings. The independent offline evaluator had a separate quotation bug; accepting matching outer quotation marks corrected three false failures without changing predictions. Re-audit14REVIEW/0hardFAIL is an evaluator result, not14correct marketing decisions.

A difficult creative case (71) showed the danger of losing reasoning during integration: the model described the two delivered cuts, but the composer kept only Python's generic numeric readout. The correction retains both calculated evidence and substantive interpretation. Stronger review now also checks all-held strategic exclusions, so a generic sampling caveat does not automatically waste supported budget. Visible framing and actual motion are distinct claims. Live validation of this correction remains pending.

Representative v4 cost$0.490573 for14plans and14critiques,179generations and1269654tokens. Luna planning cost$0.094237; Sol judging$0.396336. The proposed staged repair candidate adds paid calls only when defined checks demand them; all models share one ledger. No full500runtime or quality result exists yet.
