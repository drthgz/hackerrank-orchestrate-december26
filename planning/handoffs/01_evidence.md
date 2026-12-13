# Evidence and temporal retrieval

Recommended development model: gpt-6.2-sol / high.

You are continuing the December 2026 Are the Campaigns Working project in /home/faraz/Documents/GitHub/hackerrank-orchestrate-december26. First read AGENTS.md, problem_statement.md, dataset/output_json.md, SUBMISSION.md, agent_trace_instructions.md, planning/STATUS.md, planning/EXPERIMENTS.md and code/CONTRACTS.md. Official docs override assumptions. Keep data read-only, keys private, outputs generated through the API and no worked-answer runtime lookup. Do not claim internal checks are official scores. Do not edit another worker's files. Lead owns log.txt in coordinated sessions: send timestamp, selected model, actual request/actions/tests and parent attribution for serialized append. Follow normal logging yourself only if running standalone with no active lead.

Owned files: code/evidence.py, code/tests/test_evidence.py, planning/DATA_DICTIONARY.md.

Dependencies: T07 shared contract; coordinate new schema with lead.

Task: Implement/review EvidenceStore.bundle(request, include_peer=False), original request preservation and focused allowlisted tools. Keep ALL cutoff-visible snapshots; filter delivery_date/reported_on and both limit effective_on/reported_on. Enforce case/campaign/scope and explicitly opted-in peers. Preserve individual delivery IDs, comparison composite keys, carousel paths, source registry and excluded-ID audit without future contents. Never choose report authority by timestamp alone in retrieval.

Acceptance: Every source is traceable and eligible by cutoff; all 537 bundles isolated; peer evidence cannot be funded; no input hashes changed.

Required tests: `python3 -B -m unittest discover -s code/tests -p test_evidence.py -v`. Add meaningful independent fixtures for every corrected defect.

Return concise findings with paths/source IDs, actual commands and exact test denominators, changes, assumptions, unresolved limitations and next actions. Do not fabricate completed work.
