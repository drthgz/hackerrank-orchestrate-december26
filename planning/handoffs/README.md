# Standalone continuation prompts

Native agents are available and were used. These prompts let a new session resume owned modules without hidden chat history. Open a separate Codex chat in this checkout, select the recommended supported model/reasoning, paste the relevant prompt, and tell the lead its owned files before writing. Do not run a second worker against the same owned files. If ownership overlaps, use an isolated worktree and integrate through the lead.

Every worker first reads AGENTS.md, official docs, planning/STATUS.md and code/CONTRACTS.md. Keep dataset intact and credentials out of outputs. In a coordinated run, send logging material to lead; do not concurrently write log.txt. In a standalone session with no active lead, append the required session/user entries safely before implementation. Never upload, make expensive API calls or use expected outputs as runtime inputs.

| Prompt | Recommended development model | Responsibility |
|---|---|---|
| 01_evidence.md | gpt-6.2-sol / high | Read-only temporal sources and source registry |
| 02_metrics.md | gpt-6.3-astra / high | Metrics, source authority, allocation and feasibility |
| 03_creative.md | gpt-6.1-terra / high | Actual image/video observation and caching |
| 04_evaluation.md | gpt-6.3-astra / high | Independent source-based verification |
| 05_runtime.md | gpt-6.2-sol / medium | Provider reliability and exact usage accounting |
| 06_integration.md | strongest available / high | Shared contracts, pilots, failures and selection |
