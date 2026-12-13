# Project status

Updated **2026-12-13 07:42 UTC**. Submission deadline: December 13 at 12:30 UTC / 6:30 AM Central. Keep 10:30–12:30 UTC / 4:30–6:30 AM Central for final validation where possible.

**Current milestone:** v7 corrections are applied. All 149 core tests and five cumulative-budget launcher tests pass. The six affected cases completed with no hard failures and six REVIEWs. The wrapper automatically started the replacement 500-case run. Its ceiling is $35.26. Runtime and launcher source are frozen.

**Budget:** the user approved $40 total for full-run work. The stopped v6 run recorded $4.440926205 and retains $0.083490500 for three unknown provider outcomes. Its conservative debit is $4.524416705. New validation cost $0.214519570. The replacement ceiling is $35.26, so maximum conservative total is $39.998936275. The launcher deducts actual validation cost and reservations before setting the replacement ceiling. There is no fresh $40 allowance. Earlier pilots preceded this approval and are reported separately. The user intends to add $30 API credit; the screenshot showed $9.23 remaining credit before that action. Credit purchases do not raise the usage authorization.

| Check | Measured result | Limitation |
| --- | --- | --- |
| Dataset integrity | All 131 files match original hashes | Repeat before packaging |
| Numeric regression | 37/37 sample allocation maps and balances; 270/270 metric pairs | Development evidence, not official accuracy |
| Core tests | 149 passed | Includes 22 agent and 20 metric tests |
| Budget launcher | 5 tests passed | Covers reserved charges, failed validation resume and immutable ceilings |
| Paired v3 | Both models completed 4/4; no hard failures | Four exposed examples |
| Representative v5 | 13/14 complete; $1.022784; 223 generations | A quote-slot composition failure blocked CSV |
| Focused v6 | 4/4 complete; $0.292791; 71 generations | Four REVIEWs, no hard failures; targeted regression |
| Stopped scored v6 | 106 cases had provider attempts; 103 saved traces, 92 complete / 11 failed | Manifest lagged at 91 complete during interruption; no CSV published |

All 11 stopped-run failures were triaged. Six came from generated copy attribution across cited ads, one from a bare-market scope summary, two from labels on unique quotes, and two from mixed copy/image references failing the local literal-text format check. V7 fixes these generic issues without changing allocation arithmetic or weakening the independent audit. Sources, traces and charges from the stopped run remain intact.

Current workflow paths:

- Budget state: `code/runs/final-approved40-v7/state.json`.
- Six-case validation: `code/runs/final-approved40-v7/validation/` (47,50,52,55,70,77).
- Replacement scored run: `code/runs/scored-reviewed-v7/`.
- Resume command, only after the workflow stops: `python3 -B planning/run_final.py --resume`.

The candidate uses Luna medium planning and real vision, Python metrics/constraints, separate raw-source Sol critique and at most one Sol re-investigation. Every final hard audit or semantic FAIL blocks publication. REVIEW leaves visual and attribution uncertainty explicit; it is not an accuracy score. Post-repair Sol review is not independent model confirmation.

Next: inspect six-case results and early scored traces without changing source. If the replacement completes, audit all 500 and render same-run usage, validate CSV, stage and extract a clean ZIP, inspect credentials and complete interview preparation. Submission upload and final confirmation remain unauthorized. The active development session has no available complete native trace export; finish collection after sessions close and document limitations honestly.

Latest actual v7 validation: six cases complete, 64 generations, 359,951 tokens, $0.214519570, 158.01 seconds with two workers. First full v7 batch: 10/500 complete, zero failures observed, about $0.383484 recorded usage at that snapshot. Partial counts/costs are not final results. All six earlier failure patterns were exercised; case70 also required a real headroom-narrative correction. Source remains frozen.
