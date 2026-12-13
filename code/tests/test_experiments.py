"""Exercise bounded paired orchestration without live provider calls."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch


CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

import experiments
from runtime import HttpResponse, ResponsesClient, file_sha256


class PilotTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.run_dir = Path(scratch.name) / "paired"

    def invoke(self, ceiling="1.50", suite="paired", *, validated=False):
        args = ["--run-dir", str(self.run_dir), "--max-cost-usd", ceiling, "--suite", suite]
        if validated:
            args.append("--validated")
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            exit_code = experiments.main(args)
        return exit_code, out.getvalue(), err.getvalue()

    def registry(self):
        return json.loads((self.run_dir / "registry.json").read_text(encoding="utf-8"))

    def test_paired_defaults_call_cli_and_audit_both_local_fixture_runs(self):
        commands = []
        actual_main = experiments.runner.main

        def offline_fixture(argv):
            commands.append(argv.copy())
            argv[argv.index("--mode") + 1] = "baseline"
            return actual_main(argv)

        with patch.object(experiments.runner, "main", side_effect=offline_fixture):
            status, stdout, stderr = self.invoke()
        self.assertEqual((status, stderr), (0, ""))
        self.assertIn("gpt-6-luna complete, 4/4 complete", stdout)
        self.assertIn("gpt-6.2-sol complete, 4/4 complete", stdout)
        self.assertEqual(len(commands), 2)
        self.assertEqual([
            (argv[argv.index("--model") + 1], Decimal(argv[argv.index("--max-cost-usd") + 1]),
             argv[argv.index("--workers") + 1]) for argv in commands
        ], [("gpt-6-luna", Decimal(".50"), "2"), ("gpt-6.2-sol", Decimal("1.00"), "1")])
        for argv in commands:
            self.assertEqual(argv[argv.index("--mode") + 1], "hybrid")
            self.assertEqual(argv[argv.index("--max-rounds") + 1], "16")
            self.assertEqual(argv[argv.index("--max-calls") + 1], "120")
            self.assertEqual(argv[argv.index("--reasoning-effort") + 1], "medium")
            self.assertNotIn("--approved-full-run", argv)
            self.assertNotIn("sample_output.csv", " ".join(argv))
        registry = self.registry()
        self.assertEqual(registry["case_ids"], list(experiments.CASE_IDS))
        self.assertEqual(registry["status"], "complete")
        for run in registry["runs"]:
            self.assertEqual(run["evaluation_status"], "complete")
            self.assertEqual(sum(run["verdicts"].values()), 4)
            self.assertTrue((self.run_dir / run["evaluation_report"]).is_file())
            self.assertTrue((self.run_dir / run["run_dir"] / "source_snapshot" / "experiments.py").is_file())

    def test_unsupported_model_records_failure_and_evaluation_without_fallback(self):
        actual_main = experiments.runner.main
        endpoints = []

        def transport(method, url, headers, payload, timeout):
            endpoints.append(method)
            return HttpResponse(200, {}, {"data": [{"id": "gpt-6-luna"}]})

        def fixture(argv):
            if argv[argv.index("--model") + 1] == "gpt-6-luna":
                argv[argv.index("--mode") + 1] = "baseline"
                return actual_main(argv)
            return actual_main(argv, transport=transport)

        with patch.object(experiments.runner, "main", side_effect=fixture):
            status, stdout, stderr = self.invoke("0.90")
        self.assertEqual(status, 1)
        self.assertEqual(endpoints, ["GET"])
        self.assertIn("absent from this account's model list", stderr)
        self.assertIn("gpt-6.2-sol failed, 0/4 complete", stdout)
        luna, sol = self.registry()["runs"]
        self.assertEqual([luna["ceiling_usd"], sol["ceiling_usd"]], [0.30, 0.60])
        self.assertEqual(sol["verdicts"], {"FAIL": 4})
        self.assertFalse(sol["model_listed"])
        self.assertFalse((self.run_dir / "sol" / "output.csv").exists())
        self.assertTrue((self.run_dir / sol["evaluation_report"]).is_file())

    def test_source_change_stops_second_model(self):
        sources = experiments.runner._sources()
        with (
            patch.object(experiments.runner, "_sources", side_effect=[sources, sources, {**sources, "main.py": "changed"}]),
            patch.object(experiments.runner, "main", return_value=1) as model_run,
        ):
            status, _, stderr = self.invoke()
        self.assertEqual(status, 1)
        self.assertIn("source or inputs changed", stderr)
        self.assertEqual(model_run.call_count, 1)
        self.assertEqual(self.registry()["status"], "failed")

    def test_missing_or_excessive_budget_prevents_any_model_run(self):
        with patch.object(experiments.runner, "main") as model_run, redirect_stderr(io.StringIO()):
            for args in ([], ["--max-cost-usd", "1.51"], ["--max-cost-usd", "NaN"], ["--max-cost-usd", "0"]):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    experiments.main(["--run-dir", str(self.run_dir), *args])
        model_run.assert_not_called()
        self.assertFalse(self.run_dir.exists())

    def run_representative_fixture(self, *, planner_error=None, judge_error=None, validated=False, hard_error=None):
        runner = experiments.runner
        actual_main = runner.main
        actual_plan = runner.CampaignAgent.plan
        configurations = {}

        def fixture_transport(method, url, headers, payload, timeout):
            self.assertNotIn("Authorization", headers)
            if method == "GET":
                return HttpResponse(200, {}, {"data": [{"id": "gpt-6-luna"}, {"id": "gpt-6.2-sol"}]})
            model = payload["model"]
            usage = {"input_tokens": 100, "output_tokens": 10}
            if isinstance(payload["input"], str):
                case_id = payload["input"]
                if case_id == planner_error:
                    return HttpResponse(400, {}, {"model": model, "usage": usage})
                result = {"ok": True}
            else:
                from evaluation.judge import CHECKS
                packet = json.loads(payload["input"][1]["content"])
                case_id = packet["request"]["case_id"]
                plan = packet["agent"]["plan"]
                self.assertEqual(plan["case_id"], case_id)
                findings = [{"severity": "FAIL", "claim": "Fixture critique", "reason": "Fixture reason",
                             "source_ids": [case_id]}] if case_id == "case_01" and "Fixture repair." not in plan["rationale"] else []
                result = {"verdict": "FAIL" if findings else "PASS", "checked": list(CHECKS),
                          "findings": findings, "unchecked": []}
                if case_id == hard_error:
                    result.update(verdict="REVIEW", unchecked=["Check interpretation"])
                if case_id == judge_error:
                    result.pop("checked")
            return HttpResponse(200, {}, {
                "id": f"resp_fixture_{case_id}", "status": "completed", "model": model, "usage": usage,
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(result)}]}],
            })

        def client(config, run_dir, transport=None):
            configurations[config.model] = config
            return ResponsesClient(config, run_dir, transport=fixture_transport)

        def plan(agent, request, trace, feedback=None):
            agent.client.respond(input=request["case_id"], schema=runner.SMOKE_SCHEMA, purpose="fixture_planning")
            baseline = runner.CampaignAgent(agent.store, agent.run_dir)
            result = actual_plan(baseline, request, trace)
            if feedback:
                self.assertEqual(feedback["verdict"], "FAIL")
                result["rationale"] += " Fixture repair."
            return result

        def audit_fixture(src, trace):
            # The orchestration fixture uses deliberately incomplete numeric plans.
            # Control the repair trigger here. The final evaluate_run still audits every plan.
            if src.request["case_id"] == hard_error and trace.get("planning_attempt") == 1:
                return {"decision": ["Rollout and remainder do not reconcile"]}
            return {}

        with (
            patch("evaluation.judge._offline_failures", side_effect=audit_fixture),
            patch.object(runner, "main", side_effect=actual_main) as invoked,
            patch.object(runner, "ResponsesClient", side_effect=client),
            patch.object(experiments, "ResponsesClient", side_effect=client),
            patch.object(runner.CampaignAgent, "plan", plan),
        ):
            status, stdout, stderr = self.invoke("2.00", "representative", validated=validated)
        self.assertEqual(invoked.call_count, 1)
        self.assertEqual({model: config.max_cost_usd for model, config in configurations.items()},
                         {"gpt-6-luna": 2.00, "gpt-6.2-sol": 2.00} if validated
                         else {"gpt-6-luna": 0.50, "gpt-6.2-sol": 1.50})
        if validated:
            self.assertTrue(all(config.max_calls == 250 and config.max_output_tokens == 8192
                                for config in configurations.values()))
        return status, stdout, stderr

    def test_representative_requests_critique_and_total_usage(self):
        status, _, stderr = self.run_representative_fixture()
        self.assertEqual((status, stderr), (0, ""))
        registry = self.registry()
        dataset = experiments.runner.ROOT / "dataset"
        expected = []
        for name, ids in (("sample_marketing_requests.csv", experiments.CASE_IDS),
                          ("marketing_requests.csv", experiments.REPRESENTATIVE_SCORED_CASES)):
            self.assertEqual(registry["original_request_hashes"][name], file_sha256(dataset / name))
            by_id = {row["case_id"]: row for row in experiments.load_requests(dataset / name)}
            expected.extend(by_id[case_id] for case_id in ids)
            self.assertTrue(all(registry["case_origins"][case_id] == name for case_id in ids))
        selected = self.run_dir / registry["selected_requests"]
        self.assertEqual(experiments.load_requests(selected), expected)
        self.assertEqual(registry["inputs"]["requests_sha256"], file_sha256(selected))
        self.assertTrue((self.run_dir / "luna" / "output.csv").is_file())
        self.assertEqual(registry["semantic_judge"]["case_results"]["case_01"]["verdict"], "FAIL")
        self.assertEqual(registry["status"], "complete")
        self.assertEqual(registry["groups"]["regression"]["semantic_verdicts"]["FAIL"], 1)
        self.assertEqual(sum(registry["groups"]["scored"]["independent_verdicts"].values()), 10)
        self.assertEqual(registry["usage"]["attempts_by_endpoint"], {"models": 2, "responses": 28})
        report = (self.run_dir / "usage_report.md").read_text(encoding="utf-8")
        self.assertIn("14 requests", report)
        self.assertIn("3,080 tokens in total", report)
        self.assertIn("$0.004410 in total", report)
        self.assertIn("provider attempts across planner and judge ledgers totaled 30", report)
        for name, sha in registry["sources"].items():
            for stage in ("luna", "semantic_judge"):
                self.assertEqual(file_sha256(self.run_dir / stage / "source_snapshot" / name), sha)
        with patch.object(experiments.runner, "main") as main:
            self.assertEqual(self.invoke("2.00", "representative")[0], 1)
            main.assert_not_called()
        self.assertEqual(self.registry(), registry)

    def test_representative_partial_planner_and_judge_errors_are_distinct(self):
        status, _, stderr = self.run_representative_fixture(planner_error="case_12", judge_error="case_34")
        self.assertEqual(status, 1)
        self.assertIn("Completed 13/14 cases. CSV publication was blocked.", stderr)
        self.assertFalse((self.run_dir / "luna" / "output.csv").exists())
        registry = self.registry()
        self.assertEqual(registry["status"], "failed")
        luna = registry["runs"][0]
        self.assertEqual(luna["attempted"], 14)
        self.assertEqual(luna["completed"], 13)
        judge = registry["semantic_judge"]
        self.assertEqual(judge["case_results"]["case_12"], {"status": "planner_failed"})
        self.assertEqual(judge["case_results"]["case_34"], {"status": "judge_error", "error": "ResponseValidationError"})
        self.assertEqual(judge["case_results"]["case_01"]["status"], "complete")
        self.assertEqual(judge["case_results"]["case_01"]["verdict"], "FAIL")
        self.assertEqual(judge["error_count"], 1)
        self.assertEqual(judge["completed_count"], 12)
        self.assertEqual(registry["usage"]["provider_attempts"], 29)
        report = (self.run_dir / "usage_report.md").read_text(encoding="utf-8")
        self.assertIn("2,970 tokens in total", report)
        self.assertIn("$0.004110 in total", report)
        self.assertIn("http error 1", report)
        self.assertIn("validation error 1", report)

    def test_embedded_hard_failure_reaches_repair_even_when_model_did_not_fail(self):
        status, _, stderr = self.run_representative_fixture(validated=True, hard_error="case_12")
        self.assertEqual((status, stderr), (0, ""))
        reviews = self.registry()["semantic_judge"]
        self.assertEqual(reviews["repair_attempts"], 2)
        trace = json.loads((self.run_dir / reviews["case_results"]["case_12"]["trace"]).read_text())
        previous = trace["prior_attempts"][0]["semantic_review"]
        self.assertEqual((previous["semantic_verdict"], previous["verdict"]), ("REVIEW", "FAIL"))
        self.assertEqual(previous["offline_failures"], {"decision": ["Rollout and remainder do not reconcile"]})
        self.assertEqual(trace["semantic_review"]["offline_failures"], {})
        self.assertEqual(trace["run_status"], "complete")

    def test_validated_representative_reads_embedded_critiques_and_one_ledger(self):
        status, _, stderr = self.run_representative_fixture(validated=True)
        self.assertEqual((status, stderr), (0, ""))
        registry = self.registry()
        self.assertTrue(registry["validated"])
        self.assertEqual(registry["status"], "complete")
        self.assertFalse((self.run_dir / "semantic_judge").exists())
        self.assertEqual(registry["usage"]["attempts_by_endpoint"], {"models": 1, "responses": 30})
        report = (self.run_dir / "usage_report.md").read_text(encoding="utf-8")
        self.assertIn("$0.005010 in total", report)
        judge = registry["semantic_judge"]
        self.assertEqual(judge["repair_attempts"], 1)
        self.assertEqual(judge["completed_count"], 14)
        self.assertTrue(judge["embedded"])
        repaired = judge["case_results"]["case_01"]
        self.assertTrue(repaired["repair_attempted"])
        self.assertEqual(repaired["plan_status"], "complete")
        self.assertIn(repaired["verdict"], {"REVIEW", "PASS"})
        trace = json.loads((self.run_dir / repaired["trace"]).read_text(encoding="utf-8"))
        self.assertEqual(trace["prior_attempts"][0]["semantic_review"]["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
