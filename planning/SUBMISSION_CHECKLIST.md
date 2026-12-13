# Final submission gate — not yet satisfied

Verified deadline: December13,2026 at12:30UTC /06:30Central. Reserve10:30–12:30UTC for final correction/packaging. The general official guide says each upload can be50MB; verify selected December live slots/formats before upload. Do not upload or finalize without explicit user confirmation.

Before choosing the final run:

- Compare actual baseline/hybrid/model experiments on identical cases, including failure rate, semantic obligations, creative grounding, numerical/constraint checks, latency and cost. A completed HTTP call or valid CSV is not decision correctness.
- User approves the concrete full-run spending proposal. Use a fresh run directory/ledger with explicit ceilings; include retry/repair/vision charges and document any reused observations separately.
- Run500scored cases through the actual API. Exactly500unique plans and root output.csv must come from that run; no patched rows or manually filled results. Failures block publication. Keep the best validated run unchanged for rollback.
- Run independent evaluator on actual CSV and500traces. Hard schema/coverage/cash/eligibility/temporal/numerical violations must be zero. Resolve strategic failures and explicitly document review limits. Copy only the selected run's verdicts and actual usage report into the final report paths.

Clean code stage:

- From the repository root, run the offline packager after the selected run has published the repository's `output.csv`. Use fresh paths for both destinations.

  ```bash
  python3 -B code/package_submission.py \
    --run-dir path/to/completed-scored-run \
    --output output.csv --stage submission-stage --archive code.zip
  ```

- The packager reads the selected run's captured source snapshot and verifies its hashes. Runs that predate source snapshots need a fresh scored run. It compares each CSV record to its trace and checkpoint, verifies the saved usage report against the same run's ledger, and runs the independent evaluator with the supplied kickoff inputs. Any hard FAIL blocks publication of the ZIP. Check `submission-stage/evaluation/evaluation.md` for remaining REVIEW verdicts or the audit findings if the ZIP was blocked. A failed attempt may leave the fresh staging directory for inspection.
- The packager checks archive membership, CRC, extracted file digests, and whether the extracted agent and evaluator entry points start. The README gives the full reproduction command, which can have provider costs in hybrid mode.
- Allowlist runnable root modules, evaluation Python, required prompt/schema files, safe credential-free configuration template, dependency declarations and solution README. Do not recursively include all of code/runs or source snapshots.
- Put selected scored traces at the documented trace path. Include500case verdicts at evaluation/evaluation.md and same-run provider/model/call/token/cost report at evaluation/usage_report.md.
- Exclude supplied dataset, actual .env, credentials/private keys/auth/config stores, cache, installed packages, build artifacts, .git, editor files, pilot histories and development-agent exports. A blank .env.example is a template, not the actual .env.
- Create a fresh code.zip with solution files directly at archive root. No second ZIP inside. Inspect members, extract to a new directory, install declared dependencies, pass the supplied dataset path explicitly and reproduce using documented commands.
- Check archive size. Measurements for sizing only:500offline traces totaled9.62MB raw/1.64MB compressed; four live pilot traces0.39MB raw/0.052MB compressed. These do not replace actual final archive checks.

Output:

- Exact published eight-column header; UTF-8 and LF; one parsed record for every scored case; JSON arrays of objects with compact single-line JSON; no NaN/Infinity, duplicate cases or missing IDs.
- Preserve statuses and units; pending undefined values null, measured zero numeric0. Reconcile rollout+unallocated to budget; proposed tests do not reduce rollout residual.
- Check source IDs/creative timestamps/comparison arms, test affordability and reporting deadline, and numerical direction in prose.

Development transcript:

- Continue append-only log.txt with actual turns, summaries/omissions/redactions labeled, selected native agent metadata and serialized worker entries. Exact lead model unavailable must remain a note, not an invented selector.
- Finish all coding sessions before collecting complete exports. Collect the current Work Mode session manually after closure using the supported export and document any missing structured history. The standard local rollouts checked so far belonged to other projects.
- Stage only challenge-related completed sessions and associated native subagent sessions. Inspect copies for credentials, tokens, private data, screenshots and attachments. Preserve structured originals where possible.
- Fresh agent-trace.zip contains staged development sessions. Fresh chat_transcript.zip contains exactly log.txt and agent-trace.zip at its root; test both archives. Runtime scored traces belong in code.zip, not this development archive.

Final review:

- Present code.zip, output.csv and chat_transcript.zip with selected run ID, exact coverage, evaluation limitations, actual cost and reproduction command.
- Offer manual browser upload or optional Orchestrate MCP-assisted upload. Verify the December challenge context. User approves concrete files and confirms upload/final submission; do not infer authorization from local packaging work.
- Complete the30-minute AI interview before its13:30UTC /07:30Central closing time. Explain actual experiments and three real trace stories; distinguish tested facts, hypotheses and unimplemented ideas.
