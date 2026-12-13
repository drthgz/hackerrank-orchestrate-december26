# Dependency-aware execution plan

All paths relative to repository root. Exclusive ownership was used for parallel writes; the lead serializes log entries. Native agents are available, so handoff prompts are durable continuation material, not claims of external chats having run.

| ID | Priority | Dependencies | Role / reasoning | Owned files | Acceptance criteria | Required checks | Status |
|---|---|---|---|---|---|---|---|
| T01 | P0 | none | Lead / highest available | log.txt, .gitignore | Official docs read, transcript initialized, secrets/artifacts ignored | Log labels, git ignore, dataset hashes | Complete |
| T02 | P0 | T01 | Data investigator / Sol high | planning/DATA_DICTIONARY.md | Counts, joins, dates, revisions and peer boundaries mapped | All 537 case scopes, SQLite quick checks | Complete |
| T03 | P0 | T01 | Quant specialist / Astra high | planning/METRIC_POLICY.md | All objectives, secondary limits, caps, prices and timing understood | 37 worked plans and source-based examples | Complete |
| T04 | P0 | T01 | Creative specialist / Terra high | planning/CREATIVE_PIPELINE.md | Media/segments/language requirements and inspection costs mapped | 88 files, carousel paths, actual sampled asset | Complete |
| T05 | P0 | T01 | Eval specialist / Astra high | planning/EVALUATION_STRATEGY.md | Independent rubric, locked regression and mutation plan | Exact denominators, no assumed official weights | Complete |
| T06 | P0 | T01 | Runtime specialist / Sol medium | planning/RUNTIME.md | API/CLI/trace/package constraints mapped | Bundled CLI version, network state, official model docs | Complete |
| T07 | P0 | T02–T06 | Lead / high | contracts.py, CONTRACTS.md, architecture/requirements | Shared interfaces and independent ownership established | Contract review with five workers | Complete |
| T08 | P0 | T07 | Data worker / Sol high | evidence.py, test_evidence.py | Cutoff-scoped sources, explicit peers, no input mutation | 11 unit/inventory tests | Complete |
| T09 | P0 | T07 | Quant worker / Astra high | metrics.py, optimizer.py, test_metrics.py | Exact metrics, caps, valid pooling, discrete bookings and tests | 19 tests; 37 maps/270 metric pairs | Complete |
| T10 | P0 | T07 | Eval worker / Astra high | evaluation/*, test_evaluation.py | Independently verify trajectory and output, REVIEW unknowns | Mutation fixtures, all 500 verdicts | Complete wave 1 |
| T11 | P0 | T07 | Creative worker / Terra high | creative.py, test_creative.py | Real vision inputs, bounded original frames, cache/provenance | 7 tests, no invented visual inspection | Complete wave 1 |
| T12 | P0 | T07 | Runtime worker / Sol medium | runtime.py, test_runtime.py | Strict Responses, retries, bounded spending, paid attempt ledger | 10 tests incl concurrent reservations and uncertain billing | Complete wave 1 |
| T13 | P0 | T08–T12 | Lead / high | agent.py, contracts.py, test_agent.py | Meaningful tool loop and strategy with numeric safeguards/repair | Actual REST-normalization fixture, injection/citation/budget checks | Complete wave 1 |
| T14 | P0 | T13 | Runner worker / Sol high | main.py, test_main.py, README.md, requirements.txt | Atomic complete CSV, manifest and exact resume; safe API gate | Full offline run, smoke fixture, corrupted checkpoint replay | Complete wave 1 |
| T15 | P0 | T14 | Lead + evaluator / high | code/runs/baseline-scored-v1/* | Persist 500-case baseline and independent verdicts | Coverage, raw arithmetic, required semantic obligations | Complete; 111 FAIL / 389 REVIEW |
| T16 | P0 | T12,T14 | User terminal + lead | code/runs/live-smoke-01/* | Verify real entitlement and strict response | Provider response, actual usage | Complete; 48 tokens, ~$0.000010 |
| T17 | P0 | T10–T16 | Lead + specialists / high | code/runs/pilot-* | Paired real hybrid pilots, failure corrections and cost estimate | Four requested sample cases, real tools/vision/tests; no expected outputs in prompts | Paired v3 and representative v4/v5 complete; focused v6 pending |
| T18 | P1 | T17 | Lead + eval reviewer / high | planning/EXPERIMENTS.md, prompts | Compare baseline/hybrid, model/effort, vision and repair | Same case set, exact denominators, paid calls counted | Pending |
| T19 | P0 | T18,user cost approval | Lead + runtime / high | final run artifacts | Approved selected model processes 500, exact CSV/eval/usage | Zero hard violations, reviewed semantic failures, validated coverage | Blocked on pilot and spending gate |
| T20 | P0 | T19 | Submission worker / medium | staging and three local artifacts | Clean ZIP, reproducible API, no secrets/data/cache, correct traces | Extract/run/audit ZIP, < live size limit | Pending |
| T21 | P0 | T19–T20 | Lead + user | INTERVIEW_PREP.md, HANDOFF.md, completed traces | Three real trace stories, final coding-session export after closure | No fabricated experiments; current-session finalization | In progress |
| T22 | P0 | T20–T21,user confirmation | Lead + user | official upload slots | User reviews concrete artifacts and confirms upload/final submit | Live challenge and deadline check; confirmation | Not authorized |
| T23 | P1 | T11,T17 | Creative + lead / high | creative.py, agent.py, tests | Prioritize exact requested playback windows/first-second cues under frame cap | Bounds/midpoint and omitted-coverage fixtures, source-cited window selection | Implemented; integrated pilot validation pending |

```mermaid
flowchart TD
  D["Five discovery investigations"] --> I["Shared interfaces and ownership"]
  I --> N["Evidence and numeric engine"]
  I --> E["Independent evaluator"]
  I --> V["Vision and API reliability"]
  N --> B["Integrated baseline"]
  E --> B
  V --> P["Live hybrid pilot"]
  B --> P
  P --> C["Compare and correct"]
  C --> F["Approved full run"]
  F --> S["Validate, package, export"]
  S --> U["User-confirmed submission"]
```

Time budget uses the verified deadline, not a fixed 16-hour assumption. Targets in UTC (subtract six hours for Central): discovery/interfaces by Dec 12 20:45; baseline/evaluator by 22:00; live hybrid integration by Dec 13 00:30; comparative evaluation through 06:00; selected full run through 08:30; corrections/freeze by 10:30; **10:30–12:30 reserved for final validation, packaging and submission contingencies**. Interview closes 13:30 UTC; start it with enough time for the stated 30-minute interview. Adjust from measured pilot/full-run latency, preserving the final two-hour buffer.

Automatically delegated: source inventory/retrieval, numeric engine, creative adapters, transport and independent verification. Lead decisions: qualifying-definition disputes, shared interface/schema changes, integration failures, experiment selection, quality/cost gates, final artifact selection and interview explanations. User decisions: expensive full-run budget and final upload/submission. Network-enabled terminal execution is temporarily needed because this workspace disables network.

## Follow-up work

| ID | Priority | Dependencies | Role / reasoning | Owned files | Acceptance criteria | Required checks | Status |
|---|---|---|---|---|---|---|---|
| T24 | P0 | T17,T23 | Independent judge / Astra high | evaluation/judge.py, test_judge.py | Source-grounded semantic critique with strict identity and cutoff citations | Mutation/fixture tests, live calibration before full run | Implemented; v4/v5 live critique and local calibration complete |
| T25 | P0 | T24 | Runner / Sol medium | experiments.py, runner tests | Fourteen-case mixed-source pilot, stage ceilings and combined real usage | End-to-end fixture coverage and incomplete-run gates | Complete; v5 shared-ledger run measured, v6 focused validation pending |
| T26 | P1 | T19 | Submission worker / Sol medium | package_submission.py, test_packaging.py | Safe stage, selected500source/trace/CSV/report integrity, clean ZIP | Fixture archive guards, actual final run after quality gate | In progress |

## Current execution checkpoint — December 13, 06:59 UTC

All 145 local tests pass. Representative v5 completed 13/14 cases and preserved the remaining failure. The quote-slot composition fix is implemented; focused v6 is running before the full-run quality gate. Independent audit failures now override semantic opinions, and all completed trials require a model interpretation. The packager has eight tests and generates the exact selected reproduction command. No full-run spending or upload is authorized. See STATUS.md for current measurements and FULL_RUN_PLAN.md for the proposed launch configuration.

The full-run and packaging modules are ready for automatic delegation after approval. Lead retains responsibility for interpreting failures, choosing the final artifacts, and explaining uncertainty. Read-only native review can continue while immutable API source is frozen; no concurrent writes to the same module are allowed.

## Final milestone overrides — complete

T19:500/500 finalized from verified actual model decisions, with zero new paid calls after the stop instruction. T20:code.zip/output.csv complete and verified; chat_transcript.zip prepared provisionally pending closure/export. T21:interview guide, real examples, final handoff and transcript-finalization procedure complete; native export limitation explicit. T22:upload/final submission remains unauthorized. Earlier table statuses are historical. Final authority:STATUS.md and SUBMISSION_READY.md.
