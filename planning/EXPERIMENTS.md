# Experiment registry

Every result is internal, not an official leaderboard score. Report exact denominators and separate retrieval, arithmetic, constraints, semantic obligations, creative grounding, comparison validity, feasibility, latency and cost.

Exposure note: case_12 belonged to the originally planned ten-case locked group and was included in runtime pilots. The27/10 split remains a historical reporting partition, not an untouched holdout. Nine cases remain unexposed to runtime tuning; all37 were already read in discovery and none are blind. See EVALUATION_STRATEGY.md.

| ID | Configuration / split | Result | Cost / status | Next step |
|---|---|---|---|---|
| DISC-001 | Independent raw-SQL discovery audit, all 37 worked examples | Investigator reproduced 37/37 allocation maps and 270/270 metric pairs; exploratory, scripts not yet persisted | No runtime model calls; not a production run | Reproduce with committed evaluator and baseline |
| SMOKE-001 | GET model list, root configured key loaded without display | Connection failed at DNS resolution; no provider response | No confirmed billable call; API access unverified | Run in network-enabled terminal |
| BASE-001 | Production deterministic baseline; 27 development + 10 locked regression | 37/37 maps and balances; 270/270 metric pairs; 7 sample failures for missing proposals, 30 REVIEW | Zero model calls | Numeric regression floor established; not submission-ready |
| BASE-500-001 | Full 500-case offline run, code/runs/baseline-scored-v1 | 500 plans/traces/checkpoints; independent 389 REVIEW,111 FAIL; all96 completed comparison numerical readouts checked | Zero model calls | Failures:84 proposals,10 conditional tests,17 named benchmarks |
| SMOKE-LIVE-001 | Actual gpt-6-luna entitlement and strict output, user normal terminal | Success:36 input+12 output=48 tokens | 1 call, ~$0.000010 | Campaign quality untested |
| HYB-001 | Actual Luna medium, samples01/12/34/636, two workers, promptv1 | 3/4 cases completed; no CSV. Independent2 REVIEW,2 FAIL: case34 false maturity claim,636 no plan | 42 actual calls,267933 tokens,$0.02516148,109.725s | Promptv2 and repair fixes ready; paired rerun pending |
| MODEL-001 | Same cases, economical vs stronger runtime, paired | Pending | Requires measured bounded pilot | Escalate only with demonstrated benefit |
| PAIR-002 | Promptv2, same four sample requests; Luna medium2workers,Sol medium1worker | Luna3/4 (4attempted), Sol2/4 (3attempted, fourthnot started afterfailure); both blocked CSV at34 | Luna51calls/$0.022746/96.186s;Sol29calls/$0.265718/156.909s | Shared final-comparison validation defect identified; no modelwinner selected |
| VISION-001 | Same creative-dependent cases, vision on/off | Pending | Cache reusable observations | Compare grounded decisions and unsupported claims |
| REPAIR-001 | Same cases, validation/repair on/off | Pending | Count rejected/repair calls | Constraint gain vs cost and latency |

HYB-001 detail:31 strategy calls cost$0.02213798,11 vision calls$0.00302350. Six of11 calculate_plan calls rejected unnecessary/incorrectly cited economic terms; associated paid responses cost$0.007326175 and54.194 aggregate seconds. There were no transport retries or unknown charges. Provider-level42 completed responses do not imply42 completed cases. Actual input238596 included167068 cached reads and66780 30-minute writes; output29337 included11521 reasoning tokens. Media cache reused observed ad_13 frames for case34. Two candidate frames remained uninspected; no continuous-video/audio coverage is claimed.

Failure corrections prepared after HYB-001: use terms=[] for already-structured facts, cite case_id for request economics, require exact quotes only for additional unstructured terms, explicitly teach count/null/settles_on semantics and generic decision deadline vs test deadline, retain failed decision drafts, run copy-grounding checks inside bounded repair, allow a reference to quote an existing catalog sentence with context. Fatal case636 cause is not established by the old sanitized trace; do not assert the suspected copy check as proven. These corrections need real re-evaluation before claiming improvement.

PAIR-002 established one specific improvement: Luna completed636with no economic-term rejections, correctly retaining the$50test/$60rollout residual/$10headroom. Its prose still mistakenly described historical$80as consuming the additional$90cap; promptv3 now makes remaining-cap semantics explicit. Both models called a descriptive segment contrast `analyzed` with null comparison_id. This is not a recorded A/B and was rejected after the old repair boundary. V3 uses separate typed analyzed/proposed branches, repairs schema validation and all final composition inside the bounded loop, and keeps segment contrasts in rationale. Two new fixtures reproduce the schema/domain failures and successful repair. Total suite84passed. Real v3 rerun pending; do not infer superiority from unequal attempted coverage.

Planning estimate from this small nonrepresentative pilot: Luna roughly$2–$6 and3–4h for500 at observed two-worker throughput; 25–50 Sol strategy escalations could add approximately$2.66–$5.33 using the same token mix. These are sensitivities, not approved budgets or measured500 performance. Different case mix, model verbosity, vision reuse, rate limits and retries can change them. Need paired stronger-model results and a broader obligation-stratified pilot before selection.

Each executable experiment manifest must include run ID, UTC timestamp, git revision plus working-tree source hash, input/case split, prompt/schema/config hashes, model/effort/vision settings, actual response IDs, token usage, price source/date, run wall time and failures. Never reuse cached plans across incompatible manifests. Keep best validated run immutable for rollback.

Representative pilot selection is obligation-stratified: simple cost, net/per-ad signed values, pending audit, lower-bound secondary floor, pooled/confounded comparisons, shared caps, whole blocks, forecast reservations, portfolio/local constraints, uncertain language, image/video, priced and deadline tests. Select from development samples first and use scored cases only as unlabeled source-driven checks. No expected sample outputs go into runtime prompts.

## Representative v4 and review repair candidate — 2026-12-13

REP-004:14 deliberately difficult requests, Luna medium2workers, max4096output,165generations and1124146tokens, $0.094237,452.972seconds. Independent Sol medium:14generations,145508tokens,$0.396336,112.861seconds. Combined$0.490573,1269654tokens.14/14 plans and critiques completed. Original source snapshots,CSV,traces,critiques and audits retained. Original offline3FAIL/11REVIEW was recalibrated to0FAIL/14REVIEW by accepting matching outer quotation marks; original semantic5FAIL/9REVIEW was not overwritten. Five paid response truncations motivate8192cap; their usage stays counted.

Manual adjudication: case34 hypothetical-edit timing and459future-scope/cash redefinition were overstrict critiques.636had a real unsupported zero-fee/published-fee claim.642misplaced an Eastern English comparison arm in Pacific.71lost a model-provided concrete creative contrast during deterministic composition. Production fixes are generic; no per-case output patches. Detailed evidence: `code/runs/representative-v4/review-v3/adjudication.md`.

REP-005 planned: same14source-only requests, Luna planning plus independentSol judging, at mostoneSol repair/recheck, shared$2/250-call ceiling,8192outputcap. Preserve earlier attempts and all costs. PersistentFAIL blocksCSV. Compare final grounding and violations withv4, inspect unnecessary holds and unsupported funding. This measures a staged repair architecture; it does not isolate every component's causal contribution. No live results yet.

## REP-005 actual result and v6 correction

Representativev5 attempted14andcompleted13;noCSV. First-passsemantic4FAIL/10REVIEW;fivereplans(34,459,68,642plus513creativehold),final1FAIL/13REVIEW. SolrepairandsubsequentSolcritiquearethesamemodelinseparatecontexts,notindependentmodelconfirmation. Independentofflineauditalso1FAIL/13REVIEW. Actual149Lunagenerations(803020input+94209output,$0.079749)and74Solgenerations(532261input+30969output,$0.943035),combined223generationcalls,1460459tokens,$1.022784,533.511secondsat2workers. Oneadditionalmodel-listGET;zerounknowncharges. Denominator14includesfailedcaseandallrepaircosts.

Thepersistent459errorwasadeterministiccompositionbug:StandardnarrativereceivedAcceleratedtop-levelquotevalues. V6bindsexplicitquoted_slottoitsownpublishedrow;asummaryusesnestedalternativeswithoutaninventedaggregatequote. Allcompletedtrialsmustalsohaveamodelinterpretation. Independenthardauditfailuresnowtriggerrepair/blockregardlesssemanticopinion;numericprefixischeckedseparatelyfromfullsemanticprose.145localtestspassed. Focusedlivevalidation34/459/642/71pendingunder$2;nonewlabelorcase-specificproductionlogicintroduced.

Straightbiased-pilotscaling:$1.022784/14*500=$36.53;533.511s*500/14*(2/4)=9526.98s(~2.65h)at4workers. Fullselectedcase/cache/ratelimit/repairmixunknown. A$60proposedceilingaddsheadroomandrequiresuserapproval;itisnotanexpectedbillorclaimof500performance.

## Focused v6 and selected full configuration

The four-case v6 recheck completed 4/4 with zero independent hard failures and four REVIEW verdicts. Actual cost $0.292791, 71 generations, 406,355 tokens and 241.171 seconds with two workers. One Sol replan corrected case34’s interpretation of the qualifying order window. This verifies the slot/interface corrections and exercised hard-audit gating; it is a targeted regression, not a new holdout or official accuracy measure.

Selected full configuration: Luna medium planning/vision, separate Sol medium critique, at most one Sol re-investigation/recheck, 8,192 output tokens, 16 tool rounds, four workers, 12,000 generation attempts, and one shared $40 ceiling explicitly approved by the user. No model output, expected sample answer or case-specific override is used as a scored lookup. All earlier pilot calls remain separate from full-run usage. Full results pending.

## V7 correction gate and replacement launch

All six affected validation requests (47,50,52,55,70,77) completed with zero hard failures and six REVIEWs. Actual usage: 48 Luna generations ($0.025049) and 16 Sol generations ($0.189471), 359,951 tokens total, exact combined $0.214519570, 158.01 seconds with two workers. Case70 had an initial narrative claim of zero headroom that contradicted the additional-spend cap; one Sol replan corrected it. This is another targeted source-grounding correction, not a new holdout.

The cumulative launcher then started scored-reviewed-v7 automatically. Old conservative debit $4.524416705 + new validation $0.214519570 + replacement maximum $35.26 = $39.998936275, within the explicit $40 authorization. Source and launcher are frozen. Final 500-case outcomes and usage remain pending. Early 10/500 completion without failures is a progress observation, not an accuracy estimate.

## Final recorded-decision recovery — complete, no new paid calls

User declined further paid API work. The finalizer selected the latest actual completed decisions from reviewed runs:495 from v7,3 from v8,2 from v8b. It verified input/source/checkpoint/trace/provider provenance and recomputed every record through the current solution. Only generated comparison count labels changed in three cases. No previous CSV was consumed or row patched. This is a recovery phase, not a new model-quality experiment. Cached semantic opinions retain their original plan digests; every final record received a fresh independent raw-source audit.

Final result:500/500outputrecords,3PASS/497REVIEW/0FAIL,166coretests+5launcherfixtures. Actual contributing series:4,927responseattempts,32,861,866tokens,$19.53172786recorded+$0.08910675held. Finalization made zero API requests. Full-work conservative accounting:$24.359770885 under the original$40; no spending increase approved. Code ZIP6,688,444bytes and CSV4,122,022bytes verified. Transcript remains provisional until session closure/export; no upload.
