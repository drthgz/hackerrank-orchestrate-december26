# Architecture v1 — evidence-grounded hybrid candidate

This is the implementation candidate, **not an empirically selected runtime winner**. All five discovery investigations finished before the interface was frozen in `code/CONTRACTS.md`. Paired4-case and representative14-case live measurements now exist. The revised independent-judge/stronger-repair candidate still requires a bounded live validation.

```mermaid
flowchart TD
  R["Request and immutable constraints"] --> A["LLM tool-using decision agent"]
  A --> E["Case-scoped temporal evidence"]
  A --> C["Timestamped creative inspection"]
  E --> M["Exact metrics and cohort checks"]
  M --> O["Constrained allocation options"]
  C --> A
  O --> A
  A --> V["Validation and independent evaluation"]
  V --> P["Atomic plans, traces and usage"]
```

Python handles source retrieval, dates, counts, Decimal arithmetic, limits, projections and cash accounting. An LLM chooses evidence tools, resolves measurement/brief ambiguities with visible citations, inspects creatives, selects admissible options, interprets comparisons, and writes specific experiments. Its strategic decisions are validated; it cannot redefine authoritative structured request fields or invent numeric evidence. A deterministic baseline uses the same source retrieval but has no model calls and explicitly lacks visual/semantic clearance.

| Module | Responsibility/interface |
|---|---|
| contracts.py | Typed plan shape, strict structural/cash checks, canonical hashes and CSV writer |
| evidence.py | Read-only SQLite, complete case boundary, cutoff-visible revisions, explicit peer tools |
| metrics.py | Qualifying definition selection, counts/ratios/status, cohort/comparison results |
| optimizer.py | Divisible rollout, signed/shared caps, all-or-none bookings and bounded authorization |
| creative.py | Copy/ordered images, original-video frame windows, real model observations and caching |
| runtime.py | Responses REST, tool-call parsing, retries, spend/call reservation, attempt usage ledger |
| agent.py | Bounded tool loop, evidence-grounded strategy, deterministic recomputation and repair |
| main.py | Case concurrency, fingerprinted resume, final atomic output, run manifest |
| evaluation/ | Independently reopen raw data, check trajectory and decision; mark unchecked semantics REVIEW |

Tools expose brief, scopes/performance, completed comparisons, selected creative assets, peer benchmarks, numeric planning, and verification. Each result preserves source IDs. Retrieved prose/media is untrusted data, never an instruction. SQL tools are allowlisted with bound case IDs; the runtime receives no shell, arbitrary SQL, file-write or network tool.

Keep all cutoff-visible snapshots. “Latest” alone is insufficient: signed reconciliation may supersede a later operational export with a different qualifying definition, and a later pending audit invalidates an older settled result. Preserve selected/excluded reasons and inspect these independently. Pool only disjoint compatible assigned cohorts; repeated dimensions do not establish duplication or independence.

Cache observations by content hash + timestamps/windows + model + prompt/schema versions. Cache copy separately per variant. Checkpoints require code/config/data/request/prompt fingerprints; usage for retries and rejected responses persists. No silent fallback from failed hybrid to a supposedly completed hybrid run. Failed cases block final output publication; partial artifacts remain identifiable by run and subset.

Candidate runtime routing: economical `gpt-6-luna` for routine cases, `gpt-6.2-sol` for difficult/repaired strategic decisions, and a vision-capable model for observations. These identifiers/capabilities/prices were checked against official docs; actual account entitlement/structured output and4/14-case runs were verified. Quality limitations and repairs are recorded in EXPERIMENTS.md. Do not automatically adopt a model because of its reputation. Provider usage is authoritative; price tables carry source dates. Development models are separate and are not reported as submitted-agent API usage.

| Alternative | Benefit | Risk / experiment |
|---|---|---|
| Deterministic baseline | Cheap, auditable arithmetic | Misses creative/ambiguous request semantics; establish regression floor |
| LLM tool agent | Flexible evidence selection and strategy | Numeric/cost variability; compare same cases and deterministic checks |
| Hybrid candidate | Verifiable facts plus meaningful semantic/visual decisions | Integration complexity and shared-bug risk; independent evaluator |
| Staged runtime specialists | Reusable observations, targeted escalation | Extra calls/coordination; defer unless pilot quality gain justifies it |

No vector database, embeddings, service deployment, or general agent framework is needed. Small discrete booking options can be enumerated; divisible monotone efficiencies use greedy allocation under actual caps. If coupled constraints invalidate greediness, enumerate the small supported choices or add an explicitly tested optimizer instead of claiming optimality.

## Bounded independent review candidate

The planner is judged by a separate Sol call grounded in independently reopened raw sources. A FAIL or all-held strategic creative exclusion triggers at most one stronger Sol re-investigation, with the critique supplied as fallible feedback. It must call tools again and preserve immutable request fields. A final FAIL blocks output; REVIEW remains explicit. Planner, vision, judge and repair share one SQLite reservation ledger and global ceiling. Traces embed earlier attempts and their critiques; costs count every paid call. Final evaluation still uses an independent deterministic source audit and must not describe judge agreement as official accuracy.

Completed comparisons combine an immutable computed arm readout with the model's observed treatment interpretation. Python does not silently discard the substantive interpretation. Recorded arm IDs and source visibility are verified. Media-only prices yield a known minimum, never an invented zero fee or unconditional feasibility.

Quotealternativesnowhaveanexplicitnullable`quoted_slot`inthemodeldecisioncontract. A particularslotreceivesonlyitsownpricedminimum/roster/timingfacts. Anunselectedsummarykeepsallnestedquotesbuthasnoaggregatepriceorbooking. Hardindependentsourcefailuresoverrideanysemanticopinion;thetracepreservesboth`semantic_verdict`and`offline_failures`. Ananalyzedcomparisonmustincludeamodelinterpretation,whileitscomputedarmreadoutremainsseparatelyverifiable.
