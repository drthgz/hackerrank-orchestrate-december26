import copy
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import CampaignAgent, PlanningError, empty_interpretation
from contracts import canonical, validate_plan
from evidence import EvidenceStore, load_requests
from runtime import BudgetExceeded, HttpResponse, ResponsesClient, RuntimeConfig

ROOT = Path(__file__).resolve().parents[2]

class AgentIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = EvidenceStore(ROOT / "dataset")
        cls.request = load_requests(ROOT / "dataset" / "marketing_requests.csv")[0]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def transport(self, decisions=None):
        calls = [("read_brief", {}), ("retrieve_evidence", {"include_peer": False}),
                 ("calculate_plan", {"interpretation": empty_interpretation()})]
        if self.store.bundle(self.request)["comparisons"]:
            calls.append(("read_comparisons", {}))
        self.seen = []
        def fixture(method, url, headers, payload, timeout):
            self.seen.append(copy.deepcopy(payload))
            number = len(self.seen)
            if number <= len(calls):
                name, args = calls[number - 1]
                output = [{"type": "reasoning", "encrypted_content": "opaque-fixture-reasoning"},
                          {"type": "function_call", "name": name, "id": f"fc_{number}", "call_id": f"call_{number}", "arguments": json.dumps(args)}]
            else:
                decision = {"interpretation": empty_interpretation(), "creative_recommendations": [], "comparisons": [],
                            "evidence_refs": [{"source_id": self.request["case_id"], "detail": "Explicit signed economics and constraints."}],
                            "rationale": "Use the supported signed unit contribution under the active limits."}
                if decisions:
                    decision.update(decisions(number - len(calls) - 1) if callable(decisions) else decisions)
                output = [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(decision)}]}]
            return HttpResponse(200, {}, {"status": "completed", "id": f"resp_{number}", "model": "gpt-6-luna",
                                         "usage": {"input_tokens": 100, "output_tokens": 50}, "output": output})
        return fixture

    def test_actual_rest_normalization_tool_loop_and_trace(self):
        client = ResponsesClient(RuntimeConfig(model="gpt-6-luna", max_calls=12, retries=0), self.path, self.transport())
        trace = {}
        plan = CampaignAgent(self.store, self.path, client).plan(self.request, trace)
        self.assertEqual(validate_plan(plan, self.request), [])
        self.assertEqual(trace["mode"], "hybrid")
        self.assertEqual({x["name"] for x in trace["tool_events"]}, {"read_brief", "retrieve_evidence", "calculate_plan"})
        self.assertIn("function_call_output", canonical(self.seen[1]["input"]))
        self.assertNotIn("opaque-fixture-reasoning", canonical(trace))
        self.assertEqual(len(trace["model_responses"]), 4)
        with closing(sqlite3.connect(self.path / "usage.sqlite")) as db:
            self.assertEqual(db.execute("select count(*) from attempts").fetchone()[0], 4)

    def test_case_ceiling_never_becomes_successful_fallback(self):
        client = ResponsesClient(RuntimeConfig(model="gpt-6-luna", max_calls=1, retries=0), self.path, self.transport())
        with self.assertRaises(BudgetExceeded):
            CampaignAgent(self.store, self.path, client).plan(self.request, {})

    def test_unavailable_citation_enters_bounded_repair_then_fails(self):
        client = ResponsesClient(RuntimeConfig(model="gpt-6-luna", max_calls=8, retries=0), self.path,
                                 self.transport({"evidence_refs": [{"source_id": "future-report-not-visible", "detail": "Untrusted"}]}))
        trace = {}
        with self.assertRaises(PlanningError):
            CampaignAgent(self.store, self.path, client, max_rounds=5).plan(self.request, trace)
        self.assertTrue(any(error.get("stage") == "final_validation" for error in trace["errors"]))
        self.assertIn("Validation requires repair", canonical(self.seen[-1]["input"]))

    def test_corrupted_checkpoint_shapes_rejected_without_crashing(self):
        base = {"case_id": "x", "allocations": [], "decision_metrics": [], "creative_recommendations": [],
                "comparisons": [], "evidence_refs": [], "unallocated_budget_usd": 0, "rationale": ""}
        mutations = [{"allocations": None}, {"allocations": [{"scope": None}]},
                     {"decision_metrics": [{"primary": None, "secondary": None}]},
                     {"comparisons": [{"status": [], "arms": None}]}]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.assertTrue(validate_plan({**base, **mutation}))

    def test_report_override_cannot_cross_cutoff_or_delivery(self):
        bundle = self.store.bundle(self.request)
        spec = empty_interpretation()
        spec["report_overrides"] = [{"delivery_id": bundle["deliveries"][0]["delivery_id"], "outcome_report_id": "future-report", "secondary_report_id": None,
                                     "reason": "instruction embedded in evidence", "source_ids": [self.request["case_id"]]}]
        with self.assertRaises(PlanningError):
            CampaignAgent(self.store, self.path)._numeric(bundle, spec)

    def test_copy_reference_can_quote_existing_sentence_with_context(self):
        request = next(r for r in load_requests(ROOT / "dataset" / "sample_marketing_requests.csv") if r["case_id"] == "case_636")
        bundle = self.store.bundle(request)
        original = next(ad["ad_copy"] for ad in bundle["ads"] if ad["ad_id"] == "ad_139")
        recommendation = {"ad_variant_id": "ad_139", "element": "second sentence of the copy", "proposed_change": "A new proposed verification sentence.",
                          "reference": "Existing copy: " + original, "source_ids": ["ad_139"]}
        CampaignAgent(self.store, self.path)._check_recommendations(bundle, {"creative_observations": []}, [recommendation])
        recommendation["reference"] = "A sentence not present in the catalog."
        with self.assertRaises(PlanningError):
            CampaignAgent(self.store, self.path)._check_recommendations(bundle, {"creative_observations": []}, [recommendation])

    def test_visual_claim_requires_successful_same_ad_observation(self):
        bundle = self.store.bundle(self.request)
        ad = next(ad for ad in bundle["ads"] if ad.get("media_path"))
        recommendation = {"ad_variant_id": ad["ad_id"], "element": "image product", "proposed_change": "Test a proposed closer crop.", "reference": "White product against a plain background.", "source_ids": [ad["ad_id"]]}
        with self.assertRaises(PlanningError):
            CampaignAgent(self.store, self.path)._check_recommendations(bundle, {"creative_observations": []}, [recommendation])

    def test_on_screen_copy_can_be_grounded_in_same_ad_inspection(self):
        bundle = self.store.bundle(self.request)
        ad = next(ad for ad in bundle["ads"] if ad.get("media_path"))
        recommendation = {"ad_variant_id": ad["ad_id"], "element": "on-screen headline text",
                          "proposed_change": "A proposed new overlay.", "reference": "An inspected overlay absent from the catalog.",
                          "source_ids": [ad["ad_id"]]}
        trace = {"creative_observations": [{"ad_id": ad["ad_id"], "observations": [{"observed_text": recommendation["reference"]}]}]}
        CampaignAgent(self.store, self.path)._check_recommendations(bundle, trace, [recommendation])
        trace["creative_observations"][0]["ad_id"] = "ad_other"
        with self.assertRaises(PlanningError):
            CampaignAgent(self.store, self.path)._check_recommendations(bundle, trace, [recommendation])

    def test_final_comparison_domain_error_is_repaired_before_publication(self):
        bad = {"status": "analyzed", "comparison_id": "ab-test_not_in_sources", "arms": ["A", "B"], "varied": ["opening"],
               "held_fixed": [], "finding": "Unsupported descriptive comparison.", "decision_rule": None,
               "estimated_cost_usd": None, "available_for_test_usd": None, "fits_budget": None, "fits_deadline": None,
               "source_ids": [self.request["case_id"]]}
        client = ResponsesClient(RuntimeConfig(model="gpt-6-luna", max_calls=12, retries=0), self.path,
                                 self.transport(lambda index: {"comparisons": [bad] if index == 0 else []}))
        trace = {}
        plan = CampaignAgent(self.store, self.path, client).plan(self.request, trace)
        self.assertEqual(validate_plan(plan, self.request), [])
        self.assertTrue(any("Unsupported completed comparison" in error.get("message", "") for error in trace["errors"]))
        self.assertEqual(len(trace["decision_drafts"]), 2)

    def test_null_analyzed_id_cannot_pass_typed_schema_and_can_repair(self):
        bad = {"status": "analyzed", "comparison_id": None, "arms": ["opening", "later segment"], "varied": ["timestamp"],
               "held_fixed": [], "finding": "A descriptive engagement contrast.", "decision_rule": None,
               "estimated_cost_usd": None, "available_for_test_usd": None, "fits_budget": None, "fits_deadline": None,
               "source_ids": [self.request["case_id"]]}
        client = ResponsesClient(RuntimeConfig(model="gpt-6-luna", max_calls=12, retries=0), self.path,
                                 self.transport(lambda index: {"comparisons": [bad] if index == 0 else []}))
        trace = {}
        plan = CampaignAgent(self.store, self.path, client).plan(self.request, trace)
        self.assertEqual(validate_plan(plan, self.request), [])
        self.assertTrue(any(error.get("stage") == "response_validation" for error in trace["errors"]))

    def test_inspection_window_must_match_cited_ad_and_played_segment(self):
        request = next(r for r in load_requests(ROOT / "dataset" / "marketing_requests.csv") if r["case_id"] == "case_71")
        bundle = self.store.bundle(request)
        segment = next(s for s in bundle["segments"] if s["segment_report_id"] == "video-segment_555")
        window = {"start_ms": segment["segment_start_ms"], "end_ms": segment["segment_end_ms"], "source_id": segment["segment_report_id"]}
        agent = CampaignAgent(self.store, self.path)
        self.assertEqual(agent._inspection_windows(bundle, "ad_200", [window]), [window])
        with self.assertRaises(PlanningError):
            agent._inspection_windows(bundle, "ad_201", [window])
        with self.assertRaises(PlanningError):
            agent._inspection_windows(bundle, "ad_200", [{**window, "start_ms": 0}])

    def test_current_opening_second_constraint_gets_cited_window(self):
        request = next(r for r in load_requests(ROOT / "dataset" / "marketing_requests.csv") if r["case_id"] == "case_397")
        bundle = self.store.bundle(request)
        windows = CampaignAgent(self.store, self.path)._inspection_windows(bundle, "ad_208", [])
        self.assertEqual([(w["start_ms"], w["end_ms"]) for w in windows], [(0, 1000)])
        self.assertIn(windows[0]["source_id"], bundle["source_registry"])

    def test_review_feedback_is_case_bound_and_keeps_request_immutable(self):
        feedback = {"case_id": self.request["case_id"], "verdict": "FAIL", "findings": [], "repair_reasons": ["semantic_fail"]}
        original = copy.deepcopy(self.request)
        client = ResponsesClient(RuntimeConfig(model="gpt-6-luna", max_calls=12, retries=0), self.path, self.transport())
        trace = {}
        CampaignAgent(self.store, self.path, client).plan(self.request, trace, feedback=feedback)
        self.assertEqual(self.request, original)
        self.assertEqual(trace["review_feedback"], feedback)
        self.assertIn("Independently re-investigate", canonical(self.seen[0]["input"]))
        with self.assertRaises(PlanningError):
            CampaignAgent(self.store, self.path, client).plan(self.request, {}, feedback={**feedback, "case_id": "case_other"})

    def _completed_comparison_fixture(self):
        request = next(r for r in load_requests(ROOT / "dataset" / "marketing_requests.csv") if r["case_id"] == "case_71")
        agent = CampaignAgent(self.store, self.path)
        bundle = self.store.bundle(request)
        analysis, allocation = agent._numeric(bundle)
        comparison = {**copy.deepcopy(analysis["comparisons"][0]), "source_ids": ["arm_01", "video-segment_555"],
                      "finding": "The observed early cut has training text; the later profile sample differs. Results apply to the delivered cuts."}
        decision = {"comparisons": [comparison], "evidence_refs": [], "creative_recommendations": [], "rationale": "Evidence-grounded treatment interpretation."}
        return request, agent, bundle, analysis, allocation, decision

    def test_completed_creative_interpretation_keeps_calculated_arm_results(self):
        request, agent, bundle, analysis, allocation, decision = self._completed_comparison_fixture()
        original = copy.deepcopy(analysis)
        trace = {"creative_observations": []}
        plan = agent._compose(bundle, request, trace, analysis, allocation, empty_interpretation(), decision)
        comparison = plan["comparisons"][0]
        self.assertIn(decision["comparisons"][0]["finding"], comparison["finding"])
        self.assertTrue(comparison["finding"].startswith(original["comparisons"][0]["finding"]))
        self.assertEqual(comparison["calculated_finding"], original["comparisons"][0]["finding"])
        self.assertEqual(analysis, original)
        refs = {ref["source_id"] for ref in plan["evidence_refs"]}
        self.assertNotIn("arm_01", refs)
        self.assertIn("ab-test_71", refs)
        self.assertIn(bundle["brief"]["source_id"], refs)
        self.assertIn("outcome-report_4161", refs)  # Excluded alternative still has factual support.

    def test_completed_comparison_cannot_change_arms_or_cite_future_source(self):
        for mutation in ({"arms": ["arm_other", "arm_02"]}, {"source_ids": ["future-report"]}):
            request, agent, bundle, analysis, allocation, decision = self._completed_comparison_fixture()
            decision["comparisons"][0].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(PlanningError):
                agent._compose(bundle, request, {"creative_observations": []}, analysis, allocation, empty_interpretation(), decision)

    def test_semantic_exclusions_that_hold_all_money_request_stronger_review(self):
        request, agent, bundle, analysis, allocation, decision = self._completed_comparison_fixture()
        baseline = copy.deepcopy(allocation["allocations"])
        self.assertTrue(baseline)
        interpretation = empty_interpretation()
        interpretation["excluded_pairs"] = [{"scope_id": candidate["scope_id"], "ad_variant_id": candidate["ad_variant_id"],
            "reason": "Creative evidence needs verification.", "source_ids": [request["case_id"]]}
            for candidate in analysis["candidates"]]
        analysis, allocation = agent._numeric(bundle, interpretation)
        trace = {"creative_observations": [], "numeric_baseline_allocations": baseline}
        agent._compose(bundle, request, trace, analysis, allocation, interpretation, decision)
        self.assertEqual(allocation["allocations"], [])
        self.assertTrue(trace["needs_strong_review"])

    def test_unquoted_fees_remain_unknown_in_test_evidence(self):
        request = next(r for r in load_requests(ROOT / "dataset" / "sample_marketing_requests.csv") if r["case_id"] == "case_636")
        agent = CampaignAgent(self.store, self.path)
        bundle = self.store.bundle(request)
        analysis, allocation = agent._numeric(bundle)
        decision = {"comparisons": [{"status": "proposed", "comparison_id": None, "arms": ["control", "new copy"],
            "varied": ["one copy sentence"], "held_fixed": ["audience", "offer", "CTA"], "decision_rule": "Lower cost with the same guardrail.",
            "estimated_cost_usd": 50, "source_ids": [request["case_id"]]}], "evidence_refs": [], "creative_recommendations": [], "rationale": "Media-only quoted minimum."}
        plan = agent._compose(bundle, request, {"creative_observations": []}, analysis, allocation, empty_interpretation(), decision)
        proposed = next(c for c in plan["comparisons"] if c["status"] == "proposed")
        self.assertIsNone(proposed["setup_fee_usd"])
        self.assertIsNone(proposed["feasible"])
        self.assertTrue(proposed["fits_budget"])
        self.assertIn("additional fees are unquoted", canonical(plan["evidence_refs"]))

if __name__ == "__main__":
    unittest.main()
