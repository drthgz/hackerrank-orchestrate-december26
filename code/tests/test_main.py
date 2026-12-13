"""Campaign runner integration with released data and a local transport fixture."""

import csv
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


CODE_DIR = Path(__file__).resolve().parents[1]
ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

import main as runner
from contracts import OUTPUT_HEADER, digest
from runtime import BudgetExceeded, HttpResponse, ProviderError, file_sha256


class RunnerTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.run_dir = self.scratch / "run"
        self.sample_args = [
            "--requests", str(ROOT / "dataset" / "sample_marketing_requests.csv"),
            "--run-dir", str(self.run_dir), "--limit", "3", "--workers", "3",
        ]

    def invoke(self, args, **kwargs):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            exit_code = runner.main(args, **kwargs)
        return exit_code, out.getvalue(), err.getvalue()

    def manifest(self):
        return json.loads((self.run_dir / "manifest.json").read_text(encoding="utf-8"))

    def test_baseline_plans_released_sample_through_cli(self):
        status, stdout, stderr = self.invoke(self.sample_args)
        self.assertEqual((status, stderr), (0, ""))
        self.assertIn("Published 3 baseline plans", stdout)
        output = self.run_dir / "output.csv"
        with output.open(encoding="utf-8", newline="") as stream:
            rows = csv.DictReader(stream)
            self.assertEqual(rows.fieldnames, OUTPUT_HEADER)
            self.assertEqual([row["case_id"] for row in rows], ["case_01", "case_02", "case_03"])
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["completed_count"], 3)
        self.assertFalse(manifest["full_scored"])
        self.assertEqual(manifest["output_sha256"], file_sha256(output))
        self.assertEqual(manifest["source_snapshot"], "source_snapshot")
        snapshot = self.run_dir / "source_snapshot"
        self.assertIn("evaluation/main.py", manifest["sources"])
        self.assertIn("CONTRACTS.md", manifest["sources"])
        self.assertEqual({path.relative_to(snapshot).as_posix() for path in snapshot.rglob("*") if path.is_file()},
                         set(manifest["sources"]))
        for name, expected_digest in manifest["sources"].items():
            self.assertEqual(file_sha256(snapshot / name), expected_digest)
        self.assertEqual(len(list((self.run_dir / "traces").glob("*.json"))), 3)
        self.assertEqual(len(list((self.run_dir / "checkpoints").glob("*.json"))), 3)
        self.assertRegex((self.run_dir / "usage_report.md").read_text(), r"\b3 requests\b")

    def test_resume_reuses_exact_plan_and_replays_changed_trace(self):
        self.assertEqual(self.invoke(self.sample_args)[0], 0)
        output = self.run_dir / "output.csv"
        original_hash = file_sha256(output)
        with patch.object(runner.CampaignAgent, "plan", side_effect=AssertionError("unexpected replay")) as plan:
            self.assertEqual(self.invoke(self.sample_args + ["--resume"])[0], 0)
            plan.assert_not_called()
        self.assertEqual(self.manifest()["resumed_count"], 3)

        trace = self.run_dir / "traces" / "case_02.json"
        trace.write_bytes(trace.read_bytes() + b"\n")
        original_plan = runner.CampaignAgent.plan
        replayed = []

        def count_plan(agent, request, actual_trace):
            replayed.append(request["case_id"])
            return original_plan(agent, request, actual_trace)

        with patch.object(runner.CampaignAgent, "plan", count_plan):
            self.assertEqual(self.invoke(self.sample_args + ["--resume"])[0], 0)
        self.assertEqual(replayed, ["case_02"])
        self.assertEqual(self.manifest()["resumed_count"], 2)
        self.assertEqual(file_sha256(output), original_hash)

    def test_changed_settings_cannot_resume_previous_ledger(self):
        self.assertEqual(self.invoke(self.sample_args)[0], 0)
        previous = self.manifest()
        with patch.object(runner.CampaignAgent, "plan") as plan:
            status, _, error = self.invoke(self.sample_args + ["--resume", "--workers", "1"])
        self.assertEqual(status, 1)
        self.assertIn("Run inputs or settings changed", error)
        self.assertEqual(self.manifest(), previous)
        plan.assert_not_called()

    def test_snapshot_rejects_changes_and_leaves_completed_run_intact(self):
        self.assertEqual(self.invoke(self.sample_args)[0], 0)
        original = self.manifest()
        output = self.run_dir / "output.csv"
        source = self.run_dir / "source_snapshot" / "main.py"
        source.write_bytes(source.read_bytes() + b"\n")
        status, _, stderr = self.invoke(self.sample_args + ["--resume"])
        self.assertEqual(status, 1)
        self.assertIn("source snapshot changed", stderr)
        self.assertEqual(self.manifest(), original)
        self.assertEqual(file_sha256(output), original["output_sha256"])

    def test_snapshot_allowlist_excludes_environment_nested_cache_and_symlinks(self):
        root = self.scratch / "fixture-code"
        for name in ("main.py", "README.md", "evaluation/main.py", ".env", ".hidden.py", "cache/copy.py",
                     "runs/old/main.py", "evaluation/evaluation.md", "dataset/private.py"):
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("fixture\n", encoding="utf-8")
        (root / "linked.py").symlink_to(root / ".env")
        with patch.object(runner, "CODE_DIR", root):
            sources = runner._sources()
            runner._prepare_snapshot(self.run_dir, sources)
        self.assertEqual(set(sources), {"main.py", "README.md", "evaluation/main.py"})

    def test_mutating_source_blocks_publication(self):
        sources = runner._sources()
        with patch.object(runner, "_sources", side_effect=[sources, sources, {**sources, "main.py": "changed"}]):
            status, _, stderr = self.invoke(self.sample_args)
        self.assertEqual(status, 1)
        self.assertIn("Inputs or code changed during the run", stderr)
        self.assertEqual(self.manifest()["status"], "failed")
        self.assertFalse((self.run_dir / "output.csv").exists())

    def test_failed_case_preserves_trace_and_blocks_replacement_csv(self):
        output = self.scratch / "prior-output.csv"
        output.write_text("existing output\n", encoding="utf-8")
        original_plan = runner.CampaignAgent.plan
        sensitive = "fixture provider error body with sk-abc123456789@example.invalid"

        def fail_case(agent, request, trace):
            if request["case_id"] == "case_02":
                trace["observed_step"] = "fixture-retrieval"
                raise ProviderError(sensitive)
            return original_plan(agent, request, trace)

        args = self.sample_args + ["--output", str(output)]
        with patch.object(runner.CampaignAgent, "plan", fail_case):
            status, _, stderr = self.invoke(args)
        self.assertEqual(status, 1)
        self.assertIn("CSV publication was blocked", stderr)
        self.assertNotIn(sensitive, stderr)
        self.assertEqual(output.read_text(encoding="utf-8"), "existing output\n")
        state = self.manifest()
        self.assertEqual(state["completed_count"], 2)
        self.assertEqual(state["status"], "failed")
        self.assertIsNone(state["output_sha256"])
        failed_trace = (self.run_dir / "traces" / "case_02.json").read_text(encoding="utf-8")
        self.assertIn("fixture-retrieval", failed_trace)
        self.assertNotIn(sensitive, failed_trace)
        self.assertEqual(json.loads(failed_trace)["run_status"], "failed")
        self.assertEqual(self.invoke(args + ["--resume"])[0], 0)
        self.assertEqual(self.manifest()["resumed_count"], 2)

    def test_spend_approval_and_root_output_guards(self):
        with patch.object(runner, "ResponsesClient") as client:
            status, _, error = self.invoke(["--mode", "hybrid", "--limit", "1"])
            self.assertEqual(status, 1)
            self.assertIn("explicit positive --max-cost-usd", error)
            status, _, error = self.invoke(["--mode", "hybrid", "--limit", "21", "--max-cost-usd", "1"])
            self.assertEqual(status, 1)
            self.assertIn("--approved-full-run", error)
            client.assert_not_called()
        status, _, error = self.invoke(self.sample_args + ["--output", str(ROOT / "output.csv")])
        self.assertEqual(status, 1)
        self.assertIn("Only a complete scored run", error)

    def test_hybrid_continuation_still_stops_dispatch_at_budget_limit(self):
        dispatched = []

        def fail_case(agent, request, trace):
            case_id = request["case_id"]
            dispatched.append(case_id)
            if case_id == "case_02":
                raise BudgetExceeded("Fixture ceiling reached")
            raise ProviderError("Fixture planning request failed")

        args = self.sample_args + ["--mode", "hybrid", "--workers", "1", "--max-cost-usd", "0.50",
                                   "--continue-on-case-error"]
        with patch.object(runner.CampaignAgent, "plan", fail_case):
            status, _, stderr = self.invoke(args, transport=lambda *args: self.fail("Unexpected provider call"))
        self.assertEqual(status, 1)
        self.assertEqual(dispatched, ["case_01", "case_02"])
        self.assertFalse((self.run_dir / "output.csv").exists())
        self.assertIn("Provider call or spend allowance reached", stderr)

    def reviewed_fixture(self, verdicts, *, strong=False, extra_args=()):
        feedbacks = []
        responses = iter(verdicts)
        actual_plan = runner.CampaignAgent.plan
        schema = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["PASS", "REVIEW", "FAIL"]}},
                  "required": ["verdict"], "additionalProperties": False}

        def transport(method, url, headers, payload, timeout):
            self.assertNotIn("Authorization", headers)
            self.assertEqual(method, "POST")
            if payload["input"] == "semantic review":
                result = {"verdict": next(responses)}
            else:
                result = {"ok": True}
            return HttpResponse(200, {}, {
                "id": "resp_review_fixture", "status": "completed", "model": payload["model"],
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(result)}]}],
                "usage": {"input_tokens": 100, "output_tokens": 10},
            })

        def plan(agent, request, trace, feedback=None):
            if feedback is not None:
                feedbacks.append(feedback)
            phase = "repair" if feedback is not None else "planning"
            agent.client.respond(input=phase, schema=runner.SMOKE_SCHEMA, purpose=phase)
            baseline = runner.CampaignAgent(agent.store, agent.run_dir)
            result = actual_plan(baseline, request, trace)
            result["rationale"] = f"Controlled fixture {phase}."
            trace["needs_strong_review"] = strong and feedback is None
            return result

        def build_judge(dataset, client):
            def judge(request, trace):
                self.assertEqual(trace["request"], request)
                self.assertEqual(trace["case_id"], request["case_id"])
                self.assertEqual(trace["run_status"], "complete")
                self.assertEqual(trace["plan_digest"], digest(trace["plan"]))
                self.assertNotIn("prior_attempts", trace)
                response = client.respond(input="semantic review", schema=schema, purpose="semantic_judge")
                verdict = response["parsed"]["verdict"]
                return {"case_id": request["case_id"], "verdict": verdict, "model": client.config.model,
                        "findings": [{"reason": "Fixture reason"}] if verdict == "FAIL" else [],
                        "unchecked": ["Fixture limitation"] if verdict == "REVIEW" else []}

            return SimpleNamespace(judge=judge)

        args = self.sample_args + ["--mode", "hybrid", "--case-id", "case_01", "--workers", "1",
                                   "--max-cost-usd", "0.50", "--max-output-tokens", "64",
                                   "--judge-model", "gpt-6.2-sol", *extra_args]
        with (
            patch.object(runner.CampaignAgent, "plan", plan),
            patch.object(runner, "SemanticJudge", side_effect=build_judge) as judge,
        ):
            status, _, stderr = self.invoke(args, transport=transport)
        judge.assert_called_once()
        trace = json.loads((self.run_dir / "traces" / "case_01.json").read_text(encoding="utf-8"))
        with closing(sqlite3.connect(self.run_dir / "usage.sqlite")) as ledger:
            attempts = ledger.execute("SELECT model, purpose FROM attempts ORDER BY id").fetchall()
        return status, stderr, trace, attempts, feedbacks, args

    def test_semantic_pass_can_publish_and_fingerprints_review_settings(self):
        status, stderr, trace, attempts, feedback, args = self.reviewed_fixture(["PASS"])
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(trace["semantic_review"]["verdict"], "PASS")
        self.assertNotIn("prior_attempts", trace)
        self.assertEqual(feedback, [])
        self.assertEqual(attempts, [("gpt-6-luna", "planning"), ("gpt-6.2-sol", "semantic_judge")])
        settings = self.manifest()["settings"]
        self.assertEqual((settings["judge_model"], settings["repair_model"], settings["max_review_repairs"]),
                         ("gpt-6.2-sol", "gpt-6.2-sol", 1))
        with patch.object(runner, "ResponsesClient", side_effect=AssertionError("Resume attempted provider access")):
            self.assertEqual(self.invoke(args + ["--resume"])[0], 0)
            status, _, stderr = self.invoke(args + ["--resume", "--max-review-repairs", "0"])
        self.assertEqual(status, 1)
        self.assertIn("Run inputs or settings changed", stderr)

    def test_semantic_failure_repairs_using_shared_ledger_and_preserves_prior_trace(self):
        status, stderr, trace, attempts, feedback, _ = self.reviewed_fixture(["FAIL", "REVIEW"])
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(trace["semantic_review"]["verdict"], "REVIEW")
        self.assertEqual(trace["semantic_review"]["unchecked"], ["Fixture limitation"])
        self.assertEqual(trace["plan"]["rationale"], "Controlled fixture repair.")
        [prior] = trace["prior_attempts"]
        self.assertEqual(prior["plan"]["rationale"], "Controlled fixture planning.")
        self.assertNotIn("prior_attempts", prior)
        self.assertEqual(feedback, [{**prior["semantic_review"], "repair_reasons": ["semantic_fail"]}])
        self.assertEqual(attempts, [("gpt-6-luna", "planning"), ("gpt-6.2-sol", "semantic_judge"),
                                    ("gpt-6.2-sol", "repair"), ("gpt-6.2-sol", "semantic_judge")])
        report = (self.run_dir / "usage_report.md").read_text(encoding="utf-8")
        self.assertIn("440 tokens in total", report)
        self.assertIn("$0.000915 in total", report)

    def test_strong_review_flag_triggers_recheck_without_semantic_failure(self):
        status, stderr, trace, attempts, feedback, _ = self.reviewed_fixture(["REVIEW", "PASS"], strong=True)
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(trace["semantic_review"]["verdict"], "PASS")
        self.assertEqual(feedback[0]["repair_reasons"], ["creative_exclusions_need_strong_review"])
        self.assertEqual(len(attempts), 4)

    def test_persistent_semantic_failure_blocks_publication_and_retains_both_critiques(self):
        status, stderr, trace, attempts, _, _ = self.reviewed_fixture(["FAIL", "FAIL"])
        self.assertEqual(status, 1)
        self.assertIn("Final plan failed semantic review", stderr)
        self.assertFalse((self.run_dir / "output.csv").exists())
        self.assertEqual(trace["run_status"], "failed")
        self.assertEqual(trace["semantic_review"]["verdict"], "FAIL")
        self.assertEqual(trace["prior_attempts"][0]["semantic_review"]["verdict"], "FAIL")
        self.assertEqual(len(attempts), 4)

    def test_resume_replans_failed_case_and_preserves_paid_attempt_history(self):
        status, _, failed_trace, original_attempts, _, _ = self.reviewed_fixture(["FAIL", "FAIL"])
        self.assertEqual(status, 1)
        status, stderr, resumed, attempts, feedback, _ = self.reviewed_fixture(["PASS"], extra_args=("--resume",))
        self.assertEqual((status, stderr), (0, ""))
        previous_final = {key: value for key, value in failed_trace.items() if key != "prior_attempts"}
        self.assertEqual(resumed["prior_attempts"], [*failed_trace["prior_attempts"], previous_final])
        self.assertEqual(resumed["semantic_review"]["verdict"], "PASS")
        self.assertEqual(resumed["planning_attempt"], 1)
        self.assertEqual(feedback, [])
        self.assertEqual(self.manifest()["resumed_count"], 0)
        self.assertEqual(attempts, [*original_attempts, ("gpt-6-luna", "planning"), ("gpt-6.2-sol", "semantic_judge")])

    def test_review_uses_shared_spend_ceiling(self):
        status, stderr, trace, attempts, _, _ = self.reviewed_fixture([], extra_args=("--max-cost-usd", "0.003"))
        self.assertEqual(status, 1)
        self.assertIn("Provider call or spend allowance reached", stderr)
        self.assertEqual(trace["errors"][-1]["activity"], "semantic_judge")
        self.assertEqual(attempts, [("gpt-6-luna", "planning")])
        self.assertFalse((self.run_dir / "output.csv").exists())

    def test_repair_uses_global_call_limit(self):
        status, stderr, trace, attempts, _, _ = self.reviewed_fixture(["FAIL"], extra_args=("--max-calls", "2"))
        self.assertEqual(status, 1)
        self.assertIn("Provider call or spend allowance reached", stderr)
        self.assertEqual(trace["errors"][-1]["activity"], "repair")
        self.assertEqual(trace["prior_attempts"][0]["semantic_review"]["verdict"], "FAIL")
        self.assertEqual(len(attempts), 2)
        self.assertFalse((self.run_dir / "output.csv").exists())

    def test_judge_validation_error_blocks_publication_without_repair(self):
        status, stderr, trace, attempts, feedback, _ = self.reviewed_fixture([None])
        self.assertEqual(status, 1)
        self.assertIn("Provider request could not be completed", stderr)
        self.assertEqual(trace["errors"][-1]["error"], "ResponseValidationError")
        self.assertEqual(trace["errors"][-1]["activity"], "semantic_judge")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(feedback, [])
        self.assertFalse((self.run_dir / "output.csv").exists())

    def test_smoke_checks_entitlement_and_strict_fixture_response(self):
        calls = []

        def transport(method, url, headers, payload, timeout):
            calls.append((method, url, payload))
            self.assertNotIn("Authorization", headers)
            self.assertTrue((self.run_dir / "source_snapshot" / "main.py").is_file())
            if method == "GET":
                return HttpResponse(200, {}, {"data": [{"id": "gpt-6-luna"}]})
            return HttpResponse(200, {}, {
                "id": "resp_smoke_fixture", "status": "completed", "model": "gpt-6-luna",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"ok":true}'}]}],
                "usage": {"input_tokens": 31, "output_tokens": 5},
            })

        args = ["--smoke", "--max-cost-usd", "0.05", "--run-dir", str(self.run_dir)]
        status, stdout, stderr = self.invoke(args, transport=transport)
        self.assertEqual((status, stderr), (0, ""))
        self.assertIn("No campaign cases ran", stdout)
        self.assertEqual([method for method, _, _ in calls], ["GET", "POST"])
        payload = calls[-1][2]
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertLessEqual(payload["max_output_tokens"], 256)
        self.assertEqual(self.manifest()["case_ids"], [])
        self.assertTrue(self.manifest()["structured_response_ok"])
        self.assertEqual(self.manifest()["usage_request_count"], 1)
        self.assertRegex((self.run_dir / "usage_report.md").read_text(), r"\b1 requests?\b")
        self.assertFalse((self.run_dir / "output.csv").exists())
        self.assertFalse((self.run_dir / "traces").exists())


if __name__ == "__main__":
    unittest.main()
