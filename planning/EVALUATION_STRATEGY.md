# Independent evaluation

## What the verdict covers

The [problem statement](../problem_statement.md) asks for evidence, reasoning and decision checks. The [JSON guide](../dataset/output_json.md) and [submission instructions](../SUBMISSION.md) define output types and packaging. No local source gives numerical weights for these checks. Results below describe our checks only.

The offline evaluator independently reads SQLite, the original requests, the generated CSV and each case trace. It never imports agent retrieval, metrics, optimization, prompt or serialization code. It uses exact rational arithmetic for thresholds and whole-block projections, keeps cash in whole cents and permits 0.005 absolute difference for displayed two-decimal metrics. It uses no model calls.

| Dimension | Automated checks | Review questions |
| --- | --- | --- |
| Evidence | Campaign brief hash, request and cutoff, case and campaign provenance, tool events, selected raw rows, publication and effective dates, cited IDs, quoted terms, image hashes and sampled frames | Does a citation establish the specific claim? Was a peer's objective, audience, offer, method and observation window actually comparable? |
| Reasoning | Event and stage, latest matching snapshot, signed reconciliation vs dashboard, raw spend and counts, pooled rates, missing or pending values, inclusive limit, fixed booking projections, audit bounds, comparison and arm IDs, test cost and explicit day-zero timing | Was pooling justified? Did assignment or exposure invalidate a causal interpretation? Does the proposed change isolate the client's question and preserve the approved cue? |
| Decision | Header, coverage, JSON, trace plan digest, placement eligibility, cumulative scope and ad limits, effective shared caps, budget, authorized bounds, indivisible reservations and two-market projection menu | Are all placement-specific approvals met? Does the recommendation explain excluded alternatives, operational tradeoffs and what would change the plan? |

PASS covers the recorded checks. REVIEW marks unresolved obligations, including generic baseline explanations and semantic or visual interpretation. FAIL records a detected violation or a missing trace. Failure takes precedence and preserves remaining review notes. One row per requested case lists observed source, tool, metric and spending counts, checks and findings. CLI exits with status 1 when any case fails. A REVIEW still requires disposition before release.

## Optional semantic review

The representative pilot can request a second opinion from `SemanticJudge(dataset_dir, client).judge(request, trace)` in [judge.py](../code/evaluation/judge.py). Keep these results separate from the offline audit and from the scored CSV. The judge never changes a recommendation or dismisses an offline failure.

The judge requires matching request, trace and plan identities, checks the cutoff and verifies any supplied plan digest before requesting a response. The runner also checks completion and checkpoint identity. Each accepted case uses one strict structured Responses request with no tools. The runtime reports model usage and any transport retries. Provider, schema and budget errors propagate to the runner without producing a substantive verdict.

The evaluator reconstructs a fresh cutoff snapshot. The judge receives the request, original brief, raw records, independently selected report IDs and arithmetic, the actual agent retrieval IDs visible at cutoff, the final interpretation and plan, and grouped creative observations. Raw records take priority over arithmetic hints. The judge should challenge pooling, actual assignment and exposure, causal attribution, peer comparability, applicable approvals, rejected alternatives, test controls and the conditions for switching. It checks each slot's inventory and readout date separately from its affordability. The rollout deadline alone does not establish a deadline for test results.

The packet retains asset hashes, order, sampled and omitted times, original playback and requested windows, source IDs, frame timing uncertainty and observation provenance. It excludes media bytes and intermediate drafts. A frame sought at 1,000 ms cannot establish a cue before that boundary. For an active opening-second requirement, the evaluator flags each ad lacking a reported same-ad sample whose entire possible interval ends before 1,000 ms. The judge still needs to check the particular cue, delivery and window. Original pixel content, audio, motion and unsampled intervals remain unverified.

PASS requires all six review areas, no outstanding findings or uncertainties and no contradiction with the offline trace checks. The judge must supply a specific claim, reason and visible source IDs for each failure. A conflicting verdict, unrecognized source or missing explanation sends that issue to review. A source ID confirms availability only. A reviewer must still verify that the record supports the judge's interpretation. The visual keyword check and unresolved agent flags are conservative and can send incidental references or reasonable caveats to review.

Offline tests use an injected transport. They exercise a positive fixture and mutations to identity, selected reports, statuses, spend caps, test cost, source IDs, verdict consistency and opening-second timing. They also inspect signed revisions, pooled arithmetic, uncertainty bounds and day-zero enrollment constraints. A mock response tests the evidence packet and verdict handling. It provides no measurement of live model accuracy.

## Sample regression

Keep every sample from a campaign together. Campaigns 05, 08, 11, 17, 21, 22, 24 and 27 form the locked regression set. The other campaigns form development. Discovery covered all 37 examples before the split, so the locked results measure regression stability only. No worked output enters agent tools, prompts, scoring-case verification or runtime decisions.

For the numeric comparison, match unordered allocations by scope and ad, reconcile the remainder and check both metrics, units, statuses and the secondary operator, limit and verdict. Comparison structure checks the status and completed arm identifiers. Creative coverage measures presence. Verify text and claims independently. For example, the worked rationale for case_03 omits the requested allowable late count, case_11 omits the explicit gap in percentage points and case_637 leaves the affordable per-arm budget implicit. An exact prose match would miss those gaps.

### Measured baseline

The offline integration-samples-v1 run produced the following checks on 2026-12-12 UTC.

| Split | Allocation maps and balances | Metric pairs | Comparison structures | Agent audit |
| --- | ---: | ---: | ---: | --- |
| Development | 27/27 | 200/200 | 21/27 | 21 REVIEW, 6 FAIL |
| Locked regression | 10/10 | 70/70 | 9/10 | 9 REVIEW, 1 FAIL |
| Total | 37/37 | 270/270 | 30/37 | 30 REVIEW, 7 FAIL |

The baseline retained both completed comparisons. It supplied 0 of 7 requested test proposals and 0 of 7 worked creative recommendations. All seven failures involved missing proposals. The other 30 cases require review of the client-specific rationale and any additional obligations. These are development results. The final scored report must come from the same run as the submitted CSV.

### Scored-input diagnostic

On 2026-12-12 UTC, the offline `baseline-scored-v1` run contained 500 plans, 1,107 metric pairs, 587 placement allocations and 96 completed comparisons. The verifier checked all 500 identity and budget records, recalculated the explicit readouts for 96 comparisons, checked divisible-spend efficiency for 188 straightforward requests, compared 20 indivisible reservations and enumerated two fixed portfolio decisions. No discrepancies appeared in those arithmetic checks. Creative fit, benchmark suitability, causal validity and request-specific prose remain unresolved.

The audit returned 389 REVIEW and 111 FAIL. Among the 111 failures, 84 omitted a requested proposal, 10 omitted a test required by a settled-zero condition, and 17 omitted a named benchmark citation. No request received PASS because the baseline used a generic rationale throughout. These counts describe a diagnostic run only.

## Reproduction

From the checkout, point the commands at the actual run folders. Use a separate evaluation directory for sample experiments so the scored report stays intact.

```bash
python3 -m unittest discover -s code/tests -p test_evaluation.py -v
python3 -m unittest discover -s code/tests -p test_judge.py -v
python3 code/evaluation/main.py --dataset-dir dataset --requests dataset/sample_marketing_requests.csv --run-dir code/runs/integration-samples-v1 --output code/runs/integration-samples-v1/output.csv --evaluation-dir code/runs/integration-samples-v1/evaluation --compare-samples
python3 code/evaluation/main.py --dataset-dir dataset --requests dataset/marketing_requests.csv --run-dir code/runs/final --output output.csv --evaluation-dir code/evaluation
```

The Python API exposes `evaluate(dataset_dir, csv_path, traces_path, report_path, *, requests=None)`. The third argument points directly to the directory containing each case JSON trace. The separate `compare_samples(dataset_dir, csv_path)` helper returns per-case split, coverage and numeric regression fields.

## Gates and failure analysis

- Require one valid plan, trace and verdict per request, zero malformed or duplicate rows, full budget reconciliation, no ineligible spending and no future evidence. Check visible source IDs in actual tool results as well as the final citations. Keep report and usage files tied to the selected run.
- Reproduce the numeric development and locked results before accepting a new configuration. Investigate changes against raw evidence. Do not copy worked plans or patch generated output.
- Use mutations for swapped scopes, unsupported peer funding, wrong reports and denominators, pending-to-zero conversions, stale tool payloads, forged media hashes, unsampled timestamps, missing arms, omitted fees, day-zero deadlines, enrollment shortfalls, local vs aggregate limits, duplicate spending and malformed JSON.
- For each paired experiment in [EXPERIMENTS.md](EXPERIMENTS.md), report changes by obligation and campaign with denominators. Separate deterministic failures, unresolved reviews, runtime failures and costs. Inspect the missed cases before changing prompts or rules. Report model call counts, wall time, token use and cost separately from diagnostic outcomes.
- For ordinary divisible allocations, test whether a better eligible option can absorb an idle dollar or displace a less efficient investment without breaking a cap. For fixed alternatives, enumerate feasible quotes. For coupled rules outside the explicitly recognized formats, require review.
- For unresolved cases, inspect the source material for semantic claims, audio, unobserved frames, image context, assignment validity, actionable copy, experimental controls and the primary and secondary switch conditions. The evaluator can verify the provenance of an observation without establishing what the image depicts. Text-pattern checks may miss unfamiliar wording. The evaluator cannot guarantee exhaustive coverage of every instruction in arbitrary natural language.
## Pilot exposure correction

The original report group reserved ten cases. The four-case runtime pilot included `case_12` from campaign 11. The historical 27/10 comparison remains a regression statistic. Nine sample cases remained outside runtime tuning at that point, numbered 06, 09, 18, 22, 23, 25, 28, 32 and 35. Discovery already covered all 37 cases. Record future exposure and keep the groups fixed.

