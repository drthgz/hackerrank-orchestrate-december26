# Shared interfaces — v1

Python 3.11+, standard library for core logic; Pillow/FFmpeg optional creative adapters. Modules live directly under `code/` and support both package and script imports. Public records are JSON-compatible dictionaries; typed output definitions live in `contracts.py`. No module reads worked outputs at runtime.

## Evidence (`evidence.py`)

`load_requests(path) -> list[dict]` preserves request columns and strings.
`EvidenceStore(dataset_dir).bundle(request, include_peer=False) -> dict` returns:

- `request`: original request dictionary (explicit fields authoritative).
- `brief`: `{source_id, path, text, sha256}`.
- `scopes`, `ads`, `deliveries`, `outcomes`, `secondary`, `limits`, `comparisons`, `segments`: lists of original database row dictionaries. Scopes include excluded case scopes so rejection is explainable. Ads belong to the campaign; explicitly requested peers are labeled and can never receive allocations.
- Reports include ALL cutoff-visible snapshots (not just the latest), because measurement definitions and audit authority matter. Deliveries require delivery_date <= as_of; reports require reported_on <= as_of; limits ALSO require effective_on <= as_of. Default selection is latest only among matching qualifying definitions. Do not hide pending revisions.
- `source_registry`: source ID -> `{kind, record}`; comparison IDs map to all arm rows. Include case ID, brief and creative IDs. No future values enter bundle or registry. `retrieval_audit` summarizes table filters/counts and excluded record IDs/reasons without future contents.

`EvidenceStore.tool(name, arguments, request)` may expose focused brief/scope/performance/comparison/peer/creative-metadata tools using the same bundle and immutable case boundary. Tool API is optional in wave 1; `bundle` is required. Never mutate inputs or `.env`.

## Analysis (`metrics.py`, `optimizer.py`)

`analyze(bundle, interpretation=None) -> dict` returns `metrics`, `candidates`, `evidence_refs`, `comparisons`, `notes`, `selected_reports`, `test_terms`. `metrics` obeys the published field guide, with optional delivery_ids, raw counts, projections and bounds. `selected_reports` maps delivery ID to selected outcome/secondary source records and reasons. Candidates include ad_variant_id, scope_id, spend_usd, qualifying_outcomes, efficiency, primary/secondary statuses, meets_limit, source_ids, max_spend_usd and explicit exclusion reasons. Retain invalid/pending candidates for explanation.

`optimize(bundle, analysis, interpretation=None) -> dict` returns `allocations`, `unallocated_budget_usd`, `notes`, `alternatives`, and optional `test_terms`. Each allocation: `{ad_variant_id, scope:{scope_id}, allocation_usd}`. Use exact Decimal calculations internally, then emit finite JSON numbers. Numeric baseline may conservatively extract terms from quoted request/limit text, but document unsupported semantics. No case-ID branching.

`interpretation` is an optional LLM-produced dictionary: `summary`, `evidence_requests`, `report_overrides` (delivery_id/outcome_report_id/secondary_report_id/reason/source_ids), `excluded_pairs` (scope_id/ad_variant_id/reason/source_ids), `pool_groups` (delivery_ids/reason/source_ids), `terms` (type/value/unit/ad_variant_id/scope_id/source_ids/quoted_text), `creative_requirements`, `test_requirements`, `uncertainties`. Every override is checked against visible source records. Original structured request fields cannot be changed. The lead integration accepts missing optional fields and fails closed on invalid ones.

## Creative (`creative.py`)

`CreativeInspector(dataset_dir, cache_dir, client=None)` provides `inspect(ad, request, segments=None) -> dict`. Return `ad_id`, `assets`, `observations`, `inspected`, `limitations`, `source_ids`. Observations carry source_id/path/timestamp_ms or window_ms, observed text/detail, confidence, model, prompt_version. No client => metadata/copy only, `inspected=False` for visual contents. Do not invent visual claims from filenames. Actual model transport is injected; support `client.respond(input=..., tools=..., schema=..., purpose=...) -> dict`.

Cache key includes bytes hash, selected frames/windows, model, prompt and observation schema versions. All carousel paths are separate ordered assets. Image data is sent as input_image, never saved in traces. Extraction fails closed; timestamp bounds refer to original video. Audio unsupported must be explicit.

## Runtime (`runtime.py`)

`RuntimeConfig` includes model, reasoning_effort, max_output_tokens, max_calls, max_cost_usd, timeout_seconds, retries, optional prices. Default cost ceiling prevents accidental full runs; CLI requires explicit ceiling for API mode. `ResponsesClient(config, run_dir, transport=None)` safely reads root .env when needed, never logs auth, supports `list_models()` and `respond(input, tools=None, schema=None, purpose='decision') -> dict`. Return raw Responses-style output plus normalized `text`, `tool_calls`, `usage`, `model`, `id`. Fixture transport is injectable; document its callable signature. Tool continuation can be driven by lead integration. Handle incomplete/refused output, rate limits, transient failures and uncertain billing. Record all attempts (including failed validation) in append-only usage ledger; guard ceiling with lock.

Provide canonical hashing, atomic JSON checkpoints and `write_usage_report(run_dir, output_path, request_count)` if convenient. Reuse only exact fingerprint matches. Never include credentials, base64 image bodies or unrelated exports.

## Evaluation (`evaluation/`)

`evaluate(dataset_dir, csv_path, traces_path, report_path) -> list[dict]` independently reads raw SQLite and CSV; does NOT import production metric/optimizer internals. It may import contracts/standard parsing. Verdict has case_id, verdict PASS/REVIEW/FAIL, findings by evidence/reasoning/decision, tested obligations and explicit unchecked limitations. Standard CLI is `python3 code/evaluation/main.py --dataset-dir ... --requests ... --run-dir ... --output ... --evaluation-dir ...`.

Per-case trace `code/runs/<run>/traces/<case_id>.json`: `{case_id,as_of,mode,request,brief,retrieved_sources,retrieval_audit,selected_reports,pooled_groups,constraint_sources,creative_observations,tool_events,analysis,alternatives,interpretation,plan,plan_digest,errors}`. `retrieved_sources` is list of IDs; full source registry may be stored too. Evaluation accepts a directory of case JSON traces. Lead will write trace adapter fields as needed. Do not call absent traces a pass.

## Ownership

- Data worker: evidence.py, tests/test_evidence.py, planning/DATA_DICTIONARY.md.
- Metrics worker: metrics.py, optimizer.py, tests/test_metrics.py, planning/METRIC_POLICY.md.
- Creative worker: creative.py, tests/test_creative.py, planning/CREATIVE_PIPELINE.md.
- Runtime worker: runtime.py, tests/test_runtime.py, planning/RUNTIME.md.
- Evaluation worker: evaluation/*, tests/test_evaluation.py, planning/EVALUATION_STRATEGY.md.
- Lead: contracts.py, agent.py, main.py, remaining planning documents, integration tests, .gitignore, log.txt.

All workers report their session/changes/tests to lead. Only lead appends the shared log, serializing worker entries with parent/model attribution. No concurrent shared-file edits. All workers read this contract before writing and flag incompatible changes promptly.
