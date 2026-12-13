import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_final as launcher
from runtime import _SCHEMA


class ApprovedLaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runs = self.root / "code" / "runs"
        self.paused = self.runs / "scored-reviewed-v6"
        self.work = self.runs / "final-approved40-v7"
        self.full = self.runs / "scored-reviewed-v7"
        self.record_run(self.paused, "failed", [(333_333_333, 400_000_000), (None, 123_456_789)], full=True)
        self.root_patch = patch.object(launcher, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        for name, result in (("_sources", {"main.py": "fixture-source"}), ("_inputs", {"data": "fixture-data"})):
            mocked = patch.object(launcher.runner, name, return_value=result)
            mocked.start()
            self.addCleanup(mocked.stop)

    @staticmethod
    def record_run(path, status, entries, *, full=False):
        path.mkdir(parents=True, exist_ok=True)
        (path / "manifest.json").write_text(json.dumps({"status": status, "full_scored": full,
                                                       "request_count": 500 if full else len(launcher.VALIDATION_CASES)}), encoding="utf-8")
        with closing(sqlite3.connect(path / "usage.sqlite")) as db, db:
            db.executescript(_SCHEMA)
            for cost, reserved in entries:
                inserted = db.execute("INSERT INTO attempts VALUES (NULL, 'responses', 'fixture', 'gpt-6-luna', 'now', ?)",
                                      (reserved,))
                if cost != "missing":
                    db.execute("INSERT INTO outcomes VALUES (?, 'now', 'completed', 200, 'gpt-6-luna', NULL, NULL, NULL, ?)",
                               (inserted.lastrowid, cost))

    def state(self):
        return json.loads((self.work / "state.json").read_text(encoding="utf-8"))

    @staticmethod
    def verdicts(failed=None):
        return [{"case_id": cid, "verdict": "FAIL" if cid == failed else "REVIEW", "run_complete": True}
                for cid in launcher.VALIDATION_CASES]

    def paid_fixture(self, arguments):
        path = Path(arguments[arguments.index("--run-dir") + 1])
        if "--case-id" in arguments:
            self.record_run(path, "complete", [(205_432_100, 250_000_000), ("missing", 14_000_000)])
            return 0
        if "--resume" in arguments:
            self.record_run(path, "complete", [(610_000_000, 650_000_000)], full=True)
            return 0
        self.record_run(path, "failed", [(1_200_003_000, 1_250_000_000)], full=True)
        return 1

    def invoke(self, args=()):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            status = launcher.main(list(args))
        return status, err.getvalue()

    def test_launch_and_resume_keep_exact_ceiling_and_sqlite_debits(self):
        with (patch.object(launcher.runner, "main", side_effect=self.paid_fixture) as main,
              patch.object(launcher, "evaluate_run", return_value=self.verdicts()) as evaluate):
            self.assertEqual(self.invoke()[0], 1)
            state = self.state()
            self.assertEqual(state["status"], "full_incomplete")
            self.assertEqual(state["validation_ceiling_nanos"], 750_000_000)
            self.assertEqual(state["full_ceiling_nanos"], 39_320_000_000)
            self.assertEqual(state["debits"]["paused"]["held_nanos"], 123_456_789)
            self.assertEqual(state["debits"]["validation"]["held_nanos"], 14_000_000)
            self.assertEqual(state["debits"]["full"]["charged_nanos"], 1_200_003_000)
            self.assertIn("--approved-full-run", state["full_argv"])
            self.assertEqual([call.args[0] for call in main.call_args_list], [state["validation_argv"], state["full_argv"]])
            self.assertEqual(self.invoke(("--resume",))[0], 0)
            new_state = self.state()
            self.assertEqual(new_state["full_ceiling_nanos"], state["full_ceiling_nanos"])
            self.assertEqual(new_state["full_argv"], state["full_argv"])
            self.assertEqual(main.call_args.args[0], [*state["full_argv"], "--resume"])
            self.assertEqual(new_state["debits"]["full"]["charged_nanos"], 1_810_003_000)
            self.assertEqual(new_state["status"], "full_complete")
            evaluate.assert_called_once()

    def test_validation_hard_fail_blocks_full_run_and_records_debit(self):
        with (patch.object(launcher.runner, "main", side_effect=self.paid_fixture) as main,
              patch.object(launcher, "evaluate_run", return_value=self.verdicts(failed="case_52"))):
            status, error = self.invoke()
            self.assertEqual(status, 1)
            self.assertIn("audit blocked the full run", error)
            self.assertFalse(self.full.exists())
            self.assertEqual(self.state()["validation_verdicts"]["case_52"], "FAIL")
            self.assertEqual(self.state()["debits"]["validation"]["committed_nanos"], 219_432_100)
            self.assertEqual(self.invoke(("--resume",))[0], 1)
            main.assert_called_once()

    def test_running_prior_manifest_and_invalid_ledger_block_paid_calls(self):
        self.record_run(self.paused, "running", [], full=True)
        with patch.object(launcher.runner, "main") as main:
            status, error = self.invoke()
            self.assertEqual(status, 1)
            self.assertIn("Wait for it to stop", error)
            self.record_run(self.paused, "failed", [(None, -1)], full=True)
            status, error = self.invoke()
            self.assertEqual(status, 1)
            self.assertIn("invalid usage debit", error)
            main.assert_not_called()

    def test_validation_ceiling_cannot_exceed_remaining_authorized_spend(self):
        self.record_run(self.paused, "failed", [(39_100_000_000, 39_100_000_000)], full=True)
        with patch.object(launcher.runner, "main", side_effect=self.paid_fixture) as main:
            self.assertEqual(self.invoke()[0], 1)
            [args] = main.call_args.args
            self.assertEqual(args[args.index("--max-cost-usd") + 1], "0.44")
            self.assertFalse(self.full.exists())

    def test_failed_validation_resumes_under_same_cap_before_full_launch(self):
        def fixture(arguments):
            path = Path(arguments[arguments.index("--run-dir") + 1])
            if "--case-id" in arguments and "--resume" not in arguments:
                self.record_run(path, "failed", [(100_000_000, 150_000_000)])
                return 1
            return self.paid_fixture(arguments)
        with (patch.object(launcher.runner, "main", side_effect=fixture) as main,
              patch.object(launcher, "evaluate_run", return_value=self.verdicts())):
            self.assertEqual(self.invoke()[0], 1)
            initial = self.state()
            self.assertEqual(initial["status"], "validation_blocked")
            self.assertFalse(self.full.exists())
            self.assertEqual(self.invoke(("--resume",))[0], 1)
            final = self.state()
            self.assertEqual(final["status"], "full_incomplete")
            self.assertEqual(final["validation_argv"], initial["validation_argv"])
            self.assertEqual(main.call_args_list[1].args[0], [*initial["validation_argv"], "--resume"])
            self.assertEqual(final["debits"]["validation"]["committed_nanos"], 319_432_100)
            self.assertLessEqual(final["debits"]["paused"]["committed_nanos"]
                                 + final["debits"]["validation"]["committed_nanos"]
                                 + final["full_ceiling_nanos"], launcher.APPROVED_NANOS)
            self.assertEqual(main.call_count, 3)


if __name__ == "__main__":
    unittest.main()
