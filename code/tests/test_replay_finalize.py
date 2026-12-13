"""Local-only replay tests using synthetic checkpoints and the published source records."""
from contextlib import closing
from copy import deepcopy
import csv
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

CODE = Path(__file__).resolve().parents[1]
DATA = CODE.parent / "dataset"
sys.path.insert(0, str(CODE))
import replay_finalize as replay
from agent import empty_interpretation
from contracts import plan_to_row
from replay_finalize import runner, runtime


def ledger(folder, cid, suffix, *, unknown=False):
    folder.mkdir(exist_ok=True)
    with closing(sqlite3.connect(folder / runtime.LEDGER_NAME)) as db, db:
        db.executescript(runtime._SCHEMA)
        for i, purpose in enumerate(("strategy", "semantic_judge"), 1):
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?)",
                       (i, "responses", f"{cid}:{purpose}", "fixture", "start", 150))
            db.execute("INSERT INTO outcomes VALUES(?,?,?,?,?,?,?,?,?)",
                       (i, "end", "completed", 200, "fixture", None, f"resp_{suffix}_{i}", None, 100))
        if unknown:
            for i in (3, 4):
                db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?)",
                           (i, "responses", "retry", "fixture", "start", 500))
            db.execute("INSERT INTO outcomes VALUES(3,'end','transport_error',NULL,'fixture',NULL,NULL,NULL,NULL)")


class UsageTests(unittest.TestCase):
    def test_attempt_keys_remapped_and_unknown_charges_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger(root/"one", "case_1", "a", unknown=True)
            ledger(root/"two", "case_2", "b")
            index = replay._combine_ledgers([root/"one", root/"two"], root/"usage.sqlite")
            self.assertEqual(len(index), 4)
            with closing(sqlite3.connect(root/"usage.sqlite")) as db:
                totals = db.execute("""
                    SELECT count(*), count(o.attempt_id), sum(cost_nanos),
                           sum(CASE WHEN cost_nanos IS NULL THEN reserved_nanos ELSE 0 END)
                    FROM attempts a LEFT JOIN outcomes o ON a.id=o.attempt_id
                """).fetchone()
                self.assertEqual(totals, (6, 5, 400, 1000))
                self.assertEqual(db.execute("SELECT count(*) FROM origin WHERE source_attempt_id=1").fetchone(), (2,))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_provider_response_cannot_be_counted_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("one", "two"):
                ledger(root/folder, "case_1", "same")
            with self.assertRaisesRegex(replay.ReplayError, "Duplicate provider"):
                replay._combine_ledgers([root/"one", root/"two"], root/"usage.sqlite")

    def test_complete_selection_in_order_or_reject_gap(self):
        sources = [({}, {"x", "y"}, {"x"}), ({}, {"x"}, {"x"})]
        with self.assertRaisesRegex(replay.ReplayError, "coverage"):
            replay._select(sources, ["x", "y"])
        sources.append(({}, {"y"}, {"y"}))
        self.assertEqual(replay._select(sources, ["x", "y"]), {"x": 1, "y": 2})


@unittest.skipUnless(DATA.is_dir(), "Requires original campaign records")
class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.req = next(r for r in runner.load_requests(DATA/"marketing_requests.csv")
                       if r["case_id"] == "case_596")
        cls.inputs = runner._inputs(DATA, DATA/"marketing_requests.csv")
        cls.store = runner.EvidenceStore(DATA)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root/"result"
        self.output = self.root/"output.csv"
        self.folder = self.root/"source"
        self.cid = self.req["case_id"]
        self.trace_path = self.folder/"traces"/f"{self.cid}.json"
        self.checkpoint = self.folder/"checkpoints"/self.trace_path.name
        self.manifest_path = self.folder/"manifest.json"
        self.manifest = dict(inputs=self.inputs, sources=runner._sources(), versions=replay._versions(),
                             case_ids=[self.cid], request_count=1, completed_count=1,
                             failed_cases={}, status="complete", source_snapshot=runner.SOURCE_SNAPSHOT,
                             settings=dict(mode="hybrid", judge_model="fixture", runtime_config={}))
        self.save_manifest()
        runner._prepare_snapshot(self.folder, self.manifest["sources"])
        ledger(self.folder, self.cid, "fixture")
        self.fp = runner._case_fingerprint(self.manifest["fingerprint"], self.req)
        agent = runner.CampaignAgent(self.store, self.root)
        bundle = self.store.bundle(self.req)
        analysis, allocation = agent._numeric(bundle)
        decision = dict(interpretation=empty_interpretation(), evidence_refs=[], creative_recommendations=[],
                        rationale="Use the main panel and exclude the separate refill.", comparisons=[
                            dict(status="analyzed", comparison_id=row["comparison_id"], arms=row["arms"],
                                 finding="Reconcile household overlap before attributing any result.")
                            for row in analysis["comparisons"]])
        self.trace = dict(case_id=self.cid, request=self.req, as_of=self.req["as_of"],
                          prompt_version=runner.PROMPT_VERSION, case_fingerprint=self.fp, mode="hybrid",
                          run_status="complete", brief=bundle["brief"], retrieval_audit=bundle["retrieval_audit"],
                          creative_observations=[], decision_drafts=[decision],
                          model_responses=[dict(id="resp_fixture_1", model="fixture", usage=None)],
                          semantic_review=dict(case_id=self.cid, response_id="resp_fixture_2",
                                               model="fixture", usage=None, verdict="REVIEW"),
                          tool_events=[dict(name=name, arguments={}, result=dict(case_id=self.cid))
                                       for name in ("read_brief", "retrieve_evidence", "calculate_plan",
                                                    "read_comparisons")])
        plan = agent._compose(bundle, self.req, self.trace, analysis, allocation, decision["interpretation"], decision)
        # Simulate the previous deterministic formatter, leaving the decision untouched.
        for key in ("calculated_finding", "finding"):
            comp = plan["comparisons"][0]
            comp[key] = comp[key].replace("reported outcomes within this delivery only", "qualifying")
        self.save_trace()

    def save_manifest(self):
        self.manifest["fingerprint"] = replay._fingerprint(self.manifest, [self.req])
        runtime.atomic_write_json(self.manifest_path, self.manifest)

    def save_trace(self):
        self.trace["plan_digest"] = runner.digest(self.trace["plan"])
        runtime.atomic_write_json(self.trace_path, self.trace)
        runtime.save_checkpoint(self.checkpoint, self.fp,
                                dict(plan=self.trace["plan"], trace_sha256=runtime.file_sha256(self.trace_path)))

    def finalize(self, sources=None):
        # Restrict only the test corpus to one original request. All actual validators still run.
        with patch.object(replay, "CASE_COUNT", 1), patch.object(replay.audit, "read_requests", return_value=[self.req]), \
             patch.object(runtime.ResponsesClient, "__init__", side_effect=AssertionError("client constructed")), \
             patch("socket.socket.connect", side_effect=AssertionError("network attempted")):
            return replay.finalize(DATA, sources or [self.folder], self.run, self.output)

    def test_recompute_and_audit_without_network_or_previous_csv(self):
        old = self.trace_path.read_bytes()
        manifest = self.finalize()
        self.assertEqual(self.trace_path.read_bytes(), old)
        self.assertTrue(manifest["api_disabled"])
        self.assertEqual(manifest["output_sha256"], runtime.file_sha256(self.output))
        self.assertEqual(manifest["fingerprint"], replay._fingerprint(manifest, [self.req]))
        result = json.loads((self.run/"traces"/self.trace_path.name).read_text())
        self.assertTrue(result["semantic_review"]["cached"])
        self.assertEqual(result["semantic_review"]["reviewed_plan_digest"], self.trace["plan_digest"])
        self.assertNotEqual(result["plan_digest"], self.trace["plan_digest"])
        self.assertIn("128 reported outcomes", result["plan"]["comparisons"][0]["finding"])
        self.assertEqual(result["decision_drafts"], self.trace["decision_drafts"])
        self.assertEqual(result["plan"]["allocations"], self.trace["plan"]["allocations"])
        self.assertEqual(result["plan"]["decision_metrics"], self.trace["plan"]["decision_metrics"])
        checkpoint = json.loads((self.run/"checkpoints"/self.trace_path.name).read_text())
        with self.output.open(encoding="utf-8", newline="") as stream:
            row = next(csv.DictReader(stream))
        for plan in (checkpoint["value"]["plan"], result["plan"]):
            self.assertEqual(row, {k: str(v) for k, v in plan_to_row(plan).items()})
        self.assertEqual(manifest["audit_counts"], {"REVIEW": 1})
        self.assertEqual(runner._reusable_plan(self.run, self.req, result["case_fingerprint"], require_review=True),
                         result["plan"])

    def test_earlier_failed_attempt_is_retained(self):
        earlier = self.root/"earlier"
        earlier.mkdir()
        ledger(earlier, self.cid, "early")
        runner._prepare_snapshot(earlier, self.manifest["sources"])
        previous = dict(self.manifest, status="failed", failed_cases={self.cid: "provider"}, completed_count=0)
        runtime.atomic_write_json(earlier/"manifest.json", previous)
        failed = dict(self.trace, run_status="failed", errors=[dict(error="provider")])
        runtime.atomic_write_json(earlier/"traces"/self.trace_path.name, failed)
        self.finalize([earlier, self.folder])
        trace = json.loads((self.run/"traces"/self.trace_path.name).read_text())
        self.assertEqual(trace["prior_run_attempts"][0]["trace"], failed)

    def test_dataset_mismatch(self):
        self.manifest["inputs"] = dict(self.inputs, requests_sha256="altered")
        self.save_manifest()
        with self.assertRaisesRegex(replay.ReplayError, "dataset"):
            self.finalize()
        self.assertFalse(self.output.exists())

    def test_source_mismatch_even_with_updated_fingerprint(self):
        self.manifest["sources"]["agent.py"] = "altered"
        self.save_manifest()
        with self.assertRaisesRegex(replay.ReplayError, "critical module"):
            self.finalize()
        self.assertFalse(self.output.exists())

    def test_trace_hash_mismatch(self):
        self.trace["decision_drafts"][-1]["rationale"] = "Changed"
        runtime.atomic_write_json(self.trace_path, self.trace)
        with self.assertRaisesRegex(replay.ReplayError, "checkpoint"):
            self.finalize()
        self.assertFalse(self.output.exists())

    def test_resealed_decision_change_rejected(self):
        self.trace["decision_drafts"][-1]["rationale"] = "Changed"
        self.save_trace()
        with self.assertRaisesRegex(replay.ReplayError, "non-label"):
            self.finalize()
        self.assertFalse(self.output.exists())

    def test_invalid_reviewer_and_ledger_identity_rejected(self):
        for field, value in (("verdict", "FAIL"), ("response_id", "resp_wrong")):
            with self.subTest(field=field):
                copy = deepcopy(self.trace)
                copy["semantic_review"][field] = value
                with self.assertRaises(replay.ReplayError):
                    replay._verify_responses(copy, 0, {})

    def test_newly_detected_source_error_blocks_publication(self):
        self.trace["tool_events"][0]["result"]["sha256"] = "forged"
        self.save_trace()
        with self.assertRaisesRegex(replay.ReplayError, "source audit failed"):
            self.finalize()
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
