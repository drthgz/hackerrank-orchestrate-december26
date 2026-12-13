"""Offline adversarial tests. Fixtures come from worked examples or altered in-memory copies."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

CODE_DIR = Path(__file__).resolve().parents[1]
DS = CODE_DIR.parent / "dataset"
sys.path.insert(0, str(CODE_DIR))
from evaluation.main import COLUMNS, compact, compare_samples, evaluate, evaluate_run, parse_output, read_requests, strict_json
from evaluation.sources import Archive, Snapshot
from evaluation.audit import (Verdict, audit_case, matches_copy, quoted_test_terms, reconstruct, signed_timing,
                              verify_comparisons, verify_decision, verify_observations, verify_portfolio)


def mock_trace(src, plan):
    serialized = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return deepcopy({
        "case_id": src.request["case_id"], "as_of": src.request["as_of"], "request": src.request,
        "mode": "baseline", "brief": src.brief, "selected_reports": src.selected,
        "retrieved_sources": sorted(src.records), "retrieval_audit": {"as_of": src.request["as_of"]},
        "tool_events": [{"name": name, "arguments": {}, "result": {"case_id": src.request["case_id"]}}
                        for name in ("read_brief", "retrieve_evidence", "calculate_plan")],
        "plan": plan, "plan_digest": sha256(serialized.encode()).hexdigest(),
    })


class AuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Archive(DS)
        samples = read_requests(DS / "sample_marketing_requests.csv")
        cls.requests = {r["case_id"]: r for r in samples + read_requests(DS / "marketing_requests.csv")}
        cls.worked, _ = parse_output(DS / "sample_output.csv", samples, reference=True)

    def source(self, cid):
        return Snapshot(self.archive, self.requests[cid])

    def check(self, cid, change=None, corrupt=None, simple=False):
        src = self.source(cid)
        if simple:
            src.request = {**src.request, "question": "Which creative earns the next available dollars?"}
        plan = deepcopy(self.worked[cid])
        if change:
            change(plan)
        trace = mock_trace(src, plan)
        if corrupt:
            corrupt(trace)
        v = Verdict(cid)
        audit_case(v, src, plan, trace)
        return v.result()

    def test_worked_regression_is_numeric(self):
        rows = compare_samples(DS, DS / "sample_output.csv")
        self.assertEqual(Counter(x["split"] for x in rows), {"development": 27, "locked": 10})
        self.assertEqual(sum(x["metrics_matched"] for x in rows), 270)
        self.assertEqual(sum(x["allocation_match"] for x in rows), 37)
        self.assertEqual(sum(x["comparisons_match"] for x in rows), 37)
        for cid in self.worked:
            with self.subTest(case=cid):
                result = self.check(cid)
                self.assertEqual(result["verdict"], "REVIEW", result)
                self.assertIn("Request-specific tradeoffs and rationale require review", result["unchecked"])

    def test_simple_baseline_and_dominated_allocation(self):
        self.assertEqual(self.check("case_05", simple=True)["verdict"], "PASS")
        def underuse(plan):
            plan["allocations"][0]["allocation_usd"] -= 3
            plan["unallocated_budget_usd"] += 3
        self.assertIn("better use", str(self.check("case_05", underuse, simple=True)["findings"]["decision"]))

    def test_settlement_hold_requires_cited_same_window_conflict(self):
        original = self.source("case_619")
        hold = dict(allocations=[], unallocated_budget_usd=160,
                    rationale="Hold until comparison-window orders settle after the booking deadline.")

        def audit(src, plan=hold, omit=None):
            facts = {p: reconstruct(src, p) for p in src.by_pair}
            v = Verdict("fixture")
            verify_decision(v, src, plan, facts, set(src.records) - {omit}, set(facts), False, True)
            return v.result()

        result = audit(original)
        self.assertEqual(result["verdict"], "REVIEW", result)
        self.assertIn("comparison-window settlement", str(result["unchecked"]))
        for source in ("outcome-report_2737", "campaign_18"):
            self.assertIn("better use", str(audit(original, omit=source)["findings"]["decision"]))
        for mutation in ("brief", "date", "deadline", "count", "reason"):
            with self.subTest(mutation=mutation):
                src, plan = deepcopy(original), deepcopy(hold)
                if mutation == "brief":
                    src.brief["text"] = "Decision deadline within four days."
                elif mutation == "date":
                    src.deliveries["delivery_1300"]["delivery_date"] = "2026-06-19"
                elif mutation == "deadline":
                    src.request["decision_deadline"] = "2026-07-06"
                elif mutation == "count":
                    src.selected["delivery_1300"]["outcome"]["count"] = 0
                else:
                    plan["rationale"] = "Hold all funds."
                self.assertIn("better use", str(audit(src, plan)["findings"]["decision"]))

        wrong_cash = dict(hold, unallocated_budget_usd=159)
        self.assertIn("reconcile", str(audit(original, wrong_cash)["findings"]["decision"]))
        for ad, amount, error in [("ad_81", 80, "lacks qualifying"), ("ad_82", 81, "ad cap"),
                                  ("ad_82", 40, "better use")]:
            allocation = dict(scope={"scope_id": "scope_647"}, ad_variant_id=ad, allocation_usd=amount)
            plan = dict(hold, allocations=[allocation], unallocated_budget_usd=160-amount)
            self.assertIn(error, str(audit(original, plan)["findings"]["decision"]))

    def test_metric_mutations(self):
        def corrupt(p):
            p["decision_metrics"][0]["primary"]["value"] = 7
            p["decision_metrics"][0]["secondary"]["value"] = 0.12
            pending = next(m["secondary"] for m in p["decision_metrics"] if m["secondary"]["status"] == "pending")
            pending.update(value=0, status="confirmed", meets_limit=True)
        self.assertEqual(len(self.check("case_01", corrupt)["findings"]["reasoning"]), 3)
        def wrong_denominator(p):
            p["decision_metrics"][0]["secondary"]["denominator"] += 1
        self.assertIn("denominator", str(self.check("case_636", wrong_denominator)["findings"]))

    def test_budget_and_eligibility_mutations(self):
        def overrun(p):
            p["allocations"][0]["allocation_usd"] += 1
        failures = self.check("case_01", overrun)["findings"]["decision"]
        self.assertIn("ad cap", str(failures))
        self.assertIn("reconcile", str(failures))
        def duplicate(p):
            p["allocations"].append(p["allocations"][0].copy())
        self.assertIn("duplicate", str(self.check("case_16", duplicate)["findings"]))
        def peer(p):
            p["allocations"][0].update(ad_variant_id="ad_91", scope={"scope_id": "scope_273"})
        self.assertIn("unauthorized", str(self.check("case_33", peer)["findings"]))
        def zero_cap(p):
            p["allocations"][0]["ad_variant_id"] = "ad_75"
        self.assertIn("ad cap", str(self.check("case_35", zero_cap)["findings"]))

    def test_future_citation_and_report_substitution(self):
        def leak(p):
            p["evidence_refs"].append({"source_id": "secondary-report_05", "detail": "future data"})
        self.assertIn("future", str(self.check("case_01", leak)["findings"]["evidence"]))
        def alter(t):
            t["selected_reports"]["delivery_01"]["outcome"]["count"] = 99999
        self.assertIn("altered", str(self.check("case_01", corrupt=alter)["findings"]["evidence"]))

    def test_trace_integrity(self):
        for corrupt, expected in [
            (lambda t: t.update(plan_digest="stale"), "digest"),
            (lambda t: t["brief"].update(sha256="stale"), "brief"),
            (lambda t: t["retrieved_sources"].remove("scope_110"), "retrieval"),
            (lambda t: t.update(tool_events=[]), "trajectory"),
            (lambda t: t["tool_events"][0]["arguments"].update(case_id="case_02"), "Tool case_id"),
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, str(self.check("case_01", corrupt=corrupt)["findings"]))
        def swap_source(t):
            t["tool_events"][1]["result"] = {"deliveries": [{"delivery_id": "delivery_01", "spend_usd": 200}]}
        self.assertIn("Wrong source record", str(self.check("case_01", corrupt=swap_source)["findings"]))
        flagged = self.check("case_05", corrupt=lambda t: t.update(review_required=["material ambiguity"]), simple=True)
        self.assertEqual(flagged["verdict"], "REVIEW")

    def test_completed_and_proposed_test_mutations(self):
        def drop(p):
            p["comparisons"][0]["arms"].pop()
        self.assertIn("arm mismatch", str(self.check("case_32", drop)["findings"]))
        def undercount(p):
            p["comparisons"][0].update(estimated_cost_usd=25, fits_budget=True)
        self.assertIn("two arms", str(self.check("case_637", undercount)["findings"]))
        def wrong_balance(p):
            p["comparisons"][0]["available_for_test_usd"] -= 50
        self.assertIn("rollout remainder", str(self.check("case_636", wrong_balance)["findings"]))
        src = self.source("case_153")
        test = deepcopy(self.worked["case_636"]["comparisons"][0])
        test.update(estimated_cost_usd=48, available_for_test_usd=55, fits_budget=True)
        v = Verdict("fixture")
        verify_comparisons(v, src, {"comparisons": [test], "unallocated_budget_usd": 55}, set())
        self.assertIn("setup fee", str(v.findings))

    def test_completed_readout_recomputed_from_source(self):
        def alter(plan):
            plan["comparisons"][0]["finding"] = (
                "arm_01 ad_13 (delivery_01) spent $72 for 120 qualifying, cost_per_outcome 6 USD. "
                "seven_day_uninstall_rate 3/25 = 12% (pass against <= 10%). "
                "arm_02 ad_12 (delivery_02) spent $72 for 8 qualifying, cost_per_outcome 9 USD. "
                "seven_day_uninstall_rate 1/25 = 4% (pass against <= 10%).")
        issues = self.check("case_01", alter)["findings"]["reasoning"]
        self.assertEqual(issues, ["arm_01 spend or outcomes mismatch", "arm_01 secondary readout mismatch"])

    def test_completed_readout_and_separate_context(self):
        readout = ("arm_01 ad_13 (delivery_01) spent $72 for 12 qualifying, cost_per_outcome 6 USD. "
                   "seven_day_uninstall_rate 3/25 = 12% (fail against <= 10%). "
                   "arm_02 ad_12 (delivery_02) spent $72 for 8 qualifying, cost_per_outcome 9 USD. "
                   "seven_day_uninstall_rate 1/25 = 4% (pass against <= 10%). "
                   "This comparison does not include the Seattle cohort in delivery_03.")
        def change(text):
            return lambda plan: plan["comparisons"][0].update(finding=text)
        self.assertEqual(self.check("case_01", change(readout))["verdict"], "REVIEW")
        for replacement in ("delivery_01", "delivery_03"):
            with self.subTest(delivery=replacement):
                altered = self.check("case_01", change(readout.replace("delivery_02", replacement)))
                self.assertIn("Wrong arm assignment", str(altered["findings"]))

    def test_calculated_readout_boundary_and_complete_assignments(self):
        first = ("arm_01 ad_13 (delivery_01) spent $72 for 12 qualifying, cost_per_outcome 6 USD. "
                 "seven_day_uninstall_rate 3/25 = 12% (fail against <= 10%).")
        second = ("arm_02 ad_12 (delivery_02) spent $72 for 8 qualifying, cost_per_outcome 9 USD. "
                  "seven_day_uninstall_rate 1/25 = 4% (pass against <= 10%).")
        readout = first + " " + second
        def check(prefix, published):
            def change(plan):
                plan["comparisons"][0].update(calculated_finding=prefix, finding=published)
            return self.check("case_01", change)

        for interpretation in ("One line.\nNext line.", readout):
            result = check(readout, readout + " Interpretation: " + interpretation)
            self.assertEqual(result["verdict"], "REVIEW")
            self.assertIn("arm assignments, spend, qualifying outcomes and review rates", result["tested"])
        for prefix, published in [
                (None, readout), ("", " Interpretation: " + readout), (first, readout),
                (readout, readout + " Interpretation:  "), (readout, readout + "\nInterpretation: text"),
                (readout, readout.replace("12 qualifying", "120 qualifying") + " Interpretation: text")]:
            with self.subTest(prefix=prefix, published=published):
                self.assertIn("boundary mismatch", str(check(prefix, published)["findings"]["reasoning"]))
        for prefix in ("Summary", first, first + " " + first, readout.replace("$72", "$73")):
            with self.subTest(prefix=prefix):
                self.assertEqual(check(prefix, prefix + " Interpretation: " + readout)["verdict"], "FAIL")

    def test_separate_refill_readout_checks_assignment_label_and_arithmetic(self):
        src = self.source("case_596")
        text = ("arm_01 ad_41 (delivery_577) spent $582.48 for 80 qualifying, cost_per_outcome 7.28 USD. "
                "eligible_fold8_return_rate 48/552 = 8.7% (pass against <= 10%). "
                "arm_02 ad_156 (delivery_578) spent $349.44 for 40 qualifying, cost_per_outcome 8.74 USD. "
                "eligible_fold8_return_rate 48/600 = 8% (pass against <= 10%). "
                "ad_156 (delivery_579) spent $233.04 for 128 reported outcomes within this delivery only, "
                "cost_per_outcome 1.82 USD. eligible_fold8_return_rate 32/336 = 9.52% (pass against <= 10%).")

        def audit(readout):
            comp = dict(comparison_id="ab-test_596", status="analyzed", arms=["arm_01", "arm_02"],
                        varied=["caption"], held_fixed=["offer"], calculated_finding=readout,
                        finding=readout + " Interpretation: Keep the refill separate.")
            v = Verdict("fixture")
            verify_comparisons(v, src, dict(comparisons=[comp]), {"ab-test_596"})
            return v.result()

        self.assertEqual(audit(text)["verdict"], "REVIEW")
        for old, new, error in [("128 reported", "129 reported", "spend or outcomes"),
                                ("reported outcomes within this delivery only", "qualifying", "outcome label"),
                                ("$233.04", "$233.05", "spend or outcomes"),
                                ("1.82 USD", "1.88 USD", "primary readout"),
                                ("32/336", "32/335", "secondary readout"),
                                ("arm_02 ad_156", "arm_01 ad_156", "Wrong arm assignment")]:
            with self.subTest(mutation=new):
                result = audit(text.replace(old, new))
                self.assertIn(error, str(result["findings"]["reasoning"]))

    def test_unspecified_setup_fee_is_distinct_from_published_zero(self):
        terms = quoted_test_terms(self.source("case_636"))
        self.assertEqual(terms, dict(per_arm_usd=25, quoted_setup_fee_usd=None, known_minimum_usd=50))
        self.assertEqual(quoted_test_terms(self.source("case_138"))["quoted_setup_fee_usd"], 0)
        self.assertEqual(quoted_test_terms(self.source("case_153"))["known_minimum_usd"], 60)
        def add_fee(plan):
            plan["comparisons"][0]["setup_fee_usd"] = 0
        unresolved = self.check("case_636", add_fee)
        self.assertEqual(unresolved["verdict"], "REVIEW")
        self.assertIn("without a supplied fee quote", str(unresolved["unchecked"]))
        self.assertNotIn("fee quote", str(self.check("case_636")["unchecked"]))

    def test_test_slot_cash_fits_independently_of_timing_and_enrollment(self):
        src = self.source("case_459")
        comp = deepcopy(self.worked["case_636"]["comparisons"][0])
        options = [dict(estimated_cost_usd=amount, available_for_test_usd=30, fits_budget=True,
                        fits_inventory=inventory, fits_deadline=deadline, feasible=False)
                   for amount, inventory, deadline in [(28, True, False), (22, False, True)]]
        comp.update(**options[1], slots=options)
        plan = dict(comparisons=[comp], unallocated_budget_usd=30,
                    allocations=[dict(scope=dict(scope_id="scope_1306"), ad_variant_id="ad_24", allocation_usd=110)])
        v = Verdict("fixture")
        verify_comparisons(v, src, plan, set())
        self.assertFalse(v.findings["reasoning"])
        for index, key, expected in [(0, "fits_budget", "rollout remainder"),
                                     (0, "fits_deadline", "day-zero"),
                                     (1, "fits_inventory", "enrollment"),
                                     (1, "feasible", "Overall feasibility")]:
            with self.subTest(key=key):
                altered = deepcopy(plan)
                option = altered["comparisons"][0]["slots"][index]
                option[key] = not option[key]
                v = Verdict("fixture")
                verify_comparisons(v, src, altered, set())
                self.assertIn(expected, str(v.findings["reasoning"]))

    def test_named_slot_must_match_price_and_slot_specific_evidence(self):
        src = self.source("case_459")
        base = deepcopy(self.worked["case_636"]["comparisons"][0])
        standard = dict(slot="Standard", estimated_cost_usd=28, available_for_test_usd=30,
                        fits_budget=True, feasible=False, fits_inventory=True, fits_deadline=False,
                        sample_size_per_arm=24, available_per_arm=30, daily_capacity_per_arm=12,
                        delivery_days=2, earliest_result_date="2026-02-26")
        accelerated = dict(slot="Accelerated", estimated_cost_usd=22, available_for_test_usd=30,
                           fits_budget=True, feasible=False, fits_inventory=False, fits_deadline=True,
                           sample_size_per_arm=16, available_per_arm=13, daily_capacity_per_arm=16,
                           delivery_days=1, earliest_result_date="2026-02-25")
        def check(**fields):
            comp = {**base, **fields}
            v = Verdict("fixture")
            verify_comparisons(v, src, dict(comparisons=[comp], unallocated_budget_usd=30), set())
            return v.findings["reasoning"]

        self.assertFalse(check(**standard, quoted_slot="Standard"))
        self.assertFalse(check(**accelerated, finding="Standard fails timing. Accelerated fails inventory."))
        for patch in (dict(slot="Standard"), dict(quoted_slot="Standard"), dict(sample_size_per_arm=24),
                      dict(available_per_arm=30), dict(daily_capacity_per_arm=12), dict(delivery_days=2),
                      dict(earliest_result_date="2026-02-26"), dict(decision_rule="Standard requires 24 users."),
                      dict(finding="Proposed standard slot: 24 users per arm.")):
            with self.subTest(patch=patch):
                self.assertTrue(check(**{**accelerated, **patch}))

        # When no option works, a complete nested summary has no single price or chosen slot.
        for key in ("estimated_cost_usd", "fits_budget"):
            base.pop(key)
        base["available_for_test_usd"] = 30
        self.assertFalse(check(slots=[standard, accelerated], selected_slot=None))
        self.assertTrue(check(slots=[standard]))
        self.assertTrue(check(slots=[standard, standard]))
        self.assertTrue(check(slots=[standard, dict(accelerated, sample_size_per_arm=24)]))

    def test_signed_authority_and_bounds(self):
        src = self.source("case_164")
        for pair, rows in src.by_pair.items():
            if src.eligible(pair):
                for row in rows:
                    chosen = src.selected[row["delivery_id"]]["outcome"]
                    self.assertIn("Signed seven-day", chosen["measurement_definition"])
        for cid, high in [("case_642", 2), ("case_643", 3)]:
            src = self.source(cid)
            checks = [reconstruct(src, pair) for pair in src.by_pair]
            bounded, = [x for x in checks if x["bounds"]]
            self.assertEqual(bounded["bounds"]["worst_case_pct"], high)
            self.assertEqual(bounded["eligible"], high <= 2)
            self.assertEqual(bounded["secondary_status"], "pending")

    def test_signed_timing_includes_review_and_enrollment(self):
        self.assertEqual(signed_timing(self.source("case_138"))[None], (True, True))
        self.assertEqual(signed_timing(self.source("case_426"))[None], (False, True))
        self.assertEqual(signed_timing(self.source("case_433")), {28: (False, True), 22: (True, True)})
        self.assertEqual(signed_timing(self.source("case_459"))[22], (True, False))
        comp = deepcopy(self.worked["case_636"]["comparisons"][0])
        comp.update(estimated_cost_usd=46, available_for_test_usd=50, fits_budget=True, fits_deadline=True)
        v = Verdict("fixture")
        verify_comparisons(v, self.source("case_426"), {"comparisons": [comp], "unallocated_budget_usd": 50}, set())
        self.assertIn("day-zero", str(v.findings))

    def test_portfolio_aggregate_and_local_ceiling(self):
        for cid, valid in [("case_293", True), ("case_442", False)]:
            src = self.source(cid)
            facts = {p: reconstruct(src, p) for p in src.by_pair}
            selected = {p: 60 for p in facts if src.eligible(p) and
                        (src.scopes[p[0]]["region"] == "Boston" or p[1] == "ad_13")}
            v = Verdict(cid)
            verify_portfolio(v, src, {"decision_metrics": []}, facts, selected)
            self.assertEqual(not v.findings["decision"], valid)

    def test_shared_ad_cap(self):
        src = self.source("case_82")
        facts = {p: reconstruct(src, p) for p in src.by_pair}
        pairs = [p for p in facts if src.eligible(p)]
        amounts = [60, 65]
        plan = {"allocations": [{"scope": {"scope_id": s}, "ad_variant_id": a, "allocation_usd": x}
                                for (s, a), x in zip(pairs, amounts)], "unallocated_budget_usd": 0}
        v = Verdict("fixture")
        verify_decision(v, src, plan, facts, set(src.records), pairs, False, False)
        self.assertIn("Shared cap", str(v.findings))

    def test_forged_visual_observation(self):
        src = self.source("case_01")
        path = src.ads["ad_13"]["media_path"]
        trace = {"creative_observations": [{"ad_id": "ad_13", "assets": [
            {"path": path, "sha256": "invalid", "duration_ms": 7800, "sample_timestamps_ms": [0]}],
            "observations": [{"timestamp_ms": 3000, "path": path, "source_id": "ad_13"}]}]}
        v = Verdict("fixture")
        verify_observations(v, src, trace)
        self.assertIn("hash mismatch", str(v.findings))
        self.assertIn("unsampled", str(v.findings))

    def test_exact_copy_or_cta_may_have_one_matching_quote_pair(self):
        for aid, excerpt in [
                ("ad_139", "Run the assigned steps and check the result in your practice organization."),
                ("ad_173", "Check available Air Monarch IV sizes before ordering."),
                ("ad_24", "Teams building the same API twice?"),
                ("ad_24", "Download")]:
            for left, right in [("", ""), ('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’")]:
                with self.subTest(ad=aid, left=left):
                    self.assertTrue(matches_copy(left + excerpt + right, self.archive.ads[aid]))

    def test_forged_quote_and_partial_matches_are_rejected(self):
        raw = self.worked["case_636"]["creative_recommendations"][0]["reference"]
        def change(reference):
            return lambda plan: plan["creative_recommendations"][0].update(reference=reference)
        self.assertEqual(self.check("case_636", change(f"“{raw}”"))["verdict"], "REVIEW")
        for reference in [f'“{raw}"', f'“"{raw}"”', "“”", "‘ ’", f'“{raw}” invented text',
                          f'“{raw} Free for all.”', f'“{raw.replace("practice", "live")}”']:
            with self.subTest(reference=reference):
                result = self.check("case_636", change(reference))
                self.assertIn("Quoted creative", str(result["findings"]["evidence"]))

    def test_strict_json_and_csv_coverage(self):
        self.assertTrue(compact(r'[{"note":"a \"quoted\" value"}]'))
        self.assertFalse(compact('[{"amount": 10}]'))
        for text in ('[NaN]', '[Infinity]', '[1e999]', '{"x":1,"x":2}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                strict_json(text)
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "out.csv"
            with (DS / "sample_output.csv").open(encoding="utf-8", newline="") as stream:
                row = next(csv.DictReader(stream))
            with csv_path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n")
                writer.writeheader()
                writer.writerow(row)
                writer.writerow(dict(row, comparisons_json="{}"))
            _, verdicts = parse_output(csv_path, [self.requests["case_01"], self.requests["case_02"]])
            self.assertIn("array", str(verdicts["case_01"].findings))
            self.assertIn("Duplicate", str(verdicts["case_01"].findings))
            self.assertIn("Missing", str(verdicts["case_02"].findings))

    def test_missing_traces_never_pass_and_report_has_one_row_per_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "evaluation.md"
            results = evaluate(DS, DS / "sample_output.csv", tmp, report, requests=DS / "sample_marketing_requests.csv")
            self.assertEqual(Counter(x["verdict"] for x in results), {"FAIL": 37})
            self.assertEqual(report.read_text().count("| case_"), 37)
            self.assertTrue(all("trace" in str(x["findings"]["evidence"]) for x in results))

    def test_incomplete_run_never_rebuilds_csv_or_claims_csv_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "traces").mkdir()
            manifest = {"case_ids": ["case_34", "case_636", "case_01"], "status": "failed", "completed_count": 1}
            (run / "manifest.json").write_text(json.dumps(manifest))
            trace = mock_trace(self.source("case_34"), self.worked["case_34"])
            trace.update(mode="hybrid", run_status="complete", model_responses=[{"id": "fixture"}],
                         interpretation={"uncertainties": ["Counts have null settles_on and are not verified settled."]})
            (run / "traces/case_34.json").write_text(json.dumps(trace))
            claim = {"excluded_pairs": [{"ad_variant_id": "ad_142", "scope_id": "scope_327",
                                          "reason": "This ad's cost is higher."}]}
            failed = {"run_status": "failed", "mode": "hybrid", "request": self.requests["case_636"],
                      "tool_events": [{"name": "calculate_plan", "arguments": {"interpretation": claim}}]}
            (run / "traces/case_636.json").write_text(json.dumps(failed))
            report = run / "audit.md"
            rows = evaluate_run(DS, run, report)
            self.assertEqual([r["case_id"] for r in rows], manifest["case_ids"])
            self.assertEqual((rows[0]["completed"], rows[0]["attempted"], rows[0]["requested"]), (1, 2, 3))
            self.assertIn("null settles_on", str(rows[0]["findings"]))
            self.assertIn("cost comparison reversed", str(rows[1]["unchecked"]))
            self.assertIn("Missing completed plan", str(rows[1]["findings"]))
            self.assertFalse((run / "output.csv").exists())
            self.assertIn("INCOMPLETE", report.read_text())
            self.assertNotIn("CSV agreement", report.read_text())

    def test_complete_subset_uses_explicit_manifest_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "traces").mkdir()
            trace = mock_trace(self.source("case_01"), self.worked["case_01"])
            trace["run_status"] = "complete"
            (run / "traces/case_01.json").write_text(json.dumps(trace))
            with (DS / "sample_output.csv").open(encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream)
                first, second = next(reader), next(reader)
            with (run / "output.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n")
                writer.writeheader()
                writer.writerow(first)
            manifest = {"case_ids": ["case_01"], "status": "complete", "completed_count": 1}
            (run / "manifest.json").write_text(json.dumps(manifest))
            result, = evaluate_run(DS, run, run / "audit.md")
            self.assertTrue(result["run_complete"])
            self.assertEqual(result["verdict"], "REVIEW")
            with (run / "output.csv").open("a", newline="") as stream:
                csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n").writerow(second)
            result, = evaluate_run(DS, run, run / "audit.md")
            self.assertFalse(result["run_complete"])
            self.assertIn("Unexpected case ID", str(result["findings"]))
