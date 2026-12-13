"""Run and audit a bounded campaign pilot."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing, suppress
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path

if __package__:
    from . import main as runner
    from .evaluation import evaluate_run
    from .evidence import load_requests
    from .runtime import (
        BudgetExceeded, LEDGER_NAME, ResponsesClient, RuntimeConfig, _atomic_write,
        atomic_write_json, file_sha256, write_usage_report,
    )
else:
    import main as runner
    from evaluation import evaluate_run
    from evidence import load_requests
    from runtime import (
        BudgetExceeded, LEDGER_NAME, ResponsesClient, RuntimeConfig, _atomic_write,
        atomic_write_json, file_sha256, write_usage_report,
    )


CASE_IDS = ("case_01", "case_12", "case_34", "case_636")
REPRESENTATIVE_SCORED_CASES = (
    "case_323", "case_161", "case_470", "case_442", "case_642",
    "case_459", "case_68", "case_71", "case_397", "case_513",
)
MODELS = (("luna", "gpt-6-luna", 2), ("sol", "gpt-6.2-sol", 1))
MAX_TOTAL = Decimal("1.50")
MAX_REPRESENTATIVE_TOTAL = Decimal("2.00")
NANODOLLAR = Decimal("0.000000001")


def _approved_total(value: str) -> Decimal:
    try:
        total = Decimal(value)
        if total.is_finite() and 3 * NANODOLLAR <= total <= MAX_REPRESENTATIVE_TOTAL:
            return total.quantize(NANODOLLAR, rounding=ROUND_DOWN)
    except InvalidOperation:
        pass
    raise argparse.ArgumentTypeError("must be a finite positive ceiling of at most $2.00")


def _run_model(pair_dir: Path, dataset: Path, requests: Path, label: str, model: str,
               workers: int, ceiling: Decimal, sources: dict, inputs: dict, *,
               case_ids: tuple[str, ...] = CASE_IDS, max_calls: int = 120, continue_on_case_error: bool = False,
               validated: bool = False) -> dict:
    run_dir = pair_dir / label
    arguments = [
        "--mode", "hybrid", "--dataset-dir", str(dataset), "--requests", str(requests),
        "--run-dir", str(run_dir), "--model", model, "--reasoning-effort", "medium",
        "--max-cost-usd", format(ceiling, "f"), "--max-rounds", "16", "--max-calls", str(max_calls),
        "--workers", str(workers), "--require-model-listed",
    ]
    if continue_on_case_error:
        arguments.append("--continue-on-case-error")
    if validated:
        arguments.extend(("--judge-model", "gpt-6.2-sol", "--repair-model", "gpt-6.2-sol",
                          "--max-review-repairs", "1", "--max-output-tokens", "8192"))
    for case_id in case_ids:
        arguments.extend(("--case-id", case_id))

    result = {
        "model": model, "reasoning_effort": "medium", "workers": workers,
        "ceiling_usd": float(ceiling), "run_dir": label, "run_status": "failed",
        "requested": len(case_ids), "completed": 0, "attempted": 0,
        "evaluation_status": "unavailable", "verdicts": {},
    }
    result["run_exit_code"] = runner.main(arguments)
    manifest_path = run_dir / runner.MANIFEST_NAME
    if not manifest_path.is_file():
        return result
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    result.update(
        manifest=str(manifest_path.relative_to(pair_dir)),
        run_status=manifest["status"], completed=manifest["completed_count"],
        attempted=sum((run_dir / "traces" / f"{case_id}.json").is_file() for case_id in case_ids),
        model_listed=manifest.get("model_listed"), failure_type=manifest.get("failure_type"),
    )
    if manifest.get("sources") != sources or manifest.get("inputs") != inputs or manifest.get("case_ids") != list(case_ids):
        result.update(run_status="failed", failure_type="PilotFingerprintMismatch")

    report = run_dir / "evaluation.md"
    try:
        verdicts = evaluate_run(dataset, run_dir, report, requests=requests)
        by_case = {row["case_id"]: row["verdict"] for row in verdicts}
        if len(verdicts) != len(case_ids) or set(by_case) != set(case_ids):
            raise ValueError("Independent audit has incomplete case coverage")
    except Exception as error:
        result.update(evaluation_status="failed", evaluation_failure=type(error).__name__)
    else:
        result.update(
            evaluation_status="complete",
            audit_run_complete=all(row["run_complete"] for row in verdicts),
            verdicts=dict(Counter(row["verdict"] for row in verdicts)),
            verdicts_by_case=by_case,
            evaluation_report=str(report.relative_to(pair_dir)),
        )

    ledger = run_dir / LEDGER_NAME
    if ledger.is_file():
        result["usage_ledger"] = str(ledger.relative_to(pair_dir))
        usage = run_dir / "usage_report.md"
        if not usage.is_file() and result["attempted"]:
            write_usage_report(run_dir, usage, result["attempted"])
        if usage.is_file():
            result["usage_report"] = str(usage.relative_to(pair_dir))
    return result


def _print_summary(results: list[dict], registry: Path) -> None:
    for result in results:
        counts = ", ".join(f"{label} {count}" for label, count in sorted(result["verdicts"].items()))
        print(f"{result['model']} {result['run_status']}, {result['completed']}/{result['requested']} complete, "
              f"{counts or 'evaluation ' + result['evaluation_status']}")
    print(f"Pilot registry: {registry}")


def _paired(args, pair_dir: Path, dataset: Path) -> int:
    requests = dataset / "sample_marketing_requests.csv"
    registry_path = pair_dir / "registry.json"
    sources, inputs = runner._sources(), runner._inputs(dataset, requests)
    first_ceiling = (args.max_cost_usd / 3).quantize(NANODOLLAR, rounding=ROUND_DOWN)
    ceilings = (first_ceiling, args.max_cost_usd - first_ceiling)
    results = []
    registry = {
        "status": "running", "case_ids": list(CASE_IDS), "ceiling_usd": float(args.max_cost_usd),
        "sources": sources, "inputs": inputs, "runs": results,
    }
    atomic_write_json(registry_path, registry)

    try:
        for (label, model, workers), ceiling in zip(MODELS, ceilings, strict=True):
            if sources != runner._sources() or inputs != runner._inputs(dataset, requests):
                raise runner.RunError("Pilot source or inputs changed. Further model runs were stopped.")
            result = _run_model(pair_dir, dataset, requests, label, model, workers, ceiling, sources, inputs)
            results.append(result)
            atomic_write_json(registry_path, registry)
            if result["run_exit_code"] == 130:
                raise KeyboardInterrupt
        if sources != runner._sources() or inputs != runner._inputs(dataset, requests):
            raise runner.RunError("Pilot source or inputs changed during the run.")
        registry["status"] = "complete" if all(
            result["run_exit_code"] == 0 and result["run_status"] == "complete"
            and result["evaluation_status"] == "complete" for result in results
        ) else "failed"
    except (Exception, KeyboardInterrupt) as error:
        registry["status"] = "failed"
        registry["failure_type"] = type(error).__name__
        message = str(error) if isinstance(error, runner.RunError) else "Pilot interrupted or could not continue."
        print(message, file=sys.stderr)
    finally:
        atomic_write_json(registry_path, registry)
        _print_summary(results, registry_path)
    return 0 if registry["status"] == "complete" else 1


def _select_representative(dataset: Path, destination: Path) -> tuple[list[dict], dict, dict]:
    sources = {
        "sample_marketing_requests.csv": CASE_IDS,
        "marketing_requests.csv": REPRESENTATIVE_SCORED_CASES,
    }
    hashes, origins, selected = {}, {}, []
    for name, case_ids in sources.items():
        path = dataset / name
        hashes[name] = file_sha256(path)
        original = load_requests(path)
        rows = {row["case_id"]: row for row in original}
        if len(rows) != len(original) or not set(case_ids) <= rows.keys():
            raise runner.RunError("Representative case selection does not match the kickoff request files.")
        if file_sha256(path) != hashes[name]:
            raise runner.RunError("Kickoff requests changed during pilot selection.")
        for case_id in case_ids:
            selected.append(rows[case_id])
            origins[case_id] = name
    if len(origins) != len(selected) or any(row.keys() != selected[0].keys() for row in selected):
        raise runner.RunError("Representative request records have overlapping IDs or incompatible columns.")

    with destination.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(selected[0]), quoting=csv.QUOTE_ALL, lineterminator="\n")
        writer.writeheader()
        writer.writerows(selected)
    return selected, hashes, origins


def _new_semantic_judge(dataset: Path, client: ResponsesClient):
    if __package__:
        from .evaluation.judge import SemanticJudge
    else:
        from evaluation.judge import SemanticJudge
    return SemanticJudge(dataset, client)


def _judge_stage(pair_dir: Path, dataset: Path, requests: list[dict], ceiling: Decimal, sources: dict,
                 verify_inputs) -> dict:
    stage = pair_dir / "semantic_judge"
    luna = pair_dir / "luna"
    path = stage / runner.MANIFEST_NAME
    luna_manifest = luna / runner.MANIFEST_NAME
    fingerprint = json.loads(luna_manifest.read_text(encoding="utf-8")).get("fingerprint") if luna_manifest.is_file() else None
    started = time.monotonic()
    state = {
        "status": "running", "model": "gpt-6.2-sol", "reasoning_effort": "medium", "ceiling_usd": float(ceiling),
        "model_listed": None, "source_snapshot": runner.SOURCE_SNAPSHOT, "sources": sources,
        "manifest": str(path.relative_to(pair_dir)), "case_results": {}, "verdicts": {},
    }
    cases = state["case_results"]
    eligible = []
    for request in requests:
        case_id = request["case_id"]
        trace_path = luna / "traces" / f"{case_id}.json"
        try:
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            cases[case_id] = {"status": "planner_not_attempted"}
            continue
        except (OSError, ValueError, UnicodeError):
            cases[case_id] = {"status": "planner_artifact_error", "error": "UnreadablePlannerTrace"}
            continue
        if not isinstance(trace, dict):
            cases[case_id] = {"status": "planner_artifact_error", "error": "InvalidPlannerTrace"}
        elif trace.get("run_status") == "failed":
            cases[case_id] = {"status": "planner_failed"}
        elif (not fingerprint or trace.get("run_status") != "complete"
              or runner._reusable_plan(luna, request, runner._case_fingerprint(fingerprint, request)) is None):
            cases[case_id] = {"status": "planner_artifact_error", "error": "InvalidCompletedTrace"}
        else:
            cases[case_id] = {"status": "pending"}
            eligible.append((request, trace))

    state["eligible_count"] = len(eligible)
    state["attempted_count"] = 0
    runner._prepare_snapshot(stage, sources)

    def progress():
        state["completed_count"] = sum(case["status"] == "complete" for case in cases.values())
        state["error_count"] = sum(case["status"] == "judge_error" for case in cases.values())
        state["case_statuses"] = dict(Counter(case["status"] for case in cases.values()))
        state["runtime_seconds"] = round(time.monotonic() - started, 3)
        atomic_write_json(path, state)

    progress()
    try:
        if eligible:
            runner._prepare_snapshot(luna, sources, resume=True)
            verify_inputs()
            config = RuntimeConfig(
                model=state["model"], reasoning_effort=state["reasoning_effort"], max_calls=20, max_cost_usd=float(ceiling),
                max_output_tokens=4096, env_path=str(runner.ROOT / ".env"),
            )
            client = ResponsesClient(config, stage)
            state["model_listed"] = config.model in client.list_models()
            if not state["model_listed"]:
                raise runner.RunError("The semantic judge model is absent from this account's model list.")
            judge = _new_semantic_judge(dataset, client)
            for request, trace in eligible:
                verify_inputs()
                case_id = request["case_id"]
                try:
                    state["attempted_count"] += 1
                    critique = judge.judge(request, trace)
                    verdict = critique["verdict"]
                    if critique["case_id"] != case_id or verdict not in {"PASS", "REVIEW", "FAIL"}:
                        raise ValueError("Invalid semantic judge result")
                    output = stage / "cases" / f"{case_id}.json"
                    atomic_write_json(output, critique)
                except Exception as error:
                    cases[case_id] = {"status": "judge_error", "error": type(error).__name__}
                    if isinstance(error, BudgetExceeded):
                        raise
                else:
                    cases[case_id] = {"status": "complete", "verdict": verdict, "result": str(output.relative_to(pair_dir))}
                progress()
        state["status"] = "failed" if any(case["status"] in {"judge_error", "planner_artifact_error"}
                                           for case in cases.values()) else (
            "complete" if eligible else "skipped"
        )
    except (Exception, KeyboardInterrupt) as error:
        state.update(status="failed", failure_type=type(error).__name__)
        for case in cases.values():
            if case["status"] == "pending":
                case["status"] = "judge_not_attempted"
        if isinstance(error, KeyboardInterrupt):
            state["interrupted"] = True
    finally:
        state["verdicts"] = dict(Counter(case["verdict"] for case in cases.values() if "verdict" in case))
        if state["attempted_count"]:
            usage = stage / "usage_report.md"
            try:
                write_usage_report(stage, usage, state["attempted_count"])
            except (OSError, ValueError, sqlite3.Error) as error:
                state.update(status="failed", usage_failure=type(error).__name__)
            else:
                state["usage_report"] = str(usage.relative_to(pair_dir))
        progress()
    return state


def _embedded_reviews(pair_dir: Path, requests: list[dict]) -> dict:
    run_dir = pair_dir / "luna"
    manifest_path = run_dir / runner.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    fingerprint = manifest.get("fingerprint")
    cases = {}
    for request in requests:
        case_id = request["case_id"]
        path = run_dir / "traces" / f"{case_id}.json"
        try:
            trace = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            cases[case_id] = {"status": "planner_not_attempted"}
            continue
        except (OSError, ValueError):
            cases[case_id] = {"status": "planner_artifact_error", "error": "UnreadablePlannerTrace"}
            continue
        if not isinstance(trace, dict):
            cases[case_id] = {"status": "planner_artifact_error", "error": "InvalidPlannerTrace"}
            continue
        reviewed = trace.get("semantic_review")
        failed = trace.get("run_status") == "failed"
        valid_review = (isinstance(reviewed, dict) and reviewed.get("case_id") == case_id
                        and reviewed.get("verdict") in {"PASS", "REVIEW", "FAIL"})
        result = {"trace": str(path.relative_to(pair_dir)), "repair_attempted": trace.get("planning_attempt") == 2}
        if failed and valid_review:
            result.update(status="complete", verdict=reviewed["verdict"], plan_status="failed")
        elif failed:
            errors = trace.get("errors")
            failure = errors[-1] if isinstance(errors, list) and errors and isinstance(errors[-1], dict) else {}
            status = {"semantic_judge": "judge_error", "repair": "repair_error"}.get(failure.get("activity"), "planner_failed")
            result.update(status=status, error=failure.get("error"))
        elif (valid_review and fingerprint and runner._reusable_plan(
            run_dir, request, runner._case_fingerprint(fingerprint, request), require_review=True
        ) is not None):
            result.update(status="complete", verdict=reviewed["verdict"], plan_status="complete")
        else:
            result.update(status="planner_artifact_error", error="InvalidReviewedTrace")
        cases[case_id] = result

    verdicts = Counter(case["verdict"] for case in cases.values() if "verdict" in case)
    counts = Counter(case["status"] for case in cases.values())
    attempted = counts["complete"] + counts["judge_error"] + counts["repair_error"]
    status = "complete" if counts["complete"] == len(requests) else "failed" if manifest else "skipped"
    return {
        "status": status, "model": "gpt-6.2-sol", "embedded": True,
        "manifest": str(manifest_path.relative_to(pair_dir)), "case_results": cases, "verdicts": dict(verdicts),
        "eligible_count": attempted, "attempted_count": attempted, "completed_count": counts["complete"],
        "error_count": counts["judge_error"], "case_statuses": dict(counts),
        "repair_attempts": sum(case.get("repair_attempted", False) for case in cases.values()),
    }


def _representative_usage(pair_dir: Path, request_count: int, *, validated: bool = False) -> dict:
    """Report actual attempts from the fresh stage ledgers under one denominator."""
    attempts = Counter()
    with tempfile.TemporaryDirectory(prefix="campaign-usage-") as temp:
        combined = Path(temp) / LEDGER_NAME
        with closing(sqlite3.connect(combined)) as target, target:
            target.executescript("""
                CREATE TABLE attempts (id INTEGER PRIMARY KEY, endpoint TEXT, model TEXT, reserved_nanos INTEGER);
                CREATE TABLE outcomes (attempt_id INTEGER PRIMARY KEY, model TEXT, status TEXT,
                                       usage_json TEXT, cost_nanos INTEGER);
            """)
            for label in ("luna", "semantic_judge"):
                ledger = pair_dir / label / LEDGER_NAME
                if not ledger.is_file():
                    continue
                with closing(sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)) as source:
                    for row in source.execute("""
                        SELECT a.endpoint, a.model, a.reserved_nanos, o.model, o.status, o.usage_json, o.cost_nanos
                        FROM attempts a LEFT JOIN outcomes o ON o.attempt_id = a.id ORDER BY a.id
                    """):
                        endpoint, model, reserved, returned_model, status, usage, cost = row
                        attempts[endpoint] += 1
                        inserted = target.execute("INSERT INTO attempts VALUES (NULL, ?, ?, ?)", (endpoint, model, reserved))
                        if status is not None:
                            target.execute("INSERT INTO outcomes VALUES (?, ?, ?, ?, ?)",
                                           (inserted.lastrowid, returned_model, status, usage, cost))
        report = pair_dir / "usage_report.md"
        write_usage_report(temp, report, request_count)
    counts = ", ".join(f"{endpoint} {count}" for endpoint, count in sorted(attempts.items()))
    scope = "in the shared run ledger" if validated else "across planner and judge ledgers"
    _atomic_write(report, report.read_text(encoding="utf-8") +
                  f"- All provider attempts {scope} totaled {sum(attempts.values())}.\n" +
                  (f"- Attempts by provider endpoint were {counts}.\n" if counts else ""))
    return {
        "report": "usage_report.md", "selected_requests": request_count,
        "provider_attempts": sum(attempts.values()), "attempts_by_endpoint": dict(attempts),
    }


def _representative(args, pair_dir: Path, dataset: Path) -> int:
    selected_path = pair_dir / "selected_requests.csv"
    requests, original_hashes, origins = _select_representative(dataset, selected_path)
    ids = tuple(request["case_id"] for request in requests)
    sources, inputs = runner._sources(), runner._inputs(dataset, selected_path)
    registry_path = pair_dir / "registry.json"
    luna_budget = (args.max_cost_usd / 4).quantize(NANODOLLAR, rounding=ROUND_DOWN)
    judge_budget = args.max_cost_usd - luna_budget
    results = []
    registry = {
        "suite": "representative", "validated": args.validated, "status": "running",
        "case_ids": list(ids), "ceiling_usd": float(args.max_cost_usd),
        "selected_requests": selected_path.name, "original_request_hashes": original_hashes, "case_origins": origins,
        "sources": sources, "inputs": inputs, "runs": results,
        "limits": [
            "This selected suite measures coverage of specific obligations across 14 requests.",
            "Persistent semantic FAIL blocks CSV publication." if args.validated else
            "Semantic verdicts are critiques. The planner's output and independent audit remain authoritative records.",
            "Token and cost averages divide all recorded model usage by the 14 selected requests.",
        ],
    }

    def verify_inputs():
        if (sources != runner._sources() or inputs != runner._inputs(dataset, selected_path)
                or any(file_sha256(dataset / name) != hashed for name, hashed in original_hashes.items())):
            raise runner.RunError("Representative pilot source or inputs changed. Further model calls were stopped.")

    atomic_write_json(registry_path, registry)
    try:
        verify_inputs()
        planning_ceiling = args.max_cost_usd if args.validated else luna_budget
        luna = _run_model(pair_dir, dataset, selected_path, "luna", "gpt-6-luna", 2, planning_ceiling, sources, inputs,
                          case_ids=ids, max_calls=250, continue_on_case_error=True, validated=args.validated)
        results.append(luna)
        atomic_write_json(registry_path, registry)
        if luna["run_exit_code"] == 130:
            raise KeyboardInterrupt
        if luna.get("failure_type") == "PilotFingerprintMismatch":
            raise runner.RunError("Luna manifest does not match the selected pilot inputs or sources.")
        verify_inputs()
        judgement = (_embedded_reviews(pair_dir, requests) if args.validated else
                     _judge_stage(pair_dir, dataset, requests, judge_budget, sources, verify_inputs))
        registry["semantic_judge"] = judgement
        verify_inputs()
        registry["status"] = "complete" if (
            luna["run_exit_code"] == 0 and luna["run_status"] == "complete" and luna["evaluation_status"] == "complete"
            and luna["audit_run_complete"]
            and judgement["status"] == "complete"
        ) else "failed"
    except (Exception, KeyboardInterrupt) as error:
        registry.update(status="failed", failure_type=type(error).__name__)
        print(str(error) if isinstance(error, runner.RunError) else "Representative pilot could not continue.", file=sys.stderr)
    finally:
        offline = results[0].get("verdicts_by_case", {}) if results else {}
        semantic = registry.get("semantic_judge", {}).get("case_results", {})
        registry["groups"] = {}
        for group, group_ids in (("regression", CASE_IDS), ("scored", REPRESENTATIVE_SCORED_CASES)):
            critiques = [semantic[case_id] for case_id in group_ids if case_id in semantic]
            registry["groups"][group] = {
                "case_ids": list(group_ids),
                "independent_verdicts": dict(Counter(offline[case_id] for case_id in group_ids if case_id in offline)),
                "semantic_verdicts": dict(Counter(case["verdict"] for case in critiques if case["status"] == "complete")),
                "case_statuses": dict(Counter(case["status"] for case in critiques)),
            }
        try:
            registry["usage"] = _representative_usage(pair_dir, len(ids), validated=args.validated)
        except (OSError, ValueError, sqlite3.Error) as error:
            registry["usage"] = {"status": "failed", "failure_type": type(error).__name__}
            registry["status"] = "failed"
        atomic_write_json(registry_path, registry)
        _print_summary(results, registry_path)
        if "semantic_judge" in registry:
            judgement = registry["semantic_judge"]
            print(f"{judgement['model']} semantic judge {judgement['status']}, "
                  f"{judgement['completed_count']}/{judgement['eligible_count']} critiques complete, "
                  f"{judgement['error_count']} judge errors")
    return 0 if registry["status"] == "complete" else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("paired", "representative"), default="paired")
    parser.add_argument("--validated", action="store_true",
                        help="Review and repair within one shared representative pilot budget.")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--max-cost-usd", type=_approved_total, required=True,
                        help="Approved ceiling for the entire suite. Lower totals reduce stage ceilings proportionally.")
    args = parser.parse_args(argv)
    if args.suite == "paired" and args.max_cost_usd > MAX_TOTAL:
        parser.error("The paired suite ceiling is at most $1.50.")
    if args.validated and args.suite != "representative":
        parser.error("--validated requires --suite representative.")
    if args.suite == "representative" and not args.validated and args.max_cost_usd < 4 * NANODOLLAR:
        parser.error("The ceiling is below the minimum precision for two stage budgets.")
    pair_dir = args.run_dir.resolve()
    dataset = (runner.ROOT / "dataset").resolve()
    registry_path = pair_dir / "registry.json"
    try:
        if runner._in_kickoff_data(pair_dir, dataset) or (
            pair_dir.exists() and (not pair_dir.is_dir() or any(pair_dir.iterdir()))
        ):
            raise FileExistsError
        pair_dir.mkdir(parents=True, exist_ok=True)
        with registry_path.open("x", encoding="utf-8") as stream:
            json.dump({"suite": args.suite, "status": "preparing"}, stream)
    except OSError:
        print("Choose a fresh writable pilot directory outside the kickoff dataset.", file=sys.stderr)
        return 1
    try:
        return _representative(args, pair_dir, dataset) if args.suite == "representative" else _paired(args, pair_dir, dataset)
    except (OSError, ValueError, runner.RunError) as error:
        with suppress(OSError, ValueError):
            if json.loads(registry_path.read_text(encoding="utf-8")) == {"suite": args.suite, "status": "preparing"}:
                atomic_write_json(registry_path, {"suite": args.suite, "status": "failed", "failure_type": type(error).__name__})
        print("Could not prepare or record the pilot artifacts.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
