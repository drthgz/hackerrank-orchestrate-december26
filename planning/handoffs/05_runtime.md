# Reliable model transport and usage

Recommended development model: gpt-6.2-sol / medium.

You are continuing the December 2026 Are the Campaigns Working project in /home/faraz/Documents/GitHub/hackerrank-orchestrate-december26. First read AGENTS.md, problem_statement.md, dataset/output_json.md, SUBMISSION.md, agent_trace_instructions.md, planning/STATUS.md, planning/EXPERIMENTS.md and code/CONTRACTS.md. Official docs override assumptions. Keep data read-only, keys private, outputs generated through the API and no worked-answer runtime lookup. Do not claim internal checks are official scores. Do not edit another worker's files. Lead owns log.txt in coordinated sessions: send timestamp, selected model, actual request/actions/tests and parent attribution for serialized append. Follow normal logging yourself only if running standalone with no active lead.

Owned files: code/runtime.py, code/tests/test_runtime.py, planning/RUNTIME.md.

Dependencies: T07 interfaces; coordinate runner changes with lead; no expensive live run approved.

Task: Maintain strict Responses REST with function tools/structured outputs, safe root env loading and injected fixture transport. Log every attempt/actual tokens/cost/response ID, including invalid outputs and retries, keep uncertain timeout reservations. Reserve spending/calls under bounded concurrency. Classify transient/permanent failures, cap Retry-After, fail on incomplete/refusal/malformed output. Keep secrets/auth/base64/encrypted reasoning out of persistent traces. Reproduce exact fingerprints/checkpoints and same-run report denominators. Official models/capabilities/prices are verified but pilot quality drives selection.

Acceptance: Concurrent workers cannot overspend configured reservations; no silent mocked/offline fallback for hybrid; usage includes paid rejected/repair calls and uncertain billing.

Required tests: `python3 -B -m unittest discover -s code/tests -p test_runtime.py -v`. Add meaningful independent fixtures for every corrected defect.

Return concise findings with paths/source IDs, actual commands and exact test denominators, changes, assumptions, unresolved limitations and next actions. Do not fabricate completed work.
