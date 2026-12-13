# Current checkpoint — 2026-12-13 07:42 UTC

Old scored v6 is STOPPED. User launched the corrected cumulative-budget v7 workflow. Inspect `code/runs/final-approved40-v7/state.json` and STATUS.md first. Validation completed 6/6 with zero hard failures; full v7 is now running with a $35.26 ceiling. Do not relaunch the old v6 command or edit frozen runtime/launcher source.

User authorization is **$40 aggregate**, including stopped v6, new validation and replacement. Old conservative debit is $4.524416705, leaving at most $35.47 before validation. New validation cost $0.214519570; replacement cap $35.26. Maximum combined conservative debit is $39.998936275. The wrapper preserves that cap on resume. Use `python3 -B planning/run_final.py --resume` only after a stopped workflow; no new allowance is implied.

All 149 core and five launcher tests pass; all 131 inputs remain unchanged. Generic v7 citation/scope/single-quote/literal-reference fixes are applied, not just staged. New full path is `code/runs/scored-reviewed-v7`. No final output or archives selected; no upload authorized. Deadline12:30UTC/06:30Central. Current native development trace still needs a completed export or honest missing-export record.

# Resume handoff

Start with `planning/STATUS.md`, `TASKS.md`, `EXPERIMENTS.md`, `RISKS.md`, `code/CONTRACTS.md`, and official `AGENTS.md`, `problem_statement.md`, `dataset/output_json.md`, `SUBMISSION.md`, `agent_trace_instructions.md`. Read current files rather than relying on old chat summaries. All kickoff data must stay intact; never patch a generated output row or use sample plans as runtime labels.

Current candidate is a Python hybrid: model tools choose evidence and interpret strategy/creatives, deterministic engine reconstructs cutoff facts/metrics/constraints, separate evaluator independently reopens SQLite. `python3 code/main.py` runs the offline numeric baseline. It does **not** mean the hybrid is validated. API mode requires an explicit spend ceiling; >20 cases also requires user approval and `--approved-full-run`. The root .env is ignored; never print/source it or place its contents in logs/prompts/archives.

Core commands from the repository root:

```bash
python3 -B -m unittest discover -s code/tests -v
python3 -B code/main.py --run-dir code/runs/baseline-new --output code/runs/baseline-new/output.csv --workers 3
python3 -B code/evaluation/main.py --run-dir code/runs/baseline-new --output code/runs/baseline-new/output.csv --evaluation-dir code/runs/baseline-new/evaluation
```

Read-only SQLite inventory and observations are documented in DATA_DICTIONARY/METRIC_POLICY/CREATIVE_PIPELINE. Temporal retrieval retains all visible revisions; metric selection must distinguish signed qualification audits from operational exports and newer pending audits. Pool only audited disjoint compatible cohorts. Source IDs, originals and exclusions remain in traces. `benchmark` is separate from client rollout and peers need explicit retrieval.

Native development models were explicitly assigned: data/runner gpt-6.2-sol high, quantitative/eval gpt-6.3-astra high, creative gpt-6.1-terra high, runtime gpt-6.2-sol medium. Lead exact runtime selector is not exposed. Native agents worked in the same checkout with exclusive files. Only lead appends shared `log.txt`, serializing worker summaries. Project `.codex/` is read-only; no custom configuration was overwritten. Standalone prompts under handoffs/ are continuation aids.

Network is disabled for this workspace (`CODEX_SANDBOX_NETWORK_DISABLED=1`); do not bypass it. User successfully ran the actual tiny smoke in a normal local terminal, verifying gpt-6-luna entitlement and structured output. Both models completed the paired4-case v3 pilot. The14-case representative-v4 plan/judge run is complete; inspect its preserved artifacts and review-v3 adjudication. A revised integrated review/repair pilot is being locally tested; STATUS.md is authoritative. No full-run API budget or upload is approved. Check live-smoke/pilot artifacts for measured usage. Fixture calls are never counted as actual model experiments.

Submission finalization (after the selected run is validated):

1. Freeze the selected run fingerprint, root output.csv, 500 case traces, evaluation verdicts and same-run usage report. Preserve best validated artifacts, not merely newest output. Stage runnable code/prompts/config/dependencies/README plus scored traces and reports; exclude dataset/.env/cache/dependencies/development history. Use a fresh clean staging directory and fresh ZIP. Extract and reproduce with provided data before upload.
2. Finish the coding sessions being exported. This active Work Mode session has **no matching local rollout** under the inspected standard paths. The app read_thread attempt was unavailable. Recheck after closure or use the supported conversation export. Preserve original structured format and related subagent sessions if available. Do not copy older unrelated Bane_of_hell sessions. Record any missing exports/redactions honestly.
3. Keep log.txt append-only. Its initial prompt entry explicitly marks a summary rather than a verbatim export; ensure the completed conversation export preserves the full original user instruction. Do not claim complete history while this session is still running. Agent-trace archive needs development sessions; scored runtime traces go in code.zip.
4. Inspect staged copies for keys/tokens/private data. Build agent-trace.zip and outer chat_transcript.zip with exactly log.txt and agent-trace.zip at root. Verify archive integrity and size. Do not put nested archives in code.zip.
5. Verify live December slots/formats/deadline. Official challenge link is in REQUIREMENTS.md; direct challenge fetch was unavailable. Present manual browser upload and optional MCP-assisted upload when asked. **Do not upload or finalize without explicit user confirmation.**

Deadline verified: December 13, 2026 12:30 UTC (06:30 Central); interview closes 13:30 UTC (07:30 Central). Reserve from 10:30 UTC for final contingencies. Local source hashes are recorded by the runner; git HEAD alone does not describe uncommitted changes.
