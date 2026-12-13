import json
from contextlib import closing
import os
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import (  # noqa: E402
    BudgetExceeded, HttpResponse, Prices, ProviderError, ResponseValidationError, ResponsesClient,
    RuntimeConfig, atomic_write_json, canonical_hash, load_checkpoint, save_checkpoint, write_usage_report,
)


SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}},
          "required": ["answer"], "additionalProperties": False}
TOOL = {"type": "function", "name": "read_brief", "strict": True, "parameters": SCHEMA}
MODEL = "gpt-6.2-sol"


def completed(text='{"answer":"ok"}', **overrides):
    body = {"status": "completed", "id": "resp_fixture", "model": MODEL,
            "usage": {"input_tokens": 1_000, "output_tokens": 200,
                      "input_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 300,
                                               "cache_write_tokens_details": {"ttl_30m_tokens": 200,
                                                                              "ttl_12h_tokens": 100}},
                      "output_tokens_details": {"reasoning_tokens": 50}},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
    body.update(overrides)
    return HttpResponse(200, {"X-Request-ID": "req_fixture"}, body)


class SequenceTransport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def __call__(self, method, url, headers, payload, timeout_seconds):
        self.calls.append((method, url, dict(headers), payload, timeout_seconds))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run_dir = self.root / "run"

    def ledger(self):
        with closing(sqlite3.connect(self.run_dir / "usage.sqlite")) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(
                "SELECT attempts.*, outcomes.* FROM attempts LEFT JOIN outcomes ON attempts.id=outcomes.attempt_id "
                "ORDER BY attempts.id")]

    def test_structured_response_usage_and_report(self):
        transport = SequenceTransport(completed())
        client = ResponsesClient(RuntimeConfig(), self.run_dir, transport)
        image = "data:image/png;base64,FIXTURE_PRIVATE_IMAGE_BYTES"
        result = client.respond(input=[{"role": "user", "content": [{"type": "input_image", "image_url": image}]}],
                                schema=SCHEMA, purpose="case_36/creative")
        self.assertEqual(result["parsed"], {"answer": "ok"})
        self.assertEqual(result["text"], '{"answer":"ok"}')
        self.assertEqual(result["tool_calls"], [])
        self.assertEqual(result["usage"]["total_tokens"], 1_200)
        method, url, headers, payload, timeout = transport.calls[0]
        self.assertEqual((method, url, timeout), ("POST", "https://api.openai.com/v1/responses", 60.0))
        self.assertNotIn("Authorization", headers)
        self.assertEqual(payload["model"], MODEL)
        self.assertEqual(payload["reasoning"], {"effort": "medium"})
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(payload["input"][0]["content"][0]["image_url"], image)
        rows = self.ledger()
        self.assertEqual(rows[0]["cost_nanos"], 4_210_000)
        self.assertEqual(rows[0]["response_id"], "resp_fixture")
        self.assertNotIn(b"FIXTURE_PRIVATE_IMAGE_BYTES", (self.run_dir / "usage.sqlite").read_bytes())
        report = self.root / "usage_report.md"
        write_usage_report(self.run_dir, report, 2)
        text = report.read_text()
        self.assertIn("1,200", text)
        self.assertIn("600.00", text)
        self.assertIn("$0.004210", text)
        self.assertIn("$0.002105", text)

    def test_tool_calls_and_stateless_continuation(self):
        call = {"type": "function_call", "name": "read_brief", "call_id": "call_fixture", "id": "fc_fixture",
                "arguments": '{"answer":"brief"}'}
        encrypted = {"type": "reasoning", "encrypted_content": "fixture_blob"}
        transport = SequenceTransport(completed(output=[encrypted, call]), completed())
        client = ResponsesClient(RuntimeConfig(), self.run_dir, transport)
        initial = [{"role": "user", "content": "check the brief"}]
        result = client.respond(initial, [TOOL], SCHEMA)
        self.assertEqual(result["output"], [encrypted, call])
        self.assertEqual(result["tool_calls"], [{"name": "read_brief", "call_id": "call_fixture",
                                                 "id": "fc_fixture", "arguments": {"answer": "brief"}}])
        self.assertIsNone(result["parsed"])
        tool_output = {"type": "function_call_output", "call_id": "call_fixture", "output": "fixture brief"}
        followup = client.respond(initial + result["output"] + [tool_output], [TOOL], SCHEMA)
        self.assertEqual(followup["parsed"], {"answer": "ok"})
        self.assertEqual(transport.calls[0][3]["include"], ["reasoning.encrypted_content"])
        self.assertNotIn(b"fixture_blob", (self.run_dir / "usage.sqlite").read_bytes())

    def test_failures_keep_billable_usage(self):
        incomplete = completed(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
        refusal = completed(output=[{"type": "message", "content": [{"type": "refusal", "refusal": "fixture"}]}])
        bad_schema = completed('{"answer":1}')
        malformed_usage = completed(usage={"input_tokens": 1, "output_tokens": 1, "input_tokens_details": "bad"})
        bad_tool = completed(output=[{"type": "function_call", "name": "read_brief", "call_id": "call_bad",
                                      "arguments": '{"answer":null}'}])
        transport = SequenceTransport(incomplete, refusal, bad_schema, malformed_usage, bad_tool)
        client = ResponsesClient(RuntimeConfig(), self.run_dir, transport)
        for message in ("output token limit", "refused", "structured response schema"):
            with self.assertRaisesRegex(ResponseValidationError, message):
                client.respond("query", schema=SCHEMA)
        self.assertIsNone(client.respond("query", schema=SCHEMA)["usage"])
        with self.assertRaisesRegex(ResponseValidationError, "invalid function arguments"):
            client.respond("query", tools=[TOOL], schema=SCHEMA)
        rows = self.ledger()
        self.assertEqual([row["status"] for row in rows], ["validation_error"] * 3 + ["completed", "validation_error"])
        self.assertEqual(rows[0]["cost_nanos"], 4_210_000)
        self.assertIsNone(rows[3]["cost_nanos"])

    @patch("runtime.time.sleep")
    @patch("runtime.random.uniform", return_value=0)
    def test_rate_limit_retry_after_and_uncertain_timeout(self, jitter, sleep):
        limited = HttpResponse(429, {"Retry-After": "2"}, {"error": {"code": "rate_limit_exceeded"}})
        transport = SequenceTransport(limited, TimeoutError("private fixture exception"), completed())
        client = ResponsesClient(RuntimeConfig(retries=2), self.run_dir, transport)
        client.respond("query", schema=SCHEMA)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 2])
        rows = self.ledger()
        self.assertEqual([row["status"] for row in rows], ["http_error", "transport_error", "completed"])
        self.assertEqual(rows[0]["cost_nanos"], 0)
        self.assertIsNone(rows[1]["cost_nanos"])
        self.assertNotIn(b"private fixture exception", (self.run_dir / "usage.sqlite").read_bytes())

    @patch("runtime.time.sleep")
    def test_permanent_errors_quota_and_excessive_delay_do_not_retry(self, sleep):
        quota = HttpResponse(429, {}, {"error": {"code": "insufficient_quota", "message": "secret body"}})
        auth = HttpResponse(401, {}, {"error": {"message": "secret body"}})
        deferred = HttpResponse(429, {"Retry-After": "120"}, {})
        transport = SequenceTransport(quota, auth, deferred)
        client = ResponsesClient(RuntimeConfig(), self.run_dir, transport)
        for message in ("quota or billing", "HTTP 401", "retry delay exceeds"):
            with self.assertRaisesRegex(ProviderError, message):
                client.respond("query")
        sleep.assert_not_called()
        self.assertNotIn(b"secret body", (self.run_dir / "usage.sqlite").read_bytes())

    def test_models_smoke_does_not_consume_generation_call_allowance(self):
        transport = SequenceTransport(HttpResponse(200, {}, {"data": [{"id": MODEL}, {"id": MODEL}]}), completed())
        client = ResponsesClient(RuntimeConfig(max_calls=1), self.run_dir, transport)
        self.assertEqual(client.list_models(), [MODEL])
        self.assertEqual(transport.calls[0][0:2], ("GET", "https://api.openai.com/v1/models"))
        client.respond("query")
        resumed = ResponsesClient(RuntimeConfig(max_calls=1), self.run_dir, SequenceTransport())
        with self.assertRaisesRegex(BudgetExceeded, "maximum number"):
            resumed.respond("query")
        self.assertEqual([row["endpoint"] for row in self.ledger()], ["models", "responses"])

    def test_concurrent_clients_share_spend_reservation(self):
        started, release = Event(), Event()
        config = RuntimeConfig(max_output_tokens=16, max_cost_usd=3, prices=Prices(1_000, 0))

        def transport(*unused):
            started.set()
            if not release.wait(5):
                raise AssertionError("Test timed out waiting for reservation check")
            return completed(usage={"input_tokens": 10, "output_tokens": 10})

        one = ResponsesClient(config, self.run_dir, transport)
        two = ResponsesClient(config, self.run_dir, SequenceTransport(completed(usage={"input_tokens": 10,
                                                                                   "output_tokens": 10})))
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(one.respond, "query")
            try:
                self.assertTrue(started.wait(5))
                with self.assertRaisesRegex(BudgetExceeded, "spend ceiling"):
                    two.respond("query")
            finally:
                release.set()
            future.result(timeout=5)
        two.respond("query")
        self.assertEqual(len(self.ledger()), 2)

    def test_crash_reservation_survives_resume(self):
        transport = SequenceTransport(RuntimeError("fixture simulates crash"))
        config = RuntimeConfig(max_output_tokens=16, max_cost_usd=3, prices=Prices(1_000, 0))
        client = ResponsesClient(config, self.run_dir, transport)
        with self.assertRaisesRegex(RuntimeError, "simulates crash"):
            client.respond("query")
        report = self.root / "usage_report.md"
        write_usage_report(self.run_dir, report, 500)
        self.assertIn("uncertain or unpriced billing totaled 1", report.read_text())
        resumed = ResponsesClient(config, self.run_dir, SequenceTransport())
        with self.assertRaisesRegex(BudgetExceeded, "spend ceiling"):
            resumed.respond("query")

    @patch("runtime._http_transport")
    def test_dotenv_is_read_only_and_environment_takes_precedence(self, transport):
        fixture_env = self.root / ".env"
        fixture_env.write_text("IGNORED=$(never-execute)\nexport OPENAI_API_KEY='fixture-dotenv' # inline comment\n")
        original = fixture_env.read_bytes()
        transport.side_effect = [completed(), completed()]
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fixture-environment"}):
            ResponsesClient(RuntimeConfig(env_path=fixture_env), self.run_dir).respond("query")
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            ResponsesClient(RuntimeConfig(env_path=fixture_env), self.run_dir).respond("query")
        self.assertEqual(transport.call_args_list[0].args[2]["Authorization"], "Bearer fixture-environment")
        self.assertEqual(transport.call_args_list[1].args[2]["Authorization"], "Bearer fixture-dotenv")
        self.assertEqual(fixture_env.read_bytes(), original)
        self.assertNotIn(b"fixture-dotenv", (self.run_dir / "usage.sqlite").read_bytes())

    def test_checkpoint_integrity_and_privacy(self):
        path = self.root / "checkpoint.json"
        self.assertEqual(canonical_hash({"c": 3, "b": 2}), canonical_hash({"b": 2, "c": 3}))
        self.assertIsNone(load_checkpoint(path, "fingerprint"))
        save_checkpoint(path, "fingerprint", {"case_id": "sample"})
        self.assertEqual(load_checkpoint(path, "fingerprint"), {"case_id": "sample"})
        self.assertIsNone(load_checkpoint(path, "other"))
        stored = json.loads(path.read_text())
        stored["value"]["case_id"] = "tampered"
        atomic_write_json(path, stored)
        self.assertIsNone(load_checkpoint(path, "fingerprint"))
        with self.assertRaisesRegex(ValueError, "embedded credentials or media"):
            save_checkpoint(path, "fingerprint", {"base64": "data:image/jpeg;base64,FIXTURE"})


if __name__ == "__main__":
    unittest.main()
