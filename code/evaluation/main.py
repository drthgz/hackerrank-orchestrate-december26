"""Offline, independent evidence and decision audit. No model calls or agent imports."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import csv
import io
import json
import math
from pathlib import Path
import re

if __package__:
    from .audit import Verdict, audit_case, check_claims, money, near, number, pair_of
    from .sources import Archive, Snapshot
else:
    from audit import Verdict, audit_case, check_claims, money, near, number, pair_of
    from sources import Archive, Snapshot


COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
LOCKED = {f"campaign_{i:02d}" for i in (5, 8, 11, 17, 21, 22, 24, 27)}
BAD_INPUT = (KeyError, TypeError, ValueError, AttributeError, ArithmeticError, IndexError)


def strict_json(text):
    def reject(value):
        raise ValueError("nonfinite JSON numeric literal")

    def finite_num(value):
        x = float(value)
        return x if math.isfinite(x) else reject(value)

    def object_only(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON object key")
        return obj

    return json.loads(text, parse_float=finite_num, parse_constant=reject, object_pairs_hook=object_only)


def compact(text):
    """Ignore whitespace inside strings, including escaped quotation marks."""
    return not re.search(r"\s", re.sub(r'"(?:\\.|[^"\\])*"', '""', text))


def read_requests(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, strict=True))
    ids = {row["case_id"] for row in rows}
    if not rows or len(ids) != len(rows) or not all(re.fullmatch(r"case_\d+", x) for x in ids):
        raise ValueError("Missing, invalid or duplicate request IDs")
    return rows


def parse_output(path, requests, *, reference=False):
    """Return one result shell per request, even if CSV coverage or individual cells are bad."""
    verdicts = {r["case_id"]: Verdict(r["case_id"]) for r in requests}
    plans = {}
    seen = set()
    global_errors = []
    try:
        data = Path(path).read_bytes()
        if not reference and b"\r" in data:
            global_errors.append("Expected LF line endings")
        reader = csv.DictReader(io.StringIO(data.decode("utf-8"), newline=""), strict=True)
        if reader.fieldnames != COLUMNS:
            global_errors.append("Invalid CSV header or order")
        for row in reader:
            cid = row.get("case_id")
            if cid not in verdicts:
                global_errors.append("Unexpected case ID")
                continue
            v = verdicts[cid]
            v.check(cid not in seen, "decision", "Duplicate case ID")
            seen.add(cid)
            try:
                if None in row or None in row.values():
                    raise ValueError("wrong number of CSV cells")
                plan = {"case_id": cid, "rationale": row["rationale"],
                        "unallocated_budget_usd": float(row["unallocated_budget_usd"])}
                money(plan["unallocated_budget_usd"])
                for column in COLUMNS:
                    if not column.endswith("_json"):
                        continue
                    raw = row[column]
                    items = strict_json(raw)
                    if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
                        raise ValueError(f"{column} is not an array of objects")
                    if not reference and not compact(raw):
                        raise ValueError(f"{column} must be compact single-line JSON")
                    plan[column[:-5]] = items
                plans[cid] = plan
                v.tested.append("CSV and JSON structure")
            except BAD_INPUT as exc:
                v.check(False, "decision", f"Malformed output: {str(exc)[:100]}")
    except (OSError, UnicodeError, csv.Error) as exc:
        global_errors.append(f"Cannot read CSV ({type(exc).__name__})")
    for cid, v in verdicts.items():
        for error in set(global_errors):
            v.check(False, "decision", error)
        v.check(cid in seen, "decision", "Missing case ID")
    return plans, verdicts


def compare_samples(dataset_dir, csv_path):
    """Development-only comparison against published examples. Never used by evaluate()."""
    dataset = Path(dataset_dir)
    requests = read_requests(dataset / "sample_marketing_requests.csv")
    gold, _ = parse_output(dataset / "sample_output.csv", requests, reference=True)
    plans, checks = parse_output(csv_path, requests, reference=True)
    results = []
    for r in requests:
        cid = r["case_id"]
        expected, actual = gold[cid], plans.get(cid)
        v = checks[cid]
        totals = dict(allocation_match=False, metrics_matched=0, metrics_expected=len(expected["decision_metrics"]),
                      comparisons_match=False, creative_coverage=False)
        if actual:
            try:
                def placements(plan):
                    return {pair_of(x): money(x["allocation_usd"]) for x in plan["allocations"]}

                identical = (placements(actual) == placements(expected)
                             and len(actual["allocations"]) == len(expected["allocations"])
                             and money(actual["unallocated_budget_usd"]) == money(expected["unallocated_budget_usd"]))
                totals["allocation_match"] = identical
                v.check(identical, "decision", "Allocation or remainder differs from worked example")
                observed = {pair_of(x): x for x in actual["decision_metrics"]}
                v.check(len(observed) == len(actual["decision_metrics"]), "reasoning", "Duplicate metric pair")
                for metric in expected["decision_metrics"]:
                    row = observed.get(pair_of(metric), {})
                    ok = True
                    for key in ("primary", "secondary"):
                        want, got = metric[key], row.get(key, {})
                        value = want["value"]
                        ok &= all(got.get(k) == want[k] for k in ("name", "unit", "status"))
                        ok &= "value" in got and near(got["value"], number(value) if value is not None else None)
                        if key == "secondary":
                            ok &= got.get("operator") == want["operator"] and got.get("limit") == want["limit"]
                            ok &= "meets_limit" in got and got["meets_limit"] is want["meets_limit"]
                    totals["metrics_matched"] += int(ok)
                    v.check(ok, "reasoning", f"Metric mismatch {pair_of(metric)}")
                def comparisons(plan):
                    return Counter((x["status"], x["comparison_id"],
                                    tuple(sorted(x["arms"])) if x["status"] == "analyzed" else ())
                                   for x in plan["comparisons"])
                totals["comparisons_match"] = comparisons(actual) == comparisons(expected)
                totals["creative_coverage"] = (not expected["creative_recommendations"]
                                               or bool(actual["creative_recommendations"]))
                v.check(totals["comparisons_match"], "reasoning", "Comparison roles or recorded arms differ")
                v.check(totals["creative_coverage"], "reasoning", "Expected creative recommendation absent")
                v.tested.extend(["allocation map and balance", "metric pairs", "comparison roles", "creative presence"])
            except BAD_INPUT as exc:
                v.check(False, "reasoning", f"Malformed sample output ({type(exc).__name__})")
        results.append({**v.result(), **totals, "split": "locked" if r["campaign_id"] in LOCKED else "development"})
    return results


def write_report(report_path, results, summary=None):
    path = Path(report_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter(x["verdict"] for x in results)
    lines = ["# Independent campaign audit", "", *([summary, ""] if summary else []),
             f"Checked {len(results)} requests. {counts['PASS']} PASS, {counts['REVIEW']} REVIEW, {counts['FAIL']} FAIL.",
             "", "PASS covers the named checks. REVIEW marks unresolved judgments. FAIL indicates a detected error. "
             "This is a local evaluation. It does not estimate a challenge score or certify every sentence of prose.",
             "", "| Case | Verdict | Observed steps | Checks | Findings and remaining review |",
             "| --- | --- | --- | --- | --- |"]
    for r in results:
        errors = [f"{key}: {item}" for key, items in r["findings"].items() for item in items]
        details = errors + r["unchecked"] or ["No discrepancy in tested obligations"]
        cells = [r["case_id"], r["verdict"], ". ".join(r["steps"]), ", ".join(r["tested"]), ". ".join(details)]
        lines.append("| " + " | ".join(" ".join(x.split()).replace("|", r"\|") for x in cells) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def read_trace(path):
    try:
        trace = strict_json(path.read_text(encoding="utf-8"))
        return trace if isinstance(trace, dict) else None
    except (OSError, ValueError):
        return None


def check_plan(v, snapshot, plan, trace, *, from_csv=True):
    try:
        audit_case(v, snapshot, plan, trace, from_csv=from_csv)
    except BAD_INPUT as exc:
        v.check(False, "reasoning", f"Incomplete or invalid plan/trace field ({type(exc).__name__}: {str(exc)[:80]})")
        v.review("Audit stopped at malformed field")


def evaluate(dataset_dir, csv_path, traces_path, report_path, *, requests=None):
    dataset = Path(dataset_dir)
    rows = read_requests(requests or dataset / "marketing_requests.csv")
    plans, checks = parse_output(csv_path, rows)
    archive = Archive(dataset)
    results = []
    for req in rows:
        cid = req["case_id"]
        v = checks[cid]
        if cid in plans:
            snapshot = Snapshot(archive, req)
            trace = read_trace(Path(traces_path) / f"{cid}.json")
            check_plan(v, snapshot, plans[cid], trace)
        results.append(v.result())
    write_report(report_path, results)
    return results


def evaluate_run(dataset_dir, run_dir, report_path, requests=None):
    """Audit a manifest selection, including failed pilots, without ever reconstructing a CSV."""
    dataset, run = Path(dataset_dir), Path(run_dir)
    manifest = strict_json((run / "manifest.json").read_text(encoding="utf-8"))
    ids = manifest["case_ids"]
    if not ids or len(ids) != len(set(ids)) or len(ids) != manifest.get("request_count", len(ids)):
        raise ValueError("Invalid manifest case coverage")
    supplied_hash = manifest.get("inputs", {}).get("requests_sha256")
    sources = [Path(requests)] if requests else [dataset / "marketing_requests.csv", dataset / "sample_marketing_requests.csv"]
    inputs = {}
    for path in sources:
        if path.is_file() and (not supplied_hash or sha256(path.read_bytes()).hexdigest() == supplied_hash):
            inputs.update({r["case_id"]: r for r in read_requests(path)})
    if not set(ids) <= inputs.keys():
        raise ValueError("Manifest selection or input hash does not match original requests")
    rows = [inputs[cid] for cid in ids]
    # Only read the local output of this run. Never follow arbitrary paths from manifest data.
    output = run / "output.csv"
    if manifest.get("full_scored") and not output.exists():
        output = dataset.parent / "output.csv"
    csv_available = output.is_file()
    if csv_available:
        plans, checks = parse_output(output, rows)
    else:
        plans, checks = {}, {cid: Verdict(cid) for cid in ids}
    traces = {cid: read_trace(run / "traces" / f"{cid}.json") for cid in ids}
    attempted = sum((run / "traces" / f"{cid}.json").is_file() for cid in ids)
    completed = sum(bool(t and t.get("run_status", "complete") == "complete" and t.get("plan"))
                    for t in traces.values())
    complete = (manifest.get("status") == "complete" and completed == len(ids)
                and csv_available and all(not v.findings["decision"] for v in checks.values()))
    digest = manifest.get("output_sha256")
    checksum_ok = not digest or (csv_available and sha256(output.read_bytes()).hexdigest() == digest)
    complete = complete and checksum_ok and completed == manifest.get("completed_count", completed)
    summary = (f"Run {'COMPLETE' if complete else 'INCOMPLETE'}. "
               f"{completed}/{attempted} attempted cases completed. {attempted}/{len(ids)} manifest cases attempted. "
               + (f"Checked {len(plans)} CSV records against the explicit manifest selection." if csv_available
                  else "No CSV available. Only recorded trace plans were audited."))
    archive = Archive(dataset)
    results = []
    for req in rows:
        cid = req["case_id"]
        v, trace = checks[cid], traces[cid]
        snapshot = Snapshot(archive, req)
        v.check(checksum_ok, "decision", "CSV checksum disagrees with run manifest")
        v.check(completed == manifest.get("completed_count", completed), "evidence",
                "Completed trace count disagrees with manifest")
        if not complete:
            v.review("Incomplete run" + (" without CSV" if not csv_available else ""))
        if not trace or not trace.get("plan") or trace.get("run_status") == "failed":
            v.check(False, "decision", "Missing completed plan in trace")
            if trace:
                v.check(trace.get("request") == req, "evidence", "Trace request mismatch")
                errors = trace.get("errors", [])
                failures = [e["error"] for e in errors if isinstance(e, dict) and e.get("stage") == "run"
                            and isinstance(e.get("error"), str)]
                v.steps.append(f"{len(trace.get('tool_events', []))} tool events, {len(errors)} recorded errors")
                if failures:
                    v.steps.append("Run failure " + ", ".join(failures))
                try:
                    check_claims(v, snapshot, None, trace)
                except BAD_INPUT:
                    v.review("Incomplete tool evidence")
            else:
                v.check(False, "evidence", "Missing or malformed trace")
        elif csv_available and cid in plans:
            check_plan(v, snapshot, plans[cid], trace)
        else:
            check_plan(v, snapshot, trace["plan"], trace, from_csv=False)
        results.append({**v.result(), "run_complete": complete, "completed": completed,
                        "attempted": attempted, "requested": len(ids), "csv_available": csv_available})
    write_report(report_path, results, summary)
    return results


def main(argv=None):
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, default=root / "dataset")
    parser.add_argument("--requests", type=Path)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--evaluation-dir", type=Path)
    parser.add_argument("--audit-run", action="store_true", help="Audit manifest case IDs and recorded plans, including incomplete pilots")
    parser.add_argument("--compare-samples", action="store_true", help="Also compare this sample run to worked plans")
    args = parser.parse_args(argv)
    report = (args.evaluation_dir or (args.run_dir / "evaluation" if args.audit_run else Path(__file__).parent)) / "evaluation.md"
    if args.audit_run:
        if args.output or args.compare_samples:
            parser.error("--audit-run reads the run's own output and manifest. Do not combine with --output or --compare-samples.")
        results = evaluate_run(args.dataset_dir, args.run_dir, report, requests=args.requests)
        run = results[0]
        print(f"{'Complete' if run['run_complete'] else 'Incomplete'} run, "
              f"{run['completed']}/{run['attempted']} completed/attempted, {run['requested']} requested. "
              f"{dict(Counter(x['verdict'] for x in results))} -> {report}")
        return int(not run["run_complete"] or any(x["verdict"] == "FAIL" for x in results))
    args.output = args.output or root / "output.csv"
    requests = args.requests
    if args.compare_samples:
        requests = requests or args.dataset_dir / "sample_marketing_requests.csv"
    results = evaluate(args.dataset_dir, args.output, args.run_dir / "traces", report, requests=requests)
    print(f"Independent audit {dict(Counter(x['verdict'] for x in results))} -> {report}")
    if args.compare_samples:
        summary = compare_samples(args.dataset_dir, args.output)
        for split in ("development", "locked"):
            rows = [x for x in summary if x["split"] == split]
            print(f"{split}: {sum(x['allocation_match'] for x in rows)}/{len(rows)} allocations, "
                  f"{sum(x['metrics_matched'] for x in rows)}/{sum(x['metrics_expected'] for x in rows)} metric pairs, "
                  f"{sum(x['comparisons_match'] for x in rows)}/{len(rows)} comparison structures")
    return int(any(x["verdict"] == "FAIL" for x in results))


if __name__ == "__main__":
    raise SystemExit(main())
