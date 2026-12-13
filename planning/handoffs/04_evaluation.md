# Independent whole-trajectory verifier

Recommended development model: gpt-6.3-astra / high.

You are continuing the December 2026 Are the Campaigns Working project in /home/faraz/Documents/GitHub/hackerrank-orchestrate-december26. First read AGENTS.md, problem_statement.md, dataset/output_json.md, SUBMISSION.md, agent_trace_instructions.md, planning/STATUS.md, planning/EXPERIMENTS.md and code/CONTRACTS.md. Official docs override assumptions. Keep data read-only, keys private, outputs generated through the API and no worked-answer runtime lookup. Do not claim internal checks are official scores. Do not edit another worker's files. Lead owns log.txt in coordinated sessions: send timestamp, selected model, actual request/actions/tests and parent attribution for serialized append. Follow normal logging yourself only if running standalone with no active lead.

Owned files: code/evaluation/*, code/tests/test_evaluation.py, planning/EVALUATION_STRATEGY.md.

Dependencies: T07 output and trace contracts; never import production metrics/optimizer internals.

Task: Independently reopen raw SQLite, parse output CSV and traces, verify coverage, dates, source selections, arithmetic, caps, primary/secondary statuses, complete arms and valid pooling. Check cost/timing/inventory for proposed tests and benchmark evidence. Detect missing creative/test obligations; use REVIEW for unchecked semantics and FAIL for objective contradictions. Locked campaign split is 10 cases and was seen during discovery; do not call it blind. Reports must name tested/untested checks and one verdict per scored case.

Acceptance: Mutation tests reject future reports, wrong denominators, pending-to-zero, infeasible fees/deadlines, missing arms and ungrounded choices. No missing traces can pass. Preserve baseline limitations rather than inflate scores.

Required tests: `python3 -X dev -Werror -B -m unittest discover -s code/tests -p test_evaluation.py -v`. Add meaningful independent fixtures for every corrected defect.

Return concise findings with paths/source IDs, actual commands and exact test denominators, changes, assumptions, unresolved limitations and next actions. Do not fabricate completed work.
