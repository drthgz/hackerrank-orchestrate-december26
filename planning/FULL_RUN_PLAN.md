# Approved cumulative run plan — $40 total

Updated 2026-12-13 07:42 UTC. The stopped v6 run has a conservative debit of $4.524416705: $4.440926205 recorded usage and $0.083490500 held for three interrupted requests. Those reservations are not released without evidence. At most $35.47 remains before targeted validation.

The user launched:

```bash
python3 -B planning/run_final.py
```

It validates scored cases 47,50,52,55,70,77 under a maximum $0.75 ceiling, audits them independently, then subtracts their actual charges and held reservations. Only a complete validation with zero hard failures starts all 500 through v7. The full run uses four workers, Luna medium, Sol critique and at most one Sol repair, 8,192 output tokens, 16 rounds and 12,000 generation attempts. Its exact remaining ceiling and argv are saved in `code/runs/final-approved40-v7/state.json`; all roles share that ledger and cap.

Resume a stopped validation or full run with:

```bash
python3 -B planning/run_final.py --resume
```

Source, dataset and saved settings must match. Resume preserves both the validation and replacement caps. No stage can receive a fresh $40 ledger. The old v6 artifacts remain immutable, and a fresh replacement reprocesses all 500 using corrected code. This workflow performs no upload.

Old deliberately difficult pilot scaling suggested roughly $37 and 2.5–3 hours for 500 cases. The first stopped 106-case batch was cheaper per attempted case, but neither is an unbiased guarantee. Current progress, cost and quality must come from actual v7 artifacts.

After completion: independently audit all 500, resolve hard failures, verify CSV coverage and constraints, render the final run's usage, stage the verified source and exact reproduction command, check ZIP contents and clean extraction, inspect for credentials, finalize development traces after sessions close, and request confirmation before upload or final submission.
