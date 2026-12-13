import csv
from hashlib import sha256
import json
from pathlib import Path
import shlex
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import digest, write_output
from main import DATA_TABLES, _inputs
from package_submission import PackagingError, REQUIRED_SOURCES, package, reproduction_readme
from runtime import canonical_hash, file_sha256, save_checkpoint, write_usage_report


# Exercising archive staging requires a report, while the campaign audit itself has its own tests.
AUDITOR_FIXTURE = '''
import argparse
from pathlib import Path
import shlex

parser = argparse.ArgumentParser()
for option in ("run-dir", "dataset-dir", "output", "evaluation-dir"):
    parser.add_argument("--" + option, type=Path, required=True)
args = parser.parse_args()
paths = sorted((args.run_dir / "traces").glob("*.json"))
report = "".join(f"| {path.stem} | REVIEW | Fixture review |\\n" for path in paths)
(args.evaluation_dir / "evaluation.md").write_text(report, encoding="utf-8")
'''


class PackagingTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dataset = self.root / "dataset"
        self.dataset.mkdir()
        for table in DATA_TABLES:
            (self.dataset / f"{table}.sqlite").write_text(table)
        requests = [{"case_id": f"case_{i:04d}", "as_of": "2026-12-01", "budget_usd": "0"}
                    for i in range(500)]
        self.request_path = self.dataset / "marketing_requests.csv"
        with self.request_path.open("w", newline="", encoding="utf-8") as handle:
            csv_writer = csv.DictWriter(handle, fieldnames=list(requests[0]), lineterminator="\n")
            csv_writer.writeheader()
            csv_writer.writerows(requests)
        self.run = self.root / "run"
        snapshot = self.run / "source_snapshot"
        for name in REQUIRED_SOURCES:
            target = snapshot / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes((Path(__file__).resolve().parents[1] / name).read_bytes())
        (snapshot / "evaluation/main.py").write_text(AUDITOR_FIXTURE)
        self.manifest_path = self.run / "manifest.json"
        ids = [req["case_id"] for req in requests]
        data = {
            "inputs": _inputs(self.dataset, self.request_path),
            "sources": {name: file_sha256(snapshot / name) for name in REQUIRED_SOURCES},
            "requests": requests, "settings": {"mode": "baseline"}, "versions": {},
        }
        fingerprint = canonical_hash(data)
        data.pop("requests")
        (self.run / "traces").mkdir()
        plans = []
        for req in requests:
            cid = req["case_id"]
            plan = {"case_id": cid, "allocations": [], "unallocated_budget_usd": 0.0, "decision_metrics": [],
                    "creative_recommendations": [], "comparisons": [], "evidence_refs": [], "rationale": "Fixture"}
            case_fingerprint = canonical_hash({"run": fingerprint, "request": req})
            trace = {
                "case_id": cid, "request": req, "plan": plan, "plan_digest": digest(plan),
                "case_fingerprint": case_fingerprint, "mode": "baseline", "run_status": "complete",
            }
            trace_path = self.run / "traces" / f"{cid}.json"
            trace_path.write_text(json.dumps(trace))
            value = {"plan": plan, "trace_sha256": file_sha256(trace_path)}
            save_checkpoint(self.run / "checkpoints" / f"{cid}.json", case_fingerprint, value)
            plans.append(plan)
        self.output = self.root / "output.csv"
        write_output(self.output, plans, ids)
        self.manifest = {**data, "fingerprint": fingerprint, "source_snapshot": snapshot.name,
                         "case_ids": ids, "request_count": 500, "completed_count": 500, "failed_cases": {},
                         "full_scored": True, "status": "complete", "output_sha256": file_sha256(self.output)}
        self.save_manifest()
        write_usage_report(self.run, self.run / "usage_report.md", 500)
        self.stage = self.root / "submission-stage"
        self.archive = self.root / "code.zip"

    def save_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest))

    def package_fixture(self):
        return package(self.run, self.output, self.stage, self.archive, self.dataset)

    def test_packages_only_selected_sources_traces_and_reports(self):
        (self.run / "source_snapshot" / "private.key").write_text("skip unlisted files")
        (self.run / "traces" / "case_9000.json").write_text("skip unscored traces")
        self.assertEqual(self.package_fixture(), {"REVIEW": 500})
        self.assertEqual(self.manifest["output_sha256"], file_sha256(self.output))
        with ZipFile(self.archive) as archive:
            names = set(archive.namelist())
            self.assertEqual(names, REQUIRED_SOURCES | {".env.example", "evaluation/evaluation.md",
                             "evaluation/usage_report.md"}
                             | {f"traces/{cid}.json" for cid in self.manifest["case_ids"]})
            self.assertIn(b"## Reproduce the packaged run", archive.read("README.md"))
            self.assertEqual(archive.read(".env.example"), b"OPENAI_API_KEY=\n")
            self.assertEqual(archive.read("evaluation/usage_report.md"), (self.run / "usage_report.md").read_bytes())
        original = file_sha256(self.archive)
        with self.assertRaisesRegex(PackagingError, "fresh"):
            self.package_fixture()
        self.assertEqual(file_sha256(self.archive), original)

    def test_reproduction_command_preserves_reviewed_hybrid_settings(self):
        settings = {
            "mode": "hybrid", "workers": 4, "max_rounds": 16,
            "runtime_config": {"model": "gpt-6-luna", "reasoning_effort": "medium",
                               "max_output_tokens": 8192, "max_calls": 9000, "max_cost_usd": 30.0,
                               "env_path": "/private/local/.env", "api_key": "fixture-private-key"},
            "judge_model": "gpt-6.2-sol", "repair_model": "gpt-6.2-sol", "max_review_repairs": 1,
            "require_model_listed": True, "continue_on_case_error": True,
        }
        readme = reproduction_readme(b"# Captured title\n\nCaptured content.\n", settings).decode()
        command = readme.split("```bash\n", 1)[1].split("\n```", 1)[0]
        self.assertEqual(shlex.split(command), [
            "python3", "main.py", "--mode", "hybrid", "--dataset-dir", "/path/to/kickoff-dataset",
            "--run-dir", "/path/to/fresh-run", "--output", "/path/to/output.csv", "--workers", "4",
            "--max-rounds", "16", "--model", "gpt-6-luna", "--reasoning-effort", "medium",
            "--max-output-tokens", "8192", "--max-calls", "9000", "--max-cost-usd", "30.0",
            "--judge-model", "gpt-6.2-sol", "--max-review-repairs", "1", "--repair-model", "gpt-6.2-sol",
            "--approved-full-run", "--require-model-listed", "--continue-on-case-error",
        ])
        self.assertNotIn("/private/local/.env", readme)
        self.assertNotIn("fixture-private-key", readme)
        self.assertIn("Captured content.", readme)

    def test_rejects_incomplete_run(self):
        self.manifest["completed_count"] = 499
        self.save_manifest()
        with self.assertRaisesRegex(PackagingError, "completed 500-case"):
            self.package_fixture()
        self.assertFalse(self.archive.exists())

    def test_replay_readme_declares_recorded_decisions_and_paid_history(self):
        settings = {"mode": "hybrid", "execution_method": "verified_decision_replay", "api_disabled": True,
            "runtime_config": {"model": "gpt-6-luna", "reasoning_effort": "medium", "max_output_tokens": 8192,
                               "max_calls": 12000, "max_cost_usd": 35.26}}
        readme = reproduction_readme(b"# Agent\n\nOriginal documentation.\n", settings).decode()
        self.assertIn("previously recorded, paid model decisions", readme)
        self.assertIn("Cached semantic opinions remain identified as cached", readme)
        self.assertIn("Generate fresh predictions", readme)
        self.assertIn("--mode hybrid", readme)
        with self.assertRaises(PackagingError):
            reproduction_readme(b"# Agent\n", {**settings, "api_disabled": False})

    def test_rejects_missing_trace(self):
        (self.run / "traces" / "case_0000.json").unlink()
        with self.assertRaisesRegex(PackagingError, "Missing required file traces/"):
            self.package_fixture()
        self.assertFalse(self.archive.exists())

    def test_rejects_trace_with_secret(self):
        path = self.run / "traces" / "case_0000.json"
        trace = json.loads(path.read_text())
        trace["authorization"] = "Bearer fixture-example-token"
        path.write_text(json.dumps(trace))
        with self.assertRaisesRegex(PackagingError, "Potential private material"):
            self.package_fixture()
        self.assertFalse(self.archive.exists())

    def test_rejects_manifest_path_traversal(self):
        contents = b"Outside source"
        (self.run / "outside.py").write_bytes(contents)
        self.manifest["sources"]["../outside.py"] = sha256(contents).hexdigest()
        selection = {name: self.manifest[name] for name in ("inputs", "sources", "settings", "versions")}
        self.manifest["fingerprint"] = canonical_hash({**selection, "requests": list(csv.DictReader(
            self.request_path.read_text().splitlines()
        ))})
        self.save_manifest()
        with self.assertRaisesRegex(PackagingError, "Unsafe path"):
            self.package_fixture()
        self.assertFalse(self.stage.exists())

    def test_rejects_mismatched_usage_report(self):
        (self.run / "usage_report.md").write_text("# Unrelated usage report\n")
        with self.assertRaisesRegex(PackagingError, "usage ledger"):
            self.package_fixture()
        self.assertFalse(self.archive.exists())

    def test_hard_failure_retains_report_without_publishing_archive(self):
        def offline(cwd, *args):
            status = original(cwd, *args)
            if args[0] == "evaluation/main.py":
                path = cwd / "evaluation" / "evaluation.md"
                report = path.read_text().replace("| REVIEW |", "| FAIL |", 1)
                path.write_text(report)
                return 1
            return status

        from package_submission import run_offline as original
        with patch("package_submission.run_offline", side_effect=offline):
            with self.assertRaisesRegex(PackagingError, "1 FAIL"):
                self.package_fixture()
        self.assertTrue((self.stage / "evaluation" / "evaluation.md").is_file())
        self.assertFalse(self.archive.exists())


if __name__ == "__main__":
    unittest.main()
