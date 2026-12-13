"""Retrieval regressions against the supplied campaign evidence."""

import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


CODE_DIR = Path(__file__).resolve().parents[1]
DATASET = CODE_DIR.parent / "dataset"
sys.path.insert(0, str(CODE_DIR))

from evidence import EvidenceStore, load_requests


class EvidenceStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scored = load_requests(DATASET / "marketing_requests.csv")
        cls.samples = load_requests(DATASET / "sample_marketing_requests.csv")
        cls.requests = {row["case_id"]: row for row in cls.scored + cls.samples}
        cls.store = EvidenceStore(DATASET)

    def test_csv_preserves_values_and_case_coverage(self):
        self.assertEqual(len(self.scored), 500)
        self.assertEqual(len(self.samples), 37)
        self.assertEqual(len(self.requests), 537)
        self.assertEqual(self.requests["case_01"]["budget_usd"], "180.0")
        self.assertEqual(self.requests["case_01"]["outcome_value_usd"], "")
        self.assertTrue(all(isinstance(value, str) for row in self.requests.values() for value in row.values()))

    def test_case_scope_and_cutoff_in_every_bundle(self):
        for request in self.requests.values():
            with self.subTest(case_id=request["case_id"]):
                bundle = self.store.bundle(request)
                scopes = {row["scope_id"] for row in bundle["scopes"]}
                ads = {row["ad_id"] for row in bundle["ads"]}
                deliveries = {row["delivery_id"] for row in bundle["deliveries"]}
                self.assertTrue(scopes)
                self.assertTrue(all(row["case_id"] == request["case_id"] for row in bundle["scopes"]))
                self.assertTrue(all(
                    row["campaign_id"] == request["campaign_id"] and row["ad_source"] == "campaign"
                    for row in bundle["ads"]
                ))
                for row in bundle["deliveries"]:
                    self.assertIn(row["scope_id"], scopes)
                    self.assertIn(row["ad_id"], ads)
                    self.assertLessEqual(row["delivery_date"], request["as_of"])
                for table in ("outcomes", "secondary", "comparisons", "segments"):
                    for row in bundle[table]:
                        self.assertIn(row["delivery_id"], deliveries)
                        self.assertLessEqual(row["reported_on"], request["as_of"])
                for row in bundle["limits"]:
                    self.assertIn(row["scope_id"], scopes)
                    self.assertIn(row["ad_id"], ads)
                    self.assertLessEqual(row["reported_on"], request["as_of"])
                    self.assertLessEqual(row["effective_on"], request["as_of"])

    def test_pending_and_confirmed_zero_are_different_snapshots(self):
        request = self.requests["case_01"]
        cutoff = self.store.bundle(request)
        self.assertIsNone(cutoff["source_registry"]["secondary-report_04"]["record"]["numerator"])
        self.assertNotIn("secondary-report_05", cutoff["source_registry"])
        self.assertIn({
            "table": "secondary",
            "source_id": "secondary-report_05",
            "reason": "reported_on_after_cutoff",
        }, cutoff["retrieval_audit"]["excluded_records"])

        settled = self.store.bundle({**request, "as_of": "2026-06-08"})
        snapshots = [row for row in settled["secondary"] if row["delivery_id"] == "delivery_04"]
        self.assertEqual({row["report_id"]: row["numerator"] for row in snapshots}, {
            "secondary-report_04": None,
            "secondary-report_05": 0,
        })

    def test_all_cutoff_visible_outcome_revisions_are_retained(self):
        bundle = self.store.bundle(self.requests["case_43"])
        revisions = [row for row in bundle["outcomes"] if row["delivery_id"] == "delivery_820" and row["stage"] == "outcome"]
        self.assertEqual({row["report_id"]: row["count"] for row in revisions}, {
            "outcome-report_1642": None,
            "outcome-report_1643": 20,
        })
        self.assertIn("reconciliation", bundle["source_registry"]["outcome-report_1643"]["record"]["measurement_definition"])

    def test_limit_needs_publication_and_effective_date(self):
        for case_id, blocked_id, reason, retained_id in (
            ("case_50", "ad-limit_11", "reported_on_after_cutoff", "ad-limit_10"),
            ("case_62", "ad-limit_139", "effective_on_after_cutoff", "ad-limit_138"),
        ):
            with self.subTest(case_id=case_id):
                bundle = self.store.bundle(self.requests[case_id])
                self.assertIn(retained_id, bundle["source_registry"])
                self.assertNotIn(blocked_id, bundle["source_registry"])
                self.assertIn({
                    "table": "limits", "source_id": blocked_id, "reason": reason,
                }, bundle["retrieval_audit"]["excluded_records"])

    def test_future_delivery_blocks_child_evidence(self):
        request = {**self.requests["case_01"], "as_of": "2026-01-01"}
        bundle = self.store.bundle(request)
        for table in ("deliveries", "outcomes", "secondary", "comparisons", "segments"):
            self.assertEqual(bundle[table], [])
        self.assertEqual(bundle["retrieval_audit"]["tables"]["deliveries"]["excluded"], 4)
        self.assertNotIn("delivery_01", bundle["source_registry"])

    def test_peers_are_explicit_and_campaign_scoped(self):
        request = self.requests["case_33"]
        self.assertNotIn("ad_91", self.store.bundle(request)["source_registry"])
        bundle = self.store.bundle(request, include_peer=True)
        peer_ads = {row["ad_id"] for row in bundle["ads"] if row["ad_source"] == "peer"}
        peer_scopes = {row["scope_id"] for row in bundle["scopes"] if row["case_id"] is None}
        self.assertIn("ad_91", peer_ads)
        self.assertTrue(peer_scopes)
        self.assertTrue(all(row["campaign_id"] == request["campaign_id"] for row in bundle["ads"]))
        for row in bundle["deliveries"]:
            self.assertEqual(row["ad_id"] in peer_ads, row["scope_id"] in peer_scopes)

    def test_registry_tracks_comparison_arms_and_original_assets(self):
        bundle = self.store.bundle(self.requests["case_01"])
        registry = bundle["source_registry"]
        brief = bundle["brief"]
        self.assertEqual(registry["case_01"], {"kind": "request", "record": self.requests["case_01"]})
        self.assertEqual(registry["campaign_03"], {"kind": "brief", "record": brief})
        self.assertEqual(brief["path"], "campaign_briefs/starbucks.md")
        self.assertEqual(brief["sha256"], hashlib.sha256((DATASET / brief["path"]).read_bytes()).hexdigest())
        self.assertEqual(registry["ab-test_01"]["kind"], "comparison")
        arms = registry["ab-test_01"]["record"]
        self.assertEqual({(row["arm_id"], row["delivery_id"]) for row in arms}, {
            ("arm_01", "delivery_01"), ("arm_02", "delivery_02"),
        })
        self.assertEqual(registry["ad_13"]["kind"], "ad")
        carousel = self.store.bundle(self.requests["case_08"])["source_registry"]["ad_36"]["record"]
        paths = carousel["media_path"].splitlines()
        self.assertEqual(len(paths), 8)
        self.assertTrue(all((DATASET / path).is_file() for path in paths))
        json.dumps(bundle, allow_nan=False)

    def test_same_scope_ad_deliveries_stay_distinct(self):
        bundle = self.store.bundle(self.requests["case_639"])
        rows = [row for row in bundle["deliveries"] if row["scope_id"] == "scope_1455" and row["ad_id"] == "ad_188"]
        self.assertEqual({row["delivery_id"] for row in rows}, {"delivery_2473", "delivery_2475"})
        self.assertEqual(len({row["delivery_date"] for row in rows}), 1)

    def test_tools_preserve_case_and_store_state(self):
        request = self.requests["case_33"]
        with self.assertRaisesRegex(ValueError, "Unsupported arguments"):
            self.store.tool("get_performance", {"case_id": "case_01"}, request)
        with self.assertRaisesRegex(ValueError, "outside the visible case"):
            self.store.tool("get_creative_metadata", {"ad_id": "ad_91"}, request)
        with self.assertRaisesRegex(ValueError, "Unknown evidence tool"):
            self.store.tool("run_sql", {}, request)
        peers = self.store.tool("get_peer_evidence", {}, request)
        self.assertTrue(all(ad["ad_source"] == "peer" for ad in peers["ads"]))
        self.assertTrue(all(scope["case_id"] is None for scope in peers["scopes"]))
        media = self.store.tool("get_creative_metadata", {"ad_id": "ad_85"}, request)
        [ad] = media["ads"]
        original_copy = ad["ad_copy"]
        ad["ad_copy"] = "changed by caller"
        fresh = self.store.tool("get_creative_metadata", {"ad_id": "ad_85"}, request)
        self.assertEqual(fresh["ads"][0]["ad_copy"], original_copy)

    def test_sqlite_access_is_read_only_and_data_stays_unchanged(self):
        from sqlite3 import connect

        paths = list(DATASET.glob("*.sqlite"))
        initial_state = {path: hashlib.sha256(path.read_bytes()).digest() for path in paths}
        initial_names = {path.name for path in DATASET.iterdir()}
        with patch("evidence.sqlite3.connect", wraps=connect) as sqlite_connect:
            EvidenceStore(DATASET).bundle(self.requests["case_01"], include_peer=True)
        self.assertEqual(sqlite_connect.call_count, 8)
        for call in sqlite_connect.call_args_list:
            self.assertTrue(call.kwargs["uri"])
            self.assertTrue(call.args[0].endswith("?mode=ro&immutable=1"))
        self.assertEqual({path.name for path in DATASET.iterdir()}, initial_names)
        self.assertEqual({path: hashlib.sha256(path.read_bytes()).digest() for path in paths}, initial_state)


if __name__ == "__main__":
    unittest.main()
