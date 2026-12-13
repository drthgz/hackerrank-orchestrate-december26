# Decision log

## D01 — Native agents with exclusive file ownership
2026-12-12. Five parallel read-only investigations used native subagents. Model registry supports explicit development routing. Data/runtime implementation use Sol, quantitative/evaluation use Astra high, creative uses Terra high. Lead owns shared contracts, integration, log and decisions. Workers return entries to lead, preventing concurrent log writes. Project `.codex/` is read-only; use native tools and durable handoffs instead of overwriting configuration.

## D02 — Standard-library Python core
Python 3.14.10 is available, but OpenAI SDK, Pydantic, pytest, scipy, pip and uv are absent. Use sqlite3/Decimal/dataclasses/unittest and direct Responses REST; Pillow and FFmpeg are available for media. This avoids setup risk while keeping APIs replaceable and dependency declarations explicit.

## D03 — Retain visible snapshots and definition provenance
There are 167 revised outcome keys and 76 revised secondary keys, with pending revisions and later operational exports. Keep every visible revision. Selection must respect exact success-event definition and audit authority, not timestamp alone. Record selection reasons and independently recompute.

## D04 — Hybrid is candidate, not proven winner
Official task requires meaningful retrieval/creative/comparison reasoning. Deterministic baseline reproduced sample arithmetic during discovery but cannot certify strategy for all scored requests. Build baseline and evaluator immediately; adopt hybrid only after comparative pilots. No worked-answer runtime lookup or case-specific decision branches.

## D05 — Honest regression split
Reserve campaigns 05,08,11,17,21,22,24,27 (10 sample cases) as locked regression; other 27 development. All examples were inspected during discovery, so this is not a blind holdout. Report counts and sample limitations, add synthetic adversarial tests and campaign-level failure analysis.

## D06 — API and submission gates
No API spending ceiling was supplied. Minimal smoke/cost-estimation pilots only; expensive 500-case run needs user approval and configured ceilings. Sandbox explicitly disables network and DNS failed for api.openai.com. Build/test fixture transport locally; verify real API in an authorized network-enabled terminal. Never bypass the restriction or count mocked calls as model evidence. No upload/final submission without explicit confirmation.

## D07 — Preserve truthful finalization
Scored usage/evaluation placeholders remain marked incomplete until the actual final run. Current coding session has no matching local rollout; finish then export through supported surface. Do not copy unrelated local sessions or describe active traces as finished.

## Final recovery after budget stop

The user prohibited further paid calls. Reusing final-plan checkpoints silently after source changes was rejected. Instead, a generic offline finalizer verifies the original strategy and data hashes, trace/checkpoint digests and provider response/usage IDs, selects actual successful model decisions, then reruns the current numerical engine and composer for every case. It permits only a proven generic comparison-label correction; any changed strategy, metric, allocation or rationale blocks publication. A new independent source audit checks all500. This preserves actual agent work without copying expected answers, editing CSV rows or claiming fresh model review. Provenance and cached-review limits are included in the archive.
