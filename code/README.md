# Campaign allocation agent

The runner uses Python 3.11+ and the released `dataset/` directory. Core retrieval, planning, API transport, and evaluation use the Python standard library. Add `ffmpeg` and `ffprobe` to `PATH` to inspect video frames in hybrid mode. `requirements.txt` lists an optional image-review dependency.

## Reproduce a run

From the repository root, generate a complete deterministic baseline and publish `output.csv`.

```bash
python3 code/main.py --run-dir code/runs/scored-baseline
```

The baseline makes zero provider calls. It applies the numerical allocation and evidence rules. Requests that depend on reading ad content, interpreting audit prose, or designing a follow-up can still require hybrid planning or review. The evaluation report identifies the obligations it could verify.

For the worked requests, use their separate request file. Sample and subset runs default to a CSV inside their run directory.

```bash
python3 code/main.py --requests dataset/sample_marketing_requests.csv --run-dir code/runs/worked
```

Run the sample comparison or evaluate a complete scored run with the independent evaluator.

```bash
python3 code/evaluation/main.py --compare-samples --run-dir code/runs/worked --output code/runs/worked/output.csv --evaluation-dir code/runs/worked/evaluation
python3 code/evaluation/main.py --run-dir code/runs/scored-baseline --output output.csv --evaluation-dir code/runs/scored-baseline/evaluation
```

For an extracted solution archive, run `python3 main.py --dataset-dir /path/to/dataset --run-dir /path/to/fresh-run --output /path/to/output.csv` from the archive root. Use `evaluation/main.py` from the same directory and pass the same dataset and output paths.

## Hybrid planning

Hybrid mode uses the OpenAI Responses API. Set `OPENAI_API_KEY` in your process environment or in the checkout's root `.env`. The default model candidate is `gpt-6-luna`. Verify that the account lists it and can produce a structured response before starting a campaign run.

```bash
python3 code/main.py --smoke --model gpt-6-luna --max-cost-usd 0.05 --run-dir code/runs/api-smoke
```

The smoke check lists model entitlements and requests one small structured response. It runs zero campaigns. The project has exercised this command with a local transport fixture. Real endpoint access and model entitlement depend on the run environment.

Run a small pilot after the smoke check succeeds.

```bash
python3 code/main.py --mode hybrid --limit 2 --max-cost-usd 0.50 --run-dir code/runs/paid-pilot
```

### Representative pilot

Run the 14-case suite from a terminal with API access and a configured key. Use a fresh directory for each attempt.

```bash
python3 code/experiments.py --suite representative --validated --run-dir code/runs/representative-v5 --max-cost-usd 2.00
```

In validated mode, Luna plans and Sol reviews each completed plan. A semantic `FAIL` or a flagged creative hold triggers one Sol planning pass and another review. Persistent `FAIL` and judge errors block CSV publication. A final `REVIEW` preserves the remaining limitations in the trace. The three client roles share one $2 ceiling and one 250-call allowance. The registry reads reviews and prior attempts from `luna/traces/`. Provider attempts for each role are recorded under `luna/usage.sqlite`, with aggregate figures in `usage_report.md`.

Omit `--validated` to run the separate planner and critique stages.

```bash
python3 code/experiments.py --suite representative --run-dir code/runs/representative-v4 --max-cost-usd 2.00
```

The suite gives Luna a $0.50 planning ceiling and Sol a $1.50 semantic review ceiling. It selects four sample regressions and ten scored requests, preserving the original request values and recording the hashes of both kickoff CSVs. The independent audit runs before Sol critiques completed Luna traces. The registry reports results for the sample and scored groups separately, including semantic verdicts, judge errors, and requests with failed or missing plans. A semantic `FAIL` is a completed critique. A provider or validation error leaves that critique unavailable.

Start with `registry.json` for completion and artifact paths, `luna/evaluation.md` for the independent audit, and `semantic_judge/cases/` for per-case critiques. Each stage captures its own source snapshot and provider ledger. The suite-level `usage_report.md` combines provider attempts and reports token and cost averages over the 14 selected requests. Luna writes its local `output.csv` only when all 14 plans pass runner validation. The repository's scored `output.csv` requires a separate full run.

### Full scored run

For an approved full run, set `ORCHESTRATE_APPROVED_USD` to the authorized spend ceiling, then run the following command. The CLI requires `--approved-full-run` for more than 20 hybrid requests.

```bash
python3 code/main.py --mode hybrid --max-cost-usd "$ORCHESTRATE_APPROVED_USD" --approved-full-run --run-dir code/runs/scored-hybrid
```

Use `--model`, `--reasoning-effort`, `--max-calls`, `--max-output-tokens`, and `--max-rounds` to tune a pilot. The defaults use one worker and up to 12 strategy rounds per case. `--workers` accepts one to six and keeps all requests under the same call and cost ledger. Actual model output and cost can vary. The usage report records observed counts, estimated charges, and reservations held for uncertain attempts.

For integrated review with `main.py`, specify `--judge-model gpt-6.2-sol` in hybrid mode. `--repair-model` defaults to `gpt-6.2-sol`. Set `--max-review-repairs 0` for review without repair. The approval requirement for runs above 20 hybrid requests applies with semantic review enabled.

## Evidence and publication

- **Retrieval** reads case scopes, briefs, delivery facts, and linked reports. It filters publication and effective dates against `as_of` and retains the visible revision history. Explicit peer retrieval stays within the case's campaign.
- **Planning** computes qualifying outcomes, the secondary constraint, and eligible rollout amounts. It evaluates each recorded comparison arm from assigned deliveries and uses the assignment and metric definitions to judge whether results can be pooled. Hybrid reasoning can use the linked copy and images or frames, then propose controlled follow-up tests. Test feasibility uses the balance after rollout.
- **Evaluation** independently re-reads the source data, matches CSV and trace plans, checks calculations and caps, and records one verdict per case. The worked-plan comparison is a development check against the published examples.

Each run writes `manifest.json`, per-case files under `traces/` and `checkpoints/`, and `usage_report.md` on completion. Hybrid attempts are recorded in `usage.sqlite`. The manifest gives ordered case coverage, status, input and source fingerprints, final CSV digest, and elapsed time. A failed plan blocks CSV publication and preserves completed checkpoints and the failed case trace. Hybrid runs stop dispatching new cases after a case error by default. The representative pilot uses `--continue-on-case-error` to attempt later independent cases within the same budget and call limits.

Resume with the original command and `--resume`. The run must have the same selected requests, data, code, prompt, schema, and settings. Checkpoint reuse also verifies the saved trace and plan digests. Retried cases retain readable failed attempts with matching fingerprints in `prior_attempts`. A changed fingerprint requires a fresh run directory. The full scored run defaults to the checkout root `output.csv`. Sample and subset runs cannot overwrite that file.

For submission, take the traces, evaluator verdicts, and usage report from the same completed scored run that produced the submitted CSV. Put the reports under `evaluation/` in the solution ZIP. The root `SUBMISSION.md` gives the archive layout.

## Local checks

```bash
python3 -B -m unittest discover -s code/tests -v
```
