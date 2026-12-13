# Complete the transcript after closing the coding session

The prepared `chat_transcript.zip` is provisional while this conversation remains active. The official agent_trace_instructions.md requires contributing sessions to finish before their complete exports are copied. The current hosted session did not have a matching local rollout, and the Codex app export/read tools were unavailable. Supporting review documents are labeled as artifacts, not native session traces.

1. Finish this conversation after downloading/reviewing the submission files.
2. Use the product's supported conversation or session export, if available. Stage only this project's completed exports and associated subagent exports under `agent-trace/codex/`. Preserve their original structured format when available. Inspect the staged copies; omit credentials, application auth/config stores and unrelated conversations.
3. From the repository root, run:

```bash
python3 -B planning/finalize_transcript.py --sessions-closed
```

This creates fresh `agent-trace.zip` and `chat_transcript.zip`, verifies CRC and root membership, and preserves earlier ZIPs under ignored `code/runs/transcript-backups/`. The outer archive contains exactly `log.txt` and `agent-trace.zip`.

If the product genuinely provides no export, keep that limitation explicit and use the documented missing-export fallback:

```bash
python3 -B planning/finalize_transcript.py --sessions-closed --allow-missing-exports
```

The fallback records unavailability; it does not claim native trace completeness. Do not copy unrelated old rollouts as substitutes. The active session ID recorded for selection is `6b1dabd6-9684-83ea-8236-efad0686a0f6`.

The selected `code.zip` and `output.csv` are already final and verified. Rebuilding the development transcript does not rerun the marketing agent, spend API credit, upload files or finalize the competition submission.
