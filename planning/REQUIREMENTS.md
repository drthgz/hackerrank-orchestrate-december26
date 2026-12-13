# Requirements and official sources

Authoritative local sources: `problem_statement.md`, `dataset/output_json.md`, `SUBMISSION.md`, `agent_trace_instructions.md`, and `AGENTS.md`. The user’s engineering requirements add stricter evaluation, cost approval and explicit upload confirmation. Never edit kickoff inputs or hand-patch output rows.

Verified 2026-12-12: [official December timeline and general scoring](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en). Submission ends **2026-12-13 12:30 UTC / 06:30 America/Chicago**. Interview closes **13:30 UTC / 07:30 Central**. General guide lists code/output/interview/transcript weights 30/30/30/10 but warns edition weights may vary; local December docs do not publish numerical weights. Do not treat those generic weights as independently verified December weights. Each upload limit in the general guide is 50 MB. [Challenge URL](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working) is linked by official repository README; direct page fetch was unavailable, so live upload slots still need checking before submission.

| ID | Requirement/source | Implementation | Required check |
|---|---|---|---|
| R01 | 500 scored requests, exact header/order | main.py, contracts.py | Parsed CSV coverage, uniqueness, UTF-8/LF, compact JSON |
| R02 | Explicit request rules authoritative | agent.py | Interpretations cannot change objective, dates, metric/event, budget or limit |
| R03 | Case/campaign/placement eligibility | evidence.py, optimizer.py | Wrong-case, peer funding, excluded scope mutations rejected |
| R04 | Historical evidence by as_of | evidence.py, metrics.py | Future publication/effective limit/report leakage tests |
| R05 | Correct qualifying definition and revisions | metrics.py | Exact event/stage, signed audit vs operational export, pending revision |
| R06 | Correct denominator and aggregation | metrics.py | Ratio-of-sums, count zero/null, pooled disjoint cohort fixtures |
| R07 | Secondary metric inclusive limit | metrics.py, optimizer.py | <= and >= before rounding; unknown not pass |
| R08 | Scope/ad/shared/capacity limits | optimizer.py | Scope sum, latest applicable limit, shared cap counted once |
| R09 | Objective and diminishing support | optimizer.py | Positive net/efficiency order, capped allocations, whole-block alternatives |
| R10 | Completed comparisons use both arms | metrics.py, agent.py | All deliveries, roster validity, no isolated causal claim when confounded |
| R11 | Future test cost/timing | agent.py, metrics.py | Both arms + setup, rollout remainder, delivery + reporting deadline |
| R12 | Creative grounding and language | creative.py, agent.py | Actual asset/hash/timestamp, copy/audience language, uninspected != observed |
| R13 | Segment windows use original video | creative.py | ms boundaries, start-playback denominator, engagement != outcome lift |
| R14 | New creative actionable brief | agent.py | Scene/copy/CTA linked to observations/results, explicit hypothesis |
| R15 | Undefined/pending/partial/projected explicit | contracts.py, metrics.py | null vs measured 0; final audit bounds not final measured rate |
| R16 | Evidence citations resolve | evidence.py, agent.py | Registry IDs and claim bindings visible by cutoff |
| R17 | Whole-trajectory evaluator | evaluation/main.py | Independent raw SQLite recomputation + trace provenance + REVIEW limits |
| R18 | One scored verdict and same-run usage | evaluation/, runtime.py | 500 IDs, model calls/tokens/cost denominator, no fabricated final report |
| R19 | Submission code reproducible | README.md, main.py | Clean-stage reproduction, no dataset/key/cache/dependencies in archive |
| R20 | Development and runtime traces distinct | log.txt, runtime.py | Append-only development entries; case-scoped agent traces in code ZIP |
| R21 | Finish/export coding sessions | planning/HANDOFF.md | Collect current session after closure, inspect redactions, no unrelated history |
| R22 | No expensive run or submission without approval | main.py, runtime.py | Explicit API cost/call limits; user confirmation before upload/final submit |

Open: live API entitlement/model list unverified because sandbox disables network; December-specific scoring weights/live slots unavailable. These do not block reversible local engineering.
