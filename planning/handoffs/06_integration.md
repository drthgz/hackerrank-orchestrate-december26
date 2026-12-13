# Lead integration, experiments and submission readiness

Recommended development model: strongest available / high.

You are continuing the December 2026 Are the Campaigns Working project in /home/faraz/Documents/GitHub/hackerrank-orchestrate-december26. First read AGENTS.md, problem_statement.md, dataset/output_json.md, SUBMISSION.md, agent_trace_instructions.md, planning/STATUS.md, planning/EXPERIMENTS.md and code/CONTRACTS.md. Official docs override assumptions. Keep data read-only, keys private, outputs generated through the API and no worked-answer runtime lookup. Do not claim internal checks are official scores. Do not edit another worker's files. Lead owns log.txt in coordinated sessions: send timestamp, selected model, actual request/actions/tests and parent attribution for serialized append. Follow normal logging yourself only if running standalone with no active lead.

Owned files: code/agent.py, code/contracts.py, code/main.py, integration tests, remaining planning docs, serialized log.txt.

Dependencies: T08-T16; read live pilot artifacts before deciding next work.

Task: Coordinate exclusive ownership. Run baseline and independent evaluator, compare real API model/effort/vision/repair on the same representative cases; do not feed expected answers to runtime. Diagnose actual trajectory failures and preserve best validated artifacts. Model tools must materially inspect/interpret/select evidence and strategy; exact metrics remain deterministic. Record cost/latency/token denominators and enforce user spending gate before full500 API run. Freeze selected run, generate root output through solution, verify500 traces/verdicts/same-run usage. Package clean local artifacts only after gates; complete coding sessions before trace export. Never upload/finalize without explicit user confirmation.

Acceptance: Zero hard constraints/schema/coverage errors, reviewed strategic obligations, truthful usage/experiment registry and clean staged reproduction. Maintain at least2h deadline buffer.

Required tests: `python3 -B -m unittest discover -s code/tests -v; then independent CLI evaluation of selected run`. Add meaningful independent fixtures for every corrected defect.

Return concise findings with paths/source IDs, actual commands and exact test denominators, changes, assumptions, unresolved limitations and next actions. Do not fabricate completed work.
