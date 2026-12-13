# Responses runtime

The hybrid run selects `gpt-6.2-sol` with medium reasoning effort. The client uses Python 3.11+ standard-library HTTPS and SQLite. `OPENAI_API_KEY` comes from the environment or the ignored `.env` beside the repository's `AGENTS.md`. The `.env` reader accepts a plain or quoted literal assignment and never evaluates shell expressions. Set `RuntimeConfig.env_path` when running from an extracted solution with a different credential-file location.

## Interfaces

- `ResponsesClient(config, run_dir, transport=None).list_models()` lists accessible model IDs. This check requires API access and does not perform generation.
- `respond(input, tools=None, schema=None, purpose="decision")` returns Responses output plus `text`, `parsed`, `tool_calls`, and normalized `usage`. A function call has `name`, `arguments` as a dictionary, `call_id`, and `id`. The agent owns function execution. Append the returned `output` followed by the matching `function_call_output` items to the next request for stateless continuation. Keep raw `output` in memory because it can contain encrypted reasoning items.
- A fixture transport takes `(method, url, headers, payload, timeout_seconds)` and returns `HttpResponse(status, headers, body)`. Injected transports skip loading credentials. Fixture responses should follow the raw Responses shape even though they never leave the process.
- `canonical_hash`, `file_sha256`, `save_checkpoint(path, fingerprint, value)`, and `load_checkpoint(path, fingerprint)` support resumable plans. A checkpoint is written atomically and reused only if both its fingerprint and its value digest match. Compute the fingerprint from the applicable input files, case request, model and reasoning settings, prompts, tool schemas, and implementation version. Validate the plan and its case ID again before accepting it for CSV generation.
- `write_usage_report(run_dir, output_path, request_count)` summarizes the run ledger. Pass the number of cases in the run, including cases that used an existing matching checkpoint or needed no model call.

## Call accounting

`usage.sqlite` in the run directory records model attempts and outcomes as append-only tables. A SQLite transaction reserves one attempt and its estimated maximum cost before sending it. Workers sharing that run directory share the ceilings. A returned response settles its reservation against observed token counts. A timeout, relevant server failure, undocumented price, missing usage, or interrupted process can leave an uncertain charge. Its reservation stays in the guard and the report shows that amount separately from the observed estimate. Failed schema validation and refusals retain any usage the provider returned.

The spend ceiling uses conservative estimates for input text, images, and provider overhead plus the supported model's output limit and Standard prices. An estimate based on returned usage can still differ from provider billing. `max_calls` counts generation attempts, including retries. `Retry-After` is honored within the configured delay limit for transient errors. Quota, credentials, request format errors, refusals, and incomplete output are surfaced as failures. HTTP socket timeouts apply per attempt. OpenAI defines the response schema, tool-call continuation, pricing, and rate-limit guidance. [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create) · [Function calling](https://developers.openai.com/api/docs/guides/function-calling) · [Model pricing](https://developers.openai.com/api/docs/models/gpt-6.2-sol) · [Rate limits](https://developers.openai.com/api/docs/guides/rate-limits)

The ledger stores IDs, purpose labels, attempt outcomes, token counts, and cost estimates. Request headers, raw model messages, and inline images belong only in memory. Publish the trace fields required by the evaluator. Reuse a scored run's checkpoints or trace plans for exact replay. A fresh generation can vary even with the same settings.

## Smoke and fixture checks

From the checkout root in a network-enabled terminal, run the following model-list smoke test. It prints only whether the configured model appeared in the returned list. Appearance confirms visibility, while a successful generation confirms that the selected model and endpoint work for this project.

```bash
PYTHONPATH=code python3 - <<'PY'
from tempfile import TemporaryDirectory
from runtime import ResponsesClient, RuntimeConfig

with TemporaryDirectory() as run_dir:
    config = RuntimeConfig(max_calls=1, max_cost_usd=0.25, retries=0)
    client = ResponsesClient(config, run_dir)
    print(f"{config.model} listed: {config.model in client.list_models()}")
PY
```

To verify a paid structured response within the same configured limits, add this after the `print` inside the temporary directory block.

```python
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    result = client.respond("Set ok to true.", schema=schema, purpose="smoke")
    assert result["parsed"] == {"ok": True}
    print(f"Structured response completed with {result['model']}")
```

The fixture checks require no API credentials or network.

```bash
python3 -m unittest discover -s code/tests -p test_runtime.py -v
```
