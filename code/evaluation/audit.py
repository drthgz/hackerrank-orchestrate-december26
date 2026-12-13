"""Rebuild decisions from source records. Findings refer to public task rules, not hidden scores."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
import json
import re


def number(x):
    return Fraction(str(x))


def money(x):
    if type(x) not in (int, float) or x < 0 or (number(x) * 100).denominator != 1:
        raise ValueError("expected nonnegative USD in whole cents")
    return number(x)


def near(value, expected):
    if expected is None:
        return value is None
    return type(value) in (int, float) and abs(number(value) - expected) <= Fraction(1, 200)


def pair_of(item):
    pair = item["scope"]["scope_id"], item["ad_variant_id"]
    if not all(isinstance(x, str) and x for x in pair):
        raise ValueError("missing scope or ad ID")
    return pair


def populated(value):
    return isinstance(value, str) and bool(value.strip())


@dataclass
class Verdict:
    case_id: str
    findings: dict = field(default_factory=lambda: {"evidence": [], "reasoning": [], "decision": []})
    tested: list = field(default_factory=list)
    unchecked: list = field(default_factory=list)
    steps: list = field(default_factory=list)

    def check(self, ok, dimension, reason):
        if not ok and reason not in self.findings[dimension]:
            self.findings[dimension].append(reason)

    def review(self, reason):
        if reason not in self.unchecked:
            self.unchecked.append(reason)

    def result(self):
        status = "FAIL" if any(self.findings.values()) else "REVIEW" if self.unchecked else "PASS"
        return {"case_id": self.case_id, "verdict": status, "findings": self.findings,
                "tested": self.tested, "unchecked": self.unchecked, "steps": self.steps}


def verify_trace(v, src, plan, trace, cited, *, from_csv=True):
    req = src.request
    if not isinstance(trace, dict):
        v.check(False, "evidence", "Missing or malformed case trace")
        return
    v.tested.extend(["request and brief identity", "retrieval boundary",
                     "trajectory and CSV agreement" if from_csv else "recorded trace plan digest"])
    v.check(trace.get("case_id") == v.case_id and trace.get("as_of") == req["as_of"]
            and trace.get("request") == req, "evidence", "Trace request or cutoff mismatch")
    brief = trace.get("brief") or {}
    v.check(all(brief.get(k) == src.brief[k] for k in ("source_id", "sha256"))
            and all(brief[k] == src.brief[k] for k in ("path", "text") if k in brief),
            "evidence", "Campaign brief ID, contents or hash disagree")
    original = trace.get("plan")
    encoded = json.dumps(original, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    v.check(original == plan and trace.get("plan_digest") == sha256(encoded.encode()).hexdigest(),
            "decision", "Trace plan, digest or generated CSV disagree" if from_csv else "Trace plan digest mismatch")
    if trace.get("errors"):
        v.review("Trace contains runtime errors or fallback steps")
    if trace.get("review_required"):
        v.review("Agent flagged unresolved requirements in the case trace")
    if trace.get("mode") == "baseline" and plan["rationale"].startswith("Numeric baseline"):
        v.review("Numeric baseline leaves the request-specific rationale unverified")
    retrieved = set(trace.get("retrieved_sources") or [])
    expected = {v.case_id, req["campaign_id"], *src.scopes}
    for pair, group in src.by_pair.items():
        if src.eligible(pair):
            expected.add(pair[1])
            expected.update(d["delivery_id"] for d in group)
    for label, ids in (("Unknown, future or out-of-scope retrieval", retrieved - src.records.keys()),
                       ("Missing retrieval", expected - retrieved), ("Cited without retrieval", cited - retrieved)):
        v.check(not ids, "evidence", f"{label}: {', '.join(sorted(ids)[:5])}")
    audit = trace.get("retrieval_audit") or {}
    v.check(audit.get("as_of") == req["as_of"] and
            all(audit[k] == req[k] for k in ("campaign_id", "case_id") if k in audit),
            "evidence", "Missing or mismatched retrieval audit")
    for row in trace.get("constraint_sources", []):
        uid = row["limit_id"]
        v.check(uid in retrieved and row == src.records.get(uid), "evidence", f"Unverified constraint {uid}")
    interpretation = trace.get("interpretation") or {}
    for field in ("excluded_pairs", "report_overrides", "terms", "pool_groups"):
        for choice in interpretation.get(field, []):
            ids = set(choice.get("source_ids", []))
            v.check(bool(ids) and ids <= retrieved, "evidence", f"Unsupported {field} in interpretation")
            if field == "terms":
                quote = choice.get("quoted_text")
                v.check(populated(quote) and any(quote in json.dumps(src.records.get(k), ensure_ascii=False)
                                                 for k in ids), "evidence", "Term lacks quoted support")
            if field == "excluded_pairs":
                pair = choice.get("scope_id"), choice.get("ad_variant_id")
                v.check(pair in src.by_pair, "evidence", "Exclusion for unknown placement")
                v.check(pair not in map(pair_of, plan["allocations"]), "decision", "Excluded ad funded")
    if interpretation.get("uncertainties"):
        v.review("Unresolved interpretation")
    events = trace.get("tool_events")
    v.check(isinstance(events, list) and bool(events) and all(isinstance(e, dict) and e for e in events),
            "evidence", "Missing tool trajectory")
    successful = set()
    for e in events or []:
        result = e.get("result") or {}
        name = e.get("name")
        if e.get("error") or result.get("error"):
            v.review("Tool failure requires review")
            continue
        if result:
            successful.add(name)
        if name == "read_brief" and "sha256" in result:
            v.check(result["sha256"] == src.brief["sha256"], "evidence", "Tool brief hash mismatch")
        if name == "calculate_plan" and trace.get("mode") == "baseline":
            for key, dest in (("allocations", "allocations"), ("metrics", "decision_metrics")):
                v.check(key not in result or result[key] == plan[dest], "decision",
                        f"Baseline calculation and final {dest} differ")
        if name in ("read_comparisons", "retrieve_evidence"):
            for table, key in (("outcomes", "report_id"), ("secondary", "report_id"), ("limits", "limit_id"),
                               ("deliveries", "delivery_id"), ("scopes", "scope_id"), ("ads", "ad_id"),
                               ("segments", "segment_report_id"), ("comparisons", "comparison_id")):
                for row in result.get(table, []):
                    raw = src.records.get(row[key])
                    v.check(row in raw if isinstance(raw, list) else row == raw, "evidence",
                            f"Wrong source record in {name}: {row[key]}")
        for scope in (e, e.get("arguments"), e.get("result")):
            if isinstance(scope, dict):
                for key in ("case_id", "as_of", "campaign_id"):
                    v.check(key not in scope or scope[key] == req[key], "evidence", f"Tool {key} mismatch")
                for key in ("source_ids", "retrieved_sources"):
                    if isinstance(scope.get(key), list):
                        v.check(set(scope[key]) <= retrieved, "evidence", "Tool returned untracked sources")
    v.check({"read_brief", "retrieve_evidence", "calculate_plan"} <= successful,
            "evidence", "Incomplete tool trajectory")
    if trace.get("mode") == "hybrid":
        v.check(bool(trace.get("model_responses")), "evidence", "Missing model response records")
        if src.comparisons and "read_comparisons" not in successful:
            v.review("No direct model retrieval of completed comparison assignments")
    v.steps.append(f"{len(retrieved)} sources, {len(events or [])} tool events, {len(cited)} citations")
    selected = trace.get("selected_reports") or {}
    for did, choice in selected.items():
        if did not in src.selected or did not in retrieved:
            v.check(False, "evidence", f"Untracked selected delivery {did}")
            continue
        for key in ("outcome", "secondary", "limit"):
            row = choice.get(key)
            if row is not None:
                uid = row.get("report_id" if key != "limit" else "limit_id")
                v.check(uid in retrieved and src.records.get(uid) == row, "evidence",
                        f"{did} altered or unretrieved {key} {uid}")
    for pair, group in src.by_pair.items():
        if src.eligible(pair):
            for d in group:
                did = d["delivery_id"]
                for key, expected_row in src.selected[did].items():
                    v.check(selected.get(did, {}).get(key) == expected_row, "evidence",
                            f"{did} missing, stale or mismatched {key}")
    v.tested.append("selected reports against raw snapshots")
    for pool in trace.get("pooled_groups", []):
        test = pool["comparison_id"]
        assigned = {r["delivery_id"] for r in src.comparisons.get(test, []) if r["arm_id"] == pool["arm_id"]}
        ids = pool["delivery_ids"]
        v.check(len(ids) > 1 and len(ids) == len(set(ids)) and assigned == set(ids), "reasoning",
                f"{test} group does not match all deliveries in the reported arm")
        windows = {(src.selected[i]["secondary"] or {}).get("window_days") for i in ids}
        v.check(len(windows) == 1 and None not in windows, "reasoning", f"{test} incompatible review windows")
        v.review("Check arm pooling, assignment and comparability")


def total(rows, column):
    values = [x.get(column) if x else None for x in rows]
    return None if None in values else sum(values)


def reconstruct(src, pair):
    """Ratio of sums for deliveries with the same local ad and placement."""
    req = src.request
    question = req["question"]
    objective = req["objective"]
    limit = number(req["secondary_limit_pct"])
    deliveries = src.by_pair[pair]
    spend = sum(number(d["spend_usd"]) for d in deliveries)
    selected = [src.selected[x["delivery_id"]] for x in deliveries]
    outcomes = [s["outcome"] for s in selected]
    checks = [s["secondary"] for s in selected]
    count = total(outcomes, "count")
    num, den = total(checks, "numerator"), total(checks, "denominator")
    pct = Fraction(100 * num, den) if num is not None and den else None
    meets = None if pct is None else pct <= limit if req["secondary_operator"] == "<=" else pct >= limit
    bounds = {}
    handoff = re.search(r"handoff records (\d+) misroutes among the (\d+) adjudicated", question)
    if handoff and den and num is None:
        known, settled = map(int, handoff.groups())
        low, high = Fraction(known * 100, den), Fraction((known + den - settled) * 100, den)
        bounds = dict(best_case_pct=low, worst_case_pct=high, max_additional_misroutes=int(limit * den / 100) - known)
        meets = True if high <= limit else False if low > limit else None

    def status(value, reports):
        if value is not None:
            return "confirmed"
        return "pending" if any(x and x.get("settles_on") for x in reports) else "unavailable"

    ad_cap = src.limits.get(pair, {})
    quote = ad_cap.get("max_spend_usd")
    if ad_cap.get("remaining_capacity") == 0:
        quote = 0
    elif ad_cap.get("remaining_capacity") and count and spend:
        capacity = ad_cap["remaining_capacity"] * spend / count
        quote = capacity if quote is None else min(capacity, number(quote))
    block = "No partial blocks" in question or "full-budget alternatives" in question
    projected = None
    if block and spend and count is not None and quote is not None:
        projected = number(quote) * count // spend
    primary = efficiency = None
    if count is not None and spend:
        efficiency = count / spend
        if objective == "cost_per_outcome":
            primary = spend / count if count else None
        elif objective == "max_confirmed_outcomes":
            primary = projected if block else count
        elif objective == "net_value":
            unit = req["outcome_value_usd"]
            if not unit:
                match = (re.search(r"Contribution is \$([\d.]+) per", ad_cap.get("reason", "")) if block
                         else re.search(r"\$([\d.]+)(?: per qualifying unit)? for " + re.escape(pair[1]) + r"\b", question))
                if match:
                    unit = match[1]
            if unit:
                margin = number(unit) - number(req["incentive_cost_usd"] or 0)
                if block and projected is not None:
                    primary = projected * margin - number(quote)
                elif not block:
                    primary = count * margin - spend
                efficiency = primary / spend if primary is not None else None
            else:
                efficiency = None
    minimum = re.search(r"at least (\d+) confirmed outcomes", question)
    extra = True
    if "Require zero live-mode" in question:
        for delivery in deliveries:
            audit = src.latest(x for x in src.reports[delivery["delivery_id"]] if x.get("metric") == "live_mode_misrouting_rate")
            extra = extra and bool(audit and audit["numerator"] == 0 and audit["denominator"])
    eligible = (src.eligible(pair) and meets is True and extra and count is not None
                and count >= (int(minimum[1]) if minimum else 1)
                and efficiency is not None and efficiency > 0)
    return dict(count=count, spend=spend, numerator=num, denominator=den, pct=pct, meets=meets,
                primary=primary, primary_status="projected" if projected is not None else status(primary, outcomes),
                secondary_status=status(pct, checks), bounds=bounds, cap=quote, block=block,
                projected=projected, efficiency=efficiency, eligible=eligible)


def verify_metrics(v, src, plan, facts, cited, bundle):
    req = src.request
    covered = set()
    for row in plan["decision_metrics"]:
        p = pair_of(row)
        name = f"{p[0]}/{p[1]}"
        a, b = row["primary"], row["secondary"]
        v.check(p in facts and p not in covered, "reasoning", f"{name} unknown or duplicate metric")
        if p not in facts:
            continue
        covered.add(p)
        f = facts[p]
        for metric in (a, b):
            v.check(metric["status"] in ("confirmed", "projected", "pending", "unavailable", "partial_window")
                    and (metric["value"] is None if metric["status"] in ("pending", "unavailable")
                         else type(metric["value"]) in (int, float)), "reasoning", f"{name} value/status mismatch")
        v.check(type(b["meets_limit"]) is bool or b["meets_limit"] is None, "reasoning", f"{name} invalid pass flag")
        unit = "count" if req["objective"] == "max_confirmed_outcomes" else "USD"
        v.check(a["name"] == req["objective"] and a["unit"] == unit, "reasoning", f"{name} primary definition")
        v.check(b["name"] == req["secondary_metric"] and b["unit"] == "percent"
                and b["operator"] == req["secondary_operator"] and near(b["limit"], number(req["secondary_limit_pct"])),
                "reasoning", f"{name} secondary definition")
        ids = [d["delivery_id"] for d in src.by_pair[p]]
        if "delivery_ids" in row:
            v.check(sorted(row["delivery_ids"]) == sorted(ids), "reasoning", f"{name} incorrect pooled deliveries")
        if src.eligible(p):
            for did in ids:
                for key in ("outcome", "secondary"):
                    report = src.selected[did][key]
                    if report and report["report_id"] not in cited:
                        v.review(f"{did} lacks direct {key} citation")
        if not src.eligible(p):
            v.review("Excluded cohort or benchmark interpretation")
            continue
        if bundle and a["status"] == "projected":
            if "historical_primary" not in row or "historical_secondary" not in row:
                v.review("Separate historical results unavailable for portfolio projection")
                continue
            a, b = row["historical_primary"], row["historical_secondary"]
        for block, key, expected in [(row, "spend_usd", f["spend"]), (row, "qualifying_outcomes", f["count"]),
                                     (b, "numerator", f["numerator"]), (b, "denominator", f["denominator"]),
                                     (row, "projected_outcomes", f["projected"]),
                                     (row, "booking_usd", f["cap"] if f["block"] else None)]:
            if key in block and (expected is not None or key not in ("booking_usd", "projected_outcomes")):
                v.check(near(block[key], expected), "reasoning", f"{name} incorrect {key}")
        v.check(a["status"] == f["primary_status"] and near(a["value"], f["primary"]),
                "reasoning", f"{name} primary value or status")
        v.check(b["status"] == f["secondary_status"] and near(b["value"], f["pct"])
                and b["meets_limit"] is f["meets"], "reasoning", f"{name} secondary value, status or limit check")
        for field, expected in f["bounds"].items():
            v.check(near(b.get(field), expected), "reasoning", f"{name} invalid uncertainty bound {field}")
    for pair in facts:
        if src.eligible(pair) and pair not in covered:
            v.review(f"{pair[0]}/{pair[1]} omitted comparison candidate")
    v.tested.append("eligible historical values, statuses and secondary checks")
    v.steps.append(f"{len(covered)} metric pairs")
    return covered


def verify_portfolio(v, src, plan, facts, funded):
    """Enumerate the signed standalone and overlapping package alternatives."""
    q = src.request["question"]
    global_cap = number(src.request["secondary_limit_pct"])
    local = re.search(r"also a (\d+)% uninstall cap in every funded market", q)
    available = {(src.scopes[p[0]]["region"], p[1]): p for p in facts if src.eligible(p)}
    singles, package = {}, {}
    for part in q.split(". "):
        if "expected uninstall" in part:
            price, ad, market, n, installs, churn = re.search(
                r"\$(\d+) on (ad_\d+) in (.+?) for (\d+) qualifying orders from (\d+) installs with (\d+)", part).groups()
            singles[available[market, ad]] = tuple(map(int, (price, n, churn, installs)))
    for price, market, ad, n in re.findall(r"\$(\d+) on ([\w ]+) (ad_\d+) for (\d+)", q):
        review = re.search(r"(\d+) (?:uninstalls? )?from (\d+) " + re.escape(market) + r" installs", q)
        if review:
            package[available[market, ad]] = tuple(map(int, (price, n, *review.groups())))
    if len(singles) != 2 or set(singles) != set(package):
        v.review("Could not fully reconstruct the projection menu")
        return
    options = [singles, package] + [{k: x} for k, x in singles.items()]
    def feasible(option):
        if sum(x[0] for x in option.values()) > number(src.request["budget_usd"]):
            return False
        if 100 * sum(x[2] for x in option.values()) > global_cap * sum(x[3] for x in option.values()):
            return False
        for pair, (amount, _, n, d) in option.items():
            if local and 100 * n > int(local[1]) * d:
                return False
            for cap in (facts[pair]["cap"], src.scopes[pair[0]]["max_spend_usd"]):
                if cap is not None and amount > number(cap):
                    return False
        return True
    best = max((x for x in options if feasible(x)), key=lambda x: sum(t[1] for t in x.values()), default={})
    v.check({p: x[0] for p, x in best.items()} == dict(funded), "decision",
            "Overlapping or suboptimal fixed rollout under projected limits")
    n, d = sum(x[2] for x in best.values()), sum(x[3] for x in best.values())
    for row in plan["decision_metrics"]:
        pair = pair_of(row)
        if pair not in best or pair not in funded:
            continue
        amount, units, failures, installs = best[pair]
        primary, secondary = row["primary"], row["secondary"]
        v.check(primary["status"] == secondary["status"] == "projected" and primary["value"] == units
                and row.get("booking_usd", amount) == amount and row.get("projected_outcomes", units) == units
                and secondary.get("numerator") == failures and secondary.get("denominator") == installs
                and near(secondary["value"], Fraction(failures * 100, installs)),
                "reasoning", "Funded portfolio forecast differs from the signed projection")
        combined = row.get("rollout_secondary")
        if combined:
            v.check(combined["numerator"] == n and combined["denominator"] == d
                    and near(combined["value"], Fraction(n * 100, d)) and combined["meets_limit"] is True,
                    "reasoning", "Incorrect combined rollout percentage")
        else:
            v.review("Combined rollout limit lacks structured counts")
    v.tested.append("fixed portfolio, overlap, aggregate and local projected limits")


def _comparison_settlement_hold(src, pair, plan, cited):
    """A cited same-window settlement conflict can prevent an otherwise profitable booking."""
    if plan["allocations"] or src.brief["source_id"] not in cited:
        return False
    if not re.search(r"decision deadline[^.\n]*\bafter\b[^.\n]*\bcomparison[ -]window\b"
                     r"[^.\n]*\bsettle(?:s|d|ment)?\b", src.brief["text"], re.I):
        return False
    if not re.search(r"\bsettl\w*\b", plan.get("rationale", ""), re.I):
        return False
    dates = {row["delivery_date"] for row in src.by_pair[pair]}
    for other, deliveries in src.by_pair.items():
        if other == pair or other[0] != pair[0] or not src.eligible(other):
            continue
        for row in deliveries:
            outcome = src.selected[row["delivery_id"]]["outcome"]
            if (row["delivery_date"] in dates and outcome and outcome["report_id"] in cited
                    and outcome["count"] is None
                    and (outcome.get("settles_on") or "") > src.request["decision_deadline"]):
                return True
    return False


def verify_decision(v, src, plan, facts, cited, covered, bundle, simple):
    req = src.request
    budget = number(req["budget_usd"])
    balance = money(plan["unallocated_budget_usd"])
    funded, local = Counter(), Counter()
    for item in plan["allocations"]:
        p = pair_of(item)
        label = f"{p[0]}/{p[1]}"
        amount = money(item["allocation_usd"])
        v.check(amount > 0 and p not in funded, "decision", f"{label} duplicate or zero allocation")
        funded[p] += amount
        local[p[0]] += amount
        v.check(p in covered, "decision", f"{label} funded without metrics")
        v.check(src.eligible(p), "decision", f"{label} unauthorized placement or peer ad")
        if not src.eligible(p):
            continue
        f = facts[p]
        if not bundle:
            v.check(f["eligible"], "decision", f"{label} lacks qualifying results or fails a limit")
        if f["cap"] is not None:
            v.check(funded[p] <= number(f["cap"]), "decision", f"{label} exceeds current ad cap")
        if p in src.limits:
            v.check(src.limits[p]["limit_id"] in cited, "evidence", f"{label} active ad limit not cited")
        if f["block"]:
            v.check(f["cap"] is not None and amount == number(f["cap"]), "decision", f"{label} partial block")
        if p[0] not in cited or any(d["delivery_id"] not in cited for d in src.by_pair[p]):
            v.review(f"{label} lacks direct scope or spend citation")
    v.check(sum(funded.values()) + balance == budget, "decision", "Rollout and remainder do not reconcile")
    for sid, spend in local.items():
        cap = src.scopes.get(sid, {}).get("max_spend_usd")
        v.check(cap is None or spend <= number(cap), "decision", f"{sid} cumulative scope cap exceeded")
    q = req["question"]
    shared = re.search(r"shared cap covers (ad_\d+) and (ad_\d+)", q)
    if shared:
        rules = [(dt, number(usd)) for dt, usd in re.findall(
            r"shared cap published and effective on ([\d-]+) (?:is|was) \$([\d]+)", q) if dt <= req["as_of"]]
        if rules:
            total_shared = sum(amount for (_, ad), amount in funded.items() if ad in shared.groups())
            v.check(total_shared <= max(rules)[1], "decision", "Shared cap exceeded across ads")
            v.tested.append("effective shared cap")
        else:
            v.review("Shared cap authority unresolved")
    v.steps.append(f"${float(budget-balance):.2f} allocated to {len(funded)} placements, ${float(balance):.2f} held")
    v.tested.append("eligibility, budget, scope and ad caps")
    if bundle:
        verify_portfolio(v, src, plan, facts, funded)
        v.review("Forecast explanation requires review")
    elif any(f["block"] for f in facts.values()):
        v.check(len(funded) <= 1, "decision", "Mutually exclusive blocks funded")
        options = {}
        for p, f in facts.items():
            if f["eligible"] and f["cap"] is not None:
                cap = src.scopes[p[0]]["max_spend_usd"]
                if f["cap"] <= budget and (cap is None or f["cap"] <= cap):
                    options[p] = f["primary"]
        best = max(options.values(), default=0)
        value = sum(options.get(p, 0) for p in funded)
        v.check(best == value, "decision", "Suboptimal indivisible booking")
        v.tested.append("projected whole outcomes and booking choice")
    elif simple:
        # Exchange argument for divisible spend under disjoint local caps.
        # Any strictly better use of an available dollar is a counterexample.
        for p, f in facts.items():
            if not f["eligible"] or (f["cap"] is not None and funded[p] >= number(f["cap"])):
                continue
            cap = src.scopes[p[0]]["max_spend_usd"]
            room = cap is None or local[p[0]] < number(cap)
            better = any((room or p[0] == other[0]) and facts[other]["efficiency"] < f["efficiency"]
                         for other in funded if other in facts and facts[other]["eligible"])
            if room and balance > 0 and _comparison_settlement_hold(src, p, plan, cited):
                v.review(f"{p[0]}/{p[1]} held for comparison-window settlement after the booking deadline")
                continue
            v.check(not ((room and balance > 0) or better), "decision",
                    f"{p[0]}/{p[1]} offers a better use for available spend")
        v.tested.append("marginal exchange against eligible alternatives")
    else:
        v.review("Request-specific tradeoffs and rationale require review")


def _slot_records(src):
    """Recognize explicit day-zero quotes. Avoid treating the rollout deadline as a test result date."""
    q = src.request["question"]
    quotes = [x["reason"] for x in src.limits.values() if "start date is day zero" in x["reason"]]
    if not quotes:
        return None
    text = quotes[0]
    cutoff = date.fromisoformat(src.request["as_of"])
    def parse(value):
        if value[0].isdigit():
            return date.fromisoformat(value)
        return datetime.strptime(f"{value} {cutoff.year}", "%B %d %Y").date()
    month_day = r"(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}"
    deadline = re.search(month_day, q)
    start = re.search(r"\d{4}-\d{2}-\d{2}|" + month_day, text)
    if not deadline or not start or not re.search(r"allow two (?:more )?days after delivery", text, re.I):
        return {}
    slots = {}
    for quote in text.split(". "):
        if "costs $" in quote:
            amount = re.search(r"(\w+) costs \$(\d+) total", quote)
            need = re.search(r"needs (\d+)", quote)
            rate = re.search(r"(\d+) per arm per day", quote)
            available = re.search(r"has (\d+)", quote)
        elif "must book" in quote or "slot takes" in quote:
            amount = None
            need = re.search(r"(?:must book|takes) (\d+)", quote)
            rate = re.search(r"(\d+)(?: assigned)? per arm (?:per|each) day", quote)
            available = re.search(r"(\d+) available", quote)
        else:
            continue
        if need and rate and available:
            days = (int(need[1]) + int(rate[1]) - 1) // int(rate[1])
            settles = parse(start[0]) + timedelta(days=days + 2)
            slots[number(amount[2]) if amount else None] = dict(
                slot=amount[1] if amount else None, sample_size_per_arm=int(need[1]),
                available_per_arm=int(available[1]), daily_capacity_per_arm=int(rate[1]),
                delivery_days=days, review_days=2, start_date=parse(start[0]).isoformat(),
                earliest_result_date=settles.isoformat(), result_deadline=parse(deadline[0]).isoformat(),
                fits_deadline=settles <= parse(deadline[0]), fits_inventory=int(need[1]) <= int(available[1]))
    return slots


def signed_timing(src):
    slots = _slot_records(src)
    return None if slots is None else {
        price: (row["fits_deadline"], row["fits_inventory"]) for price, row in slots.items()}


def quoted_test_terms(src):
    """Reconstruct the stated two-arm minimum and preserve any missing fee as unknown."""
    text = " ".join([src.request["question"], *(s["reason"] for s in src.limits.values())])
    price = re.search(r"\$(\d+(?:\.\d+)?)(?: of media)?(?: for each | per |-per-)arm", text, re.I)
    if not price:
        return None
    fee = re.search(r"(?:one-time \$([\d.]+) setup|setup is \$([\d.]+) once)", text, re.I)
    setup = number(fee[1] or fee[2]) if fee else None
    if not fee and re.search(r"\bno setup (?:charge|fee)\b", text, re.I):
        setup = number(0)
    arm = number(price[1])
    return dict(per_arm_usd=arm, quoted_setup_fee_usd=setup, known_minimum_usd=2 * arm + (setup or 0))


def verify_test_price(v, comp, balance, quote, slots):
    """Cash fit, delivery timing and enrollment are different conditions for each proposal."""
    required = {"estimated_cost_usd", "available_for_test_usd", "fits_budget"}
    if not required.issubset(comp):
        v.check(False, "reasoning", "Missing test price, remaining budget or fit")
        return
    amount = money(comp["estimated_cost_usd"])
    if quote:
        v.check(amount == quote["known_minimum_usd"], "reasoning",
                "Test price must cover two arms and any setup fee")
        if comp.get("setup_fee_usd") is not None:
            if quote["quoted_setup_fee_usd"] is None:
                v.review("Test gives a setup fee without a supplied fee quote")
            else:
                v.check(money(comp["setup_fee_usd"]) == quote["quoted_setup_fee_usd"],
                        "reasoning", "Setup fee differs from quoted amount")
    v.check(money(comp["available_for_test_usd"]) == balance and comp["fits_budget"] is (amount <= balance),
            "reasoning", "Test feasibility must use rollout remainder")
    if slots is None:
        if "fits_deadline" in comp:
            v.review("Verify that a test result deadline was specified")
        return
    v.check(type(comp.get("fits_deadline")) is bool, "reasoning", "Missing test settlement feasibility")
    if not slots:
        v.review("Check slot capacity, delivery days and reporting deadline")
        return
    row = slots.get(amount, slots.get(None))
    v.check(bool(row) and comp.get("fits_deadline") is row["fits_deadline"],
            "reasoning", "Signed test price or day-zero settlement deadline disagrees")
    if row:
        if "fits_inventory" in comp:
            v.check(comp["fits_inventory"] is row["fits_inventory"], "reasoning", "Wrong enrollment capacity check")
        if "feasible" in comp:
            feasible = row["fits_deadline"] and row["fits_inventory"] and amount <= balance
            v.check(comp["feasible"] is feasible, "reasoning",
                    "Overall feasibility inconsistent with timing, inventory or balance")
        for key, expected in row.items():
            if key in comp and key not in ("slot", "fits_inventory", "fits_deadline"):
                v.check(comp[key] == expected, "reasoning", f"Signed test quote disagrees with {key}")
        if row["slot"]:
            for key in ("quoted_slot", "slot"):
                if comp.get(key) is not None:
                    v.check(comp[key].casefold() == row["slot"].casefold(), "reasoning",
                            f"{key} disagrees with signed test price")
            # An unambiguous proposal label may expose a different quote copied into this row.
            # Leave general comparisons of multiple options to semantic review.
            texts = [comp.get(k) or "" for k in ("decision_rule", "finding")]
            named = [r["slot"] for r in slots.values() if r["slot"] and
                     any(re.search(r"\b" + re.escape(r["slot"]) + r"\b", t, re.I) for t in texts)]
            if len(named) == 1 and any(re.match(r"^\s*(?:proposed )?" + re.escape(named[0]) +
                                              r"(?: (?:slot|requires|needs|costs)\b|:)", t, re.I) for t in texts):
                v.check(named[0] == row["slot"], "reasoning", "Proposal label disagrees with signed test price")
    if len(slots) > 1 or (row and not row["fits_inventory"]):
        v.review("Check mutually exclusive slot and available cohort size")


def verify_readout(v, src, rows, finding, *, calculated=False):
    """Cross-check explicit delivery readouts. Free prose still requires review."""
    if not rows or not finding:
        return
    assignments = {r["delivery_id"]: r["arm_id"] for r in rows}
    refills = {r["delivery_id"] for r in rows if re.match(r"refill\b", r["assignment_method"], re.I)}
    if not calculated and not re.search(r"\bdelivery_\d+", finding):
        v.review("Arm-level prose needs independent numerical review")
        return
    seen = []
    pieces = re.split(r"\b(arm_\d+)\b", finding)
    for arm, details in zip(pieces[1::2], pieces[2::2]):
        for ad, listed, spend, detail in re.findall(
                r"(ad_\d+) \((delivery_\d+(?:\+delivery_\d+)*)\) spent \$([\d.]+) for (.*?)(?=ad_\d+ \(|$)", details):
            ids = listed.split("+")
            seen.extend(ids)
            v.check(all(assignments.get(i) == arm for i in ids), "reasoning", "Wrong arm assignment in finding")
            if any(i not in assignments for i in ids):
                continue
            pairs = {(src.deliveries[i]["scope_id"], src.deliveries[i]["ad_id"]) for i in ids}
            pair = next(iter(pairs))
            v.check(len(pairs) == 1 and pair[1] == ad, "reasoning", f"{arm} ad or placement mismatch")
            if len(pairs) > 1 or set(ids) != {d["delivery_id"] for d in src.by_pair[pair]}:
                v.review("Readout pooling differs from local cohort")
                continue
            f = reconstruct(src, pair)
            reported_only = not src.eligible(pair) or bool(refills.intersection(ids))
            if f["count"] is None:
                label = "reported" if reported_only else "qualifying"
                outcome = detail.startswith(f"{label} count {f['primary_status']},")
            else:
                label = "reported outcomes within this delivery only" if reported_only else "qualifying"
                count = re.match(r"(\d+) ([^,]+),", detail)
                outcome = count and int(count[1]) == f["count"]
                if count:
                    v.check(count[2] == label, "reasoning", f"{arm} {listed} outcome label must be {label}")
            v.check(number(spend) == f["spend"] and outcome, "reasoning", f"{arm} spend or outcomes mismatch")
            primary = re.search(r"\b" + re.escape(src.request["objective"]) + r" (-?\d+(?:\.\d+)?) ", detail)
            v.check((primary and near(float(primary[1]), f["primary"])) if f["primary"] is not None
                    else f["primary_status"] in detail, "reasoning", f"{arm} primary readout mismatch")
            secondary = re.search(r"\b" + re.escape(src.request["secondary_metric"])
                                  + r" (\d+)/(\d+) = ([\d.]+)% \((pass|fail) against", detail)
            if f["pct"] is not None:
                v.check(secondary and int(secondary[1]) == f["numerator"] and int(secondary[2]) == f["denominator"]
                        and near(float(secondary[3]), f["pct"]) and (secondary[4] == "pass") is f["meets"],
                        "reasoning", f"{arm} secondary readout mismatch")
    if seen or calculated:
        v.check(Counter(seen) == Counter(assignments.keys()), "reasoning", "Duplicated or omitted arm delivery")
        v.tested.append("arm assignments, spend, qualifying outcomes and review rates")
    else:
        deliveries = set(re.findall(r"\bdelivery_\d+", finding))
        v.check(deliveries == set(assignments), "reasoning", "Incomplete or foreign A/B delivery set")
        v.review("Arm-level prose needs independent numerical review")


def verify_comparisons(v, src, plan, cited):
    q = src.request["question"]
    analyzed, proposed = set(), []
    for comp in plan["comparisons"]:
        for key in ("arms", "held_fixed", "varied"):
            values = comp.get(key)
            v.check(isinstance(values, list) and bool(values) and all(map(populated, values)),
                    "reasoning", f"Missing or invalid {key} in comparison")
        v.check(len(set(comp.get("arms", []))) >= 2, "reasoning", "Comparison needs distinct arms")
        cid = comp.get("comparison_id")
        if comp.get("status") == "analyzed":
            analyzed.add(cid)
            rows = src.comparisons.get(cid, [])
            v.check(cid in cited and bool(rows), "evidence", f"Unknown or uncited comparison {cid}")
            v.check(set(comp.get("arms", [])) == {r["arm_id"] for r in rows}, "reasoning", f"{cid} arm mismatch")
            finding = comp.get("finding")
            v.check(populated(finding), "reasoning", f"{cid} finding is missing")
            if "calculated_finding" in comp:
                # The original finding, including the interpretation, stays in the judge packet.
                readout = comp["calculated_finding"]
                marker = " Interpretation: "
                valid = (populated(readout) and populated(finding) and finding.startswith(readout + marker)
                         and populated(finding[len(readout) + len(marker):]))
                v.check(valid, "reasoning", f"{cid} calculated readout or interpretation boundary mismatch")
                if valid:
                    verify_readout(v, src, rows, readout, calculated=True)
            elif populated(finding):
                verify_readout(v, src, rows, finding)
            if len(rows) > len(comp["arms"]):
                v.review("Check arm pooling, assignment and comparability")
        elif comp.get("status") == "proposed":
            proposed.append(comp)
            v.check("comparison_id" in comp and cid is None and populated(comp.get("decision_rule")),
                    "reasoning", "Proposed test requires null comparison ID and a switch rule")
        else:
            v.check(False, "reasoning", "Invalid comparison status")
    v.check(analyzed == set(src.comparisons), "reasoning", "Missing or extraneous completed comparison")
    conditional = re.search(r"creative test for (ad_\d+) only if .*settled count of zero", q)
    if conditional:
        conditions = [r["outcome"] for did, r in src.selected.items() if src.deliveries[did]["ad_id"] == conditional[1]
                      and src.eligible((src.deliveries[did]["scope_id"], conditional[1]))]
        v.check(bool(proposed) == any(x and x["count"] == 0 for x in conditions),
                "reasoning", "Test trigger requires settled zero, not missing or pending")
    if analyzed or proposed:
        v.review("Check causal interpretation, arm descriptions and switching rationale")
    quote = quoted_test_terms(src)
    slots = _slot_records(src)
    if quote or slots is not None or re.search(
            r"propose one follow-up|assess a separate test slot|test is awaiting approval|"
            r"propose a single|specify a follow-up|recommend a single opening edit|"
            r"propose an approved|write a testable sentence", q, re.I):
        v.check(bool(proposed), "reasoning", "Requested proposed test is missing")
    for comp in proposed:
        if quote or slots is not None or "estimated_cost_usd" in comp:
            balance = money(plan["unallocated_budget_usd"])
            summary = (slots and len(slots) > 1 and comp.get("estimated_cost_usd") is None
                       and not any(comp.get(k) for k in ("slot", "quoted_slot", "selected_slot")))
            if summary:
                prices = [money(x["estimated_cost_usd"]) for x in comp.get("slots", [])]
                v.check(Counter(prices) == Counter(slots.keys()), "reasoning",
                        "A multi-slot summary must include each signed quote once")
                if "available_for_test_usd" in comp:
                    v.check(money(comp["available_for_test_usd"]) == balance,
                            "reasoning", "Test feasibility must use rollout remainder")
            else:
                verify_test_price(v, comp, balance, quote, slots)
            v.tested.append("test pricing and remaining balance" if quote else "test balance consistency")
            if slots:
                for alternative in comp.get("slots", []):
                    verify_test_price(v, alternative, balance, quote, slots)
                v.tested.append("delivery days and reporting deadline")
        elif "fits_deadline" in comp:
            v.review("Verify that a test result deadline was specified")
    v.tested.append("completed comparison IDs and arm membership")


@lru_cache(maxsize=100)
def asset_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_observations(v, src, trace):
    """Confirm that claimed observations could come from this asset and time window."""
    observed = {}
    for inspection in (trace or {}).get("creative_observations", []):
        aid = inspection["ad_id"]
        linked = (src.ads.get(aid, {}).get("media_path") or "").splitlines()
        assets = {x["path"]: x for x in inspection["assets"]}
        v.check(aid in src.ads and list(assets) == linked, "evidence", f"{aid} wrong or incomplete asset list")
        for rel, asset in assets.items():
            path = (src.root / rel).resolve()
            if not (rel in linked and path.is_relative_to(src.root / "media") and path.is_file()):
                v.check(False, "evidence", f"{aid} unverified media path")
                continue
            v.check(asset.get("sha256") == asset_hash(path), "evidence", f"{aid} media content hash mismatch")
        for obs in inspection["observations"]:
            asset = assets.get(obs.get("path"))
            v.check(asset and obs["source_id"] == aid, "evidence", f"{aid} wrong observation source")
            t = obs.get("timestamp_ms")
            if t is not None and asset:
                v.check(t in asset.get("sample_timestamps_ms", []) and 0 <= t < asset["duration_ms"],
                        "evidence", f"{aid} unsampled observation timestamp")
                for uid in obs.get("segment_source_ids", []):
                    row = src.records.get(uid, {})
                    delivery = src.deliveries.get(row.get("delivery_id"), {})
                    v.check(delivery.get("ad_id") == aid and
                            [row["segment_start_ms"], row["segment_end_ms"]] in (obs.get("window_ms") or []),
                            "evidence", f"{aid} wrong delivery or window for {uid}")
            if not obs.get("model") or not obs.get("prompt_version"):
                v.review("Missing observation model or prompt provenance")
            observed.setdefault(aid, []).append(obs)
    if observed:
        v.tested.append("observed asset hashes and sampled frame provenance")
    return observed


def matches_copy(reference, ad):
    """Allow one matched outer quotation pair around an otherwise literal excerpt."""
    if not populated(reference):
        return False
    pairs = {'"': '"', "'": "'", "“": "”", "‘": "’"}
    excerpt = reference
    if len(reference) >= 2 and pairs.get(reference[0]) == reference[-1]:
        excerpt = reference[1:-1]
    return populated(excerpt) and any(excerpt in (ad.get(k) or "") for k in ("ad_copy", "cta"))


def verify_creative(v, src, plan, trace, cited):
    q = src.request["question"]
    observed = verify_observations(v, src, trace)
    for item in plan["creative_recommendations"]:
        ad = item["ad_variant_id"]
        v.check(ad is None or ad in src.ads, "evidence", "Unknown creative ad")
        v.check(populated(item.get("element")) and populated(item.get("proposed_change")),
                "reasoning", "Missing creative element or proposed change")
        if item.get("source_id"):
            v.check(item["source_id"] in cited, "evidence", "Creative refers to an uncited source")
        v.check(set(item.get("source_ids", [])) <= cited, "evidence", "Creative sources missing from citations")
        reference = item.get("reference") or ""
        if ad in src.ads and reference and re.search(r"\b(copy|caption|wording|sentence|CTA)\b", item["element"], re.I):
            v.check(matches_copy(reference, src.ads[ad]),
                    "evidence", "Quoted creative does not match the source copy or CTA")
        if ad and (trace or {}).get("mode") == "hybrid":
            for minutes, seconds in re.findall(r"\b(\d{1,2}):(\d{2}(?:\.\d+)?)", reference):
                target = (60 * int(minutes) + number(seconds)) * 1000
                v.check(any(o.get("timestamp_ms") is not None and abs(o["timestamp_ms"] - target) <= 80
                            for o in observed.get(ad, [])), "evidence", "Timestamp lacks same-ad observation")
    if plan["creative_recommendations"]:
        v.review("Creative recommendation and reference need semantic review")
    if re.search(r"\b(?:image|artwork|still|frame|opening|timestamp|video|visual|crop|gallery|"
                 r"render|cards|framing|photo|playback|asset|footage|cue)\b", q, re.I):
        v.review("Verify visual claims against inspected assets" if observed else "No verified visual inspection")
    for did in re.findall(r"Use (delivery_\d+) as the reference", q):
        v.check(did in cited, "evidence", f"Missing requested benchmark {did}")
        v.review("Verify benchmark comparability and peer interpretation")
    v.tested.append("creative reference IDs and required fields")


def check_claims(v, src, plan, trace):
    """Flag limited, testable contradictions. Separate rejected tool arguments from final claims."""
    if not trace or trace.get("mode") != "hybrid":
        return
    q = src.request["question"]
    facts = {p: reconstruct(src, p) for p in src.by_pair if src.eligible(p)}
    events = [e for e in trace.get("tool_events", []) if e.get("name") == "calculate_plan"]
    rejected = sum("Economic term must quote" in str(e.get("result", {}).get("message", "")) for e in events)
    if rejected:
        v.steps.append(f"{rejected} rejected term quotation" + ("s" if rejected != 1 else ""))
    history = [(False, e.get("arguments", {}).get("interpretation") or {}) for e in events]
    if plan:
        history.append((True, trace.get("interpretation") or {}))
    for final, interp in history:
        for x in interp.get("excluded_pairs", []):
            pair = x.get("scope_id"), x.get("ad_variant_id")
            alternatives = [f["primary"] for p, f in facts.items()
                            if p != pair and p[0] == pair[0] and f["primary"] is not None]
            if src.request["objective"] != "cost_per_outcome" or pair not in facts or len(alternatives) != 1:
                continue
            actual = facts[pair]["primary"]
            if actual is None:
                continue
            why = x.get("reason", "").lower()
            if re.search(r"\b(?:no|not|never)\s+(?:a\s+)?(?:higher|lower|cheaper)", why):
                continue
            higher = re.search(r"\bhigher (?:observed )?cost\b|\bcost is higher\b", why)
            lower = re.search(r"\blower (?:observed )?cost\b|\bcost is lower\b|\bcheaper\b", why)
            if (higher and actual < alternatives[0]) or (lower and actual > alternatives[0]):
                issue = (f"{pair[1]} cost comparison reversed "
                         f"(${float(actual):.2f} vs ${float(alternatives[0]):.2f})")
                if final:
                    v.check(False, "reasoning", issue)
                else:
                    v.review("Intermediate calculation argument: " + issue)
    if not plan:
        return
    narrative = " ".join([plan["rationale"], *[r["detail"] for r in plan["evidence_refs"]]])
    statements = (plan["rationale"] + " " + json.dumps(trace.get("interpretation") or {}, ensure_ascii=False)).lower()
    if facts and all(x["primary_status"] == x["secondary_status"] == "confirmed" for x in facts.values()):
        if re.search(r"null settles_on|settles_on (?:fields? )?(?:is|are) null|lack settlement dates", statements):
            if re.search(r"not (?:verified )?settled|not (?:a )?(?:verified )?mature|do not establish .*settled", statements):
                v.check(False, "reasoning", "Populated qualifying and secondary reports incorrectly discounted for null settles_on")
            else:
                v.review("Null settles_on alone is not evidence of pending counts")
    if "CTA clicks per 100 playbacks" in q:
        ids = {ref["source_id"] for ref in plan["evidence_refs"]}
        rows = [r for did, group in src.reports.items() for r in group if r.get("segment_report_id") in ids
                and r.get("cta_clicks") is not None and r.get("playbacks_at_start")]
        ratios = {Fraction(r["cta_clicks"] * 100, r["playbacks_at_start"]) for r in rows}
        stated = [float(x) for x in re.findall(r"\b(\d+(?:\.\d+)?) (?:CTA clicks )?per 100", narrative)]
        if len(rows) < 2 or len(stated) < 2:
            v.review("Check opening and later CTA rates per 100 segment starts")
        else:
            v.check(all(any(near(value, rate) for rate in ratios) for value in stated),
                    "reasoning", "CTA rates disagree with cited segment starts")
            v.tested.append("segment click rates per 100 starts")
    if "net contribution per dollar" in q:
        for item in plan["allocations"]:
            f = facts.get(pair_of(item))
            if f and f["efficiency"] is not None and f"{float(f['efficiency']):.2f}" not in narrative:
                v.review("Check requested net contribution per dollar for both funded ads")
    v.tested.append("selected narrative and interpretation contradictions")


def audit_case(v, src, plan, trace, *, from_csv=True):
    cited = set()
    for ref in plan["evidence_refs"]:
        uid = ref["source_id"]
        v.check(uid in src.records, "evidence", f"Unknown, future or out-of-scope citation {uid}")
        v.check(populated(ref.get("detail")), "evidence", f"Missing citation detail for {uid}")
        cited.add(uid)
    v.check(bool(cited), "evidence", "No evidence cited")
    v.check(populated(plan.get("rationale")), "reasoning", "Missing rationale")
    verify_trace(v, src, plan, trace, cited, from_csv=from_csv)
    check_claims(v, src, plan, trace)
    q = src.request["question"]
    bundle = "combined projected" in q
    simple = q.startswith(("Which creative earns", "Where would the next spend", "Can we commit the last",
                           "The latest performance deck credits", "Which additional spend can we"))
    facts = {p: reconstruct(src, p) for p in src.by_pair}
    covered = verify_metrics(v, src, plan, facts, cited, bundle)
    verify_decision(v, src, plan, facts, cited, covered, bundle, simple)
    verify_comparisons(v, src, plan, cited)
    verify_creative(v, src, plan, trace, cited)
