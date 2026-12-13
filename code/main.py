"""Run campaign plans, record evidence traces, and publish complete allocations."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

if __package__:
    from .agent import DECISION_SCHEMA, PROMPT_VERSION, SYSTEM_PROMPT, TOOLS, CampaignAgent
    from .contracts import OUTPUT_HEADER, SCHEMA_VERSION, canonical, digest, validate_plan, write_output
    from .evaluation.judge import SemanticJudge
    from .evidence import EvidenceStore, load_requests
    from .runtime import (
        BudgetExceeded, LEDGER_NAME, ProviderError, ResponsesClient, RuntimeConfig, atomic_write_json,
        canonical_hash, file_sha256, load_checkpoint, save_checkpoint, write_usage_report,
    )
else:
    from agent import DECISION_SCHEMA, PROMPT_VERSION, SYSTEM_PROMPT, TOOLS, CampaignAgent
    from contracts import OUTPUT_HEADER, SCHEMA_VERSION, canonical, digest, validate_plan, write_output
    from evaluation.judge import SemanticJudge
    from evidence import EvidenceStore, load_requests
    from runtime import (
        BudgetExceeded, LEDGER_NAME, ProviderError, ResponsesClient, RuntimeConfig, atomic_write_json,
        canonical_hash, file_sha256, load_checkpoint, save_checkpoint, write_usage_report,
    )


CODE_DIR = Path(__file__).resolve().parent
ROOT = CODE_DIR.parent
MANIFEST_NAME = "manifest.json"
SOURCE_SNAPSHOT = "source_snapshot"
DEFAULT_REPAIR_MODEL = "gpt-6.2-sol"
DATA_TABLES = (
    "case_scopes", "ads", "delivery_report", "outcome_reports", "secondary_reports",
    "ad_limits", "ab_tests", "video_segment_metrics",
)
SMOKE_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


class RunError(RuntimeError):
    """An orchestration error with a fixed, user-facing message."""


class SemanticReviewFailed(RunError):
    """A valid critique found a blocking error in the last plan."""


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("baseline", "hybrid"), default="baseline")
    parser.add_argument("--dataset-dir", type=Path, default=ROOT / "dataset")
    parser.add_argument("--requests", type=Path, help="Request CSV. Defaults to the scored requests.")
    parser.add_argument("--output", type=Path, help="CSV destination for this run.")
    parser.add_argument("--run-dir", type=Path, help="Directory for traces, checkpoints, and usage.")
    parser.add_argument("--case-id", action="append", default=[], help="Select a case ID. Repeat to select multiple.")
    parser.add_argument("--limit", type=_positive_int, help="Keep this many selected cases in request order.")
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=1)
    parser.add_argument("--resume", action="store_true", help="Resume an existing run with the same inputs and settings.")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--reasoning-effort", choices=("none", "low", "medium", "high", "xhigh", "max"), default="low")
    parser.add_argument("--max-output-tokens", type=_positive_int, default=4096)
    parser.add_argument("--max-rounds", type=_positive_int, default=12)
    parser.add_argument("--max-calls", type=_positive_int, help="Ceiling for generation attempts across the run.")
    parser.add_argument("--max-cost-usd", type=float, help="Explicit positive spend ceiling for provider calls.")
    parser.add_argument("--approved-full-run", action="store_true", help="Confirm approval for more than 20 hybrid cases.")
    parser.add_argument("--require-model-listed", action="store_true", help="Check account entitlement before hybrid generation.")
    parser.add_argument("--judge-model", help="Semantically review each hybrid plan with this model before publication.")
    parser.add_argument("--repair-model", help=f"Model for the optional repair pass (default: {DEFAULT_REPAIR_MODEL}).")
    parser.add_argument("--max-review-repairs", type=int, choices=(0, 1), default=1,
                        help="Maximum repair passes per case after semantic review (default: 1).")
    parser.add_argument("--continue-on-case-error", action="store_true",
                        help="Attempt the remaining independent cases after a planning error, within the run limits.")
    parser.add_argument("--smoke", action="store_true", help="Verify model entitlement and one structured response.")
    return parser


def _run_directory(args: argparse.Namespace) -> Path:
    if args.run_dir is not None:
        return args.run_dir.resolve()
    if args.resume:
        raise RunError("--resume requires the original --run-dir.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    mode = "smoke" if args.smoke else args.mode
    return CODE_DIR / "runs" / f"{mode}-{stamp}-{uuid4().hex[:8]}"


def _config(args: argparse.Namespace, request_count: int) -> RuntimeConfig:
    max_cost = args.max_cost_usd
    if max_cost is None or not math.isfinite(max_cost) or max_cost <= 0:
        raise RunError("Hybrid and smoke runs require an explicit positive --max-cost-usd.")
    if request_count > 20 and not args.approved_full_run:
        raise RunError("More than 20 hybrid cases require approval and --approved-full-run.")
    return RuntimeConfig(
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        max_output_tokens=min(args.max_output_tokens, 256) if args.smoke else args.max_output_tokens,
        max_calls=args.max_calls or max(1, request_count * (args.max_rounds + 2)),
        max_cost_usd=max_cost,
        env_path=str(ROOT / ".env"),
    )


def _read_selection(args: argparse.Namespace, dataset: Path) -> tuple[Path, list[dict], bool]:
    scored_path = dataset / "marketing_requests.csv"
    source = (args.requests or scored_path).resolve()
    requests = load_requests(source)
    ids = [request["case_id"] for request in requests]
    if not ids or len(ids) != len(set(ids)) or any(not re.fullmatch(r"case_\d+", value) for value in ids):
        raise RunError("Request CSV must contain unique, valid case IDs.")
    wanted = set(args.case_id)
    if not wanted.issubset(ids):
        raise RunError("A requested case ID is absent from the request CSV.")
    selected = [request for request in requests if not wanted or request["case_id"] in wanted][:args.limit]
    full_scored = len(selected) == 500 and scored_path.is_file() and (
        source == scored_path.resolve() and selected == requests
        or selected == load_requests(scored_path)
    )
    return source, selected, full_scored


def _output_path(args: argparse.Namespace, dataset: Path, run_dir: Path, full_scored: bool) -> Path:
    root_output = ROOT / "output.csv"
    output = (args.output or (root_output if full_scored else run_dir / "output.csv")).resolve()
    if output == root_output.resolve() and not full_scored:
        raise RunError("Only a complete scored run can publish the root output.csv.")
    reserved = {MANIFEST_NAME, "usage.sqlite", "usage_report.md"}
    if _in_kickoff_data(output, dataset) or output.parent == run_dir and output.name in reserved:
        raise RunError("Output would overwrite an input or another run artifact.")
    if any(output.is_relative_to(run_dir / folder) for folder in ("traces", "checkpoints", "creative_cache", SOURCE_SNAPSHOT)):
        raise RunError("Output would overwrite an input or another run artifact.")
    return output


def _in_kickoff_data(path: Path, dataset: Path) -> bool:
    return path.is_relative_to(dataset) or path.is_relative_to((ROOT / "dataset").resolve())


def _inputs(dataset: Path, requests_path: Path) -> dict:
    files = [dataset / f"{table}.sqlite" for table in DATA_TABLES]
    files.extend((dataset / "campaign_briefs").glob("*.md"))
    files.extend(path for path in (dataset / "media").rglob("*") if path.is_file())
    return {
        "files": {path.relative_to(dataset).as_posix(): file_sha256(path) for path in sorted(files)},
        "requests_sha256": file_sha256(requests_path),
    }


def _source_paths() -> list[Path]:
    paths = list(CODE_DIR.glob("*.py"))
    evaluation = CODE_DIR / "evaluation"
    if not evaluation.is_symlink():
        paths.extend(evaluation.glob("*.py"))
    paths.extend(CODE_DIR / name for name in ("README.md", "requirements.txt", "CONTRACTS.md"))
    return sorted(path for path in paths if not path.name.startswith(".") and not path.is_symlink() and path.is_file())


def _sources() -> dict:
    return {path.relative_to(CODE_DIR).as_posix(): file_sha256(path) for path in _source_paths()}


def _prepare_snapshot(run_dir: Path, sources: dict, *, resume: bool = False) -> None:
    snapshot = run_dir / SOURCE_SNAPSHOT
    if resume:
        try:
            if snapshot.is_symlink() or any(
                (snapshot / name).is_symlink()
                or not (snapshot / name).resolve().is_relative_to(snapshot)
                or file_sha256(snapshot / name) != expected
                for name, expected in sources.items()
            ):
                raise RunError("The source snapshot changed. Use a fresh run directory.")
        except OSError:
            raise RunError("The run source snapshot could not be verified.") from None
        return

    run_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=run_dir, prefix=".snapshot-") as stage:
        staged_snapshot = Path(stage) / SOURCE_SNAPSHOT
        for name, expected in sources.items():
            source = CODE_DIR / name
            if source.is_symlink() or not source.resolve().is_relative_to(CODE_DIR):
                raise RunError("Run source path changed during snapshot creation.")
            raw = source.read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected:
                raise RunError("Run source changed during snapshot creation.")
            target = staged_snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        if sources != _sources():
            raise RunError("Run source changed during snapshot creation.")
        staged_snapshot.rename(snapshot)


def _check_run_directory(run_dir: Path, resume: bool, fingerprint: str) -> None:
    if resume:
        try:
            previous = json.loads((run_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            raise RunError("Resume requires an existing readable run manifest.") from None
        if not isinstance(previous, dict) or previous.get("fingerprint") != fingerprint:
            raise RunError("Run inputs or settings changed. Use a fresh run directory.")
    elif run_dir.is_dir() and any(run_dir.iterdir()):
        raise RunError("Run directory is in use. Choose a fresh directory or resume the original run.")


def _case_fingerprint(fingerprint: str, request: dict) -> str:
    return canonical_hash({"run": fingerprint, "request": request})


def _reusable_plan(run_dir: Path, request: dict, fingerprint: str, *, require_review: bool = False) -> dict | None:
    case_id = request["case_id"]
    trace_path = run_dir / "traces" / f"{case_id}.json"
    checkpoint = load_checkpoint(run_dir / "checkpoints" / f"{case_id}.json", fingerprint)
    if not isinstance(checkpoint, dict):
        return None
    try:
        if file_sha256(trace_path) != checkpoint["trace_sha256"]:
            return None
        trace = json.loads(trace_path.read_text(encoding="utf-8"))
        if require_review:
            review = trace.get("semantic_review")
            if (not isinstance(review, dict) or review.get("case_id") != case_id
                    or review.get("verdict") not in {"PASS", "REVIEW"}):
                return None
        plan = checkpoint["plan"]
        if (
            trace["case_id"] == case_id
            and trace["run_status"] == "complete"
            and trace["case_fingerprint"] == fingerprint
            and trace["plan_digest"] == digest(plan) == digest(trace["plan"])
            and not validate_plan(plan, request)
        ):
            return plan
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError):
        return None
    return None


def _public_failure(error: Exception) -> str:
    if isinstance(error, BudgetExceeded):
        return "Provider call or spend allowance reached."
    if isinstance(error, ProviderError):
        return "Provider request could not be completed."
    if isinstance(error, SemanticReviewFailed):
        return "Final plan failed semantic review."
    return "Case planning or artifact validation failed."


def _failed_attempt_history(trace_path: Path, identity: dict) -> list[dict]:
    """Retain a flat history from a prior failed invocation of this same case."""
    try:
        previous = json.loads(trace_path.read_text(encoding="utf-8"))
        if (not isinstance(previous, dict) or previous.get("run_status") != "failed"
                or previous.get("case_id") != identity["case_id"]
                or previous.get("case_fingerprint") != identity["case_fingerprint"]
                or previous.get("request", identity["request"]) != identity["request"]):
            return []
        earlier = previous.pop("prior_attempts", [])
        history = {}
        for attempt in [*(earlier if isinstance(earlier, list) else []), previous]:
            if (isinstance(attempt, dict) and "prior_attempts" not in attempt
                    and attempt.get("case_id") == identity["case_id"]
                    and attempt.get("case_fingerprint") == identity["case_fingerprint"]):
                history[canonical_hash(attempt)] = attempt
        return list(history.values())
    except (OSError, ValueError, TypeError, RecursionError):
        return []


def _plan_case(agent: CampaignAgent, run_dir: Path, request: dict, case_fingerprint: str, mode: str, *,
               judge=None, repair_agent: CampaignAgent | None = None, max_review_repairs: int = 0, resume: bool = False
               ) -> tuple[dict | None, str | None, bool]:
    case_id = request["case_id"]
    trace_path = run_dir / "traces" / f"{case_id}.json"
    identity = {"case_id": case_id, "as_of": request["as_of"], "mode": mode, "request": request,
                "case_fingerprint": case_fingerprint}
    prior_attempts = _failed_attempt_history(trace_path, identity) if resume else []
    feedback = None
    trace = {}
    stage = "run"
    try:
        for attempt in range(max_review_repairs + 1):
            active_agent = repair_agent if attempt else agent
            trace = {**identity, "errors": []}
            stage = "repair" if attempt else "run"
            if judge is not None:
                trace.update(planner_model=active_agent.client.config.model, planning_attempt=attempt + 1)
            if feedback is None:
                plan = active_agent.plan(request, trace)
            else:
                trace["repair_reasons"] = feedback["repair_reasons"]
                plan = active_agent.plan(request, trace, feedback=feedback)
            if validate_plan(plan, request):
                raise RunError("Agent returned an invalid plan.")
            plan = json.loads(canonical(plan))
            trace.update(**identity, plan=plan, plan_digest=digest(plan), run_status="complete")
            if judge is None:
                break
            stage = "semantic_judge"
            critique = judge.judge(request, trace)
            if critique["case_id"] != case_id or critique["verdict"] not in {"PASS", "REVIEW", "FAIL"}:
                raise RunError("Semantic judge returned an invalid result.")
            trace["semantic_review"] = critique
            reasons = []
            if critique["verdict"] == "FAIL":
                reasons.append("semantic_fail")
            if trace.get("needs_strong_review") is True:
                reasons.append("creative_exclusions_need_strong_review")
            if reasons and attempt < max_review_repairs:
                prior_attempts.append(trace)
                feedback = {**critique, "repair_reasons": reasons}
                continue
            if critique["verdict"] == "FAIL":
                raise SemanticReviewFailed("Final plan failed semantic review.")
            break
        stage = "run"
        if prior_attempts:
            trace["prior_attempts"] = prior_attempts
        atomic_write_json(trace_path, trace)
        save_checkpoint(run_dir / "checkpoints" / f"{case_id}.json", case_fingerprint, {
            "plan": plan,
            "trace_sha256": file_sha256(trace_path),
        })
        return plan, None, False
    except Exception as error:
        reason = _public_failure(error)
        failure = {"stage": "run", "error": type(error).__name__, "message": reason}
        if stage != "run":
            failure["activity"] = stage
        trace.update(**identity, run_status="failed")
        if prior_attempts:
            trace["prior_attempts"] = prior_attempts
        trace.setdefault("errors", []).append(failure)
        try:
            atomic_write_json(trace_path, trace)
        except (TypeError, ValueError):
            atomic_write_json(trace_path, {
                "case_id": case_id, "as_of": request["as_of"], "mode": mode,
                "run_status": "failed", "case_fingerprint": case_fingerprint, "errors": [failure],
            })
        return None, reason, isinstance(error, BudgetExceeded)


def _fill_cases(agent, run_dir, requests, case_fingerprints, plans, failures, workers, mode, progress,
                continue_on_case_error=False, *, judge=None, repair_agent=None, max_review_repairs=0, resume=False):
    remaining = iter(request for request in requests if request["case_id"] not in plans)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        pending = {}

        def queue_one():
            request = next(remaining, None)
            if request is not None:
                case_id = request["case_id"]
                future = executor.submit(_plan_case, agent, run_dir, request, case_fingerprints[case_id], mode,
                                         judge=judge, repair_agent=repair_agent, max_review_repairs=max_review_repairs,
                                         resume=resume)
                pending[future] = case_id

        for _ in range(workers):
            queue_one()
        exhausted = False
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                case_id = pending.pop(future)
                plan, reason, limit_reached = future.result()
                exhausted = exhausted or limit_reached
                if plan is None:
                    failures[case_id] = reason
                else:
                    plans[case_id] = plan
            progress()
            if not exhausted and (mode == "baseline" or not failures or continue_on_case_error):
                for _ in done:
                    queue_one()


def _run_campaigns(args: argparse.Namespace, run_dir: Path, transport=None) -> int:
    dataset = args.dataset_dir.resolve()
    if _in_kickoff_data(run_dir, dataset):
        raise RunError("Run artifacts must be written outside the kickoff data directory.")
    source, requests, full_scored = _read_selection(args, dataset)
    config = _config(args, len(requests)) if args.mode == "hybrid" else None
    judge_config = replace(config, model=args.judge_model) if args.judge_model else None
    max_review_repairs = args.max_review_repairs if judge_config else 0
    repair_config = replace(config, model=args.repair_model or DEFAULT_REPAIR_MODEL) if max_review_repairs else None
    output = _output_path(args, dataset, run_dir, full_scored)
    if output == source:
        raise RunError("Output would overwrite the request CSV.")
    inputs, sources = _inputs(dataset, source), _sources()
    settings = {
        "mode": args.mode, "workers": args.workers, "max_rounds": args.max_rounds,
        "provider": "OpenAI Responses" if config else None,
        "runtime_config": asdict(config) if config else None,
        "judge_model": judge_config.model if judge_config else None,
        "repair_model": repair_config.model if repair_config else None,
        "max_review_repairs": max_review_repairs,
        "require_model_listed": args.require_model_listed,
        "continue_on_case_error": args.continue_on_case_error,
        "python_version": sys.version.split()[0],
    }
    versions = {
        "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
        "strategy_sha256": canonical_hash([SYSTEM_PROMPT, DECISION_SCHEMA, TOOLS, OUTPUT_HEADER]),
    }
    fingerprint = canonical_hash({
        "inputs": inputs, "sources": sources, "requests": requests, "settings": settings, "versions": versions,
    })
    _check_run_directory(run_dir, args.resume, fingerprint)
    _prepare_snapshot(run_dir, sources, resume=args.resume)
    started = time.monotonic()
    ids = [request["case_id"] for request in requests]
    case_fingerprints = {request["case_id"]: _case_fingerprint(fingerprint, request) for request in requests}
    plans = {}
    if args.resume:
        for request in requests:
            case_id = request["case_id"]
            plan = _reusable_plan(run_dir, request, case_fingerprints[case_id], require_review=bool(judge_config))
            if plan is not None:
                plans[case_id] = plan
    failures = {}
    manifest = {
        "fingerprint": fingerprint, "inputs": inputs, "sources": sources, "settings": settings, "versions": versions,
        "source_snapshot": SOURCE_SNAPSHOT,
        "case_ids": ids, "request_count": len(ids), "resumed_count": len(plans), "full_scored": full_scored,
        "output": str(output), "output_sha256": None,
    }

    def progress(status="running"):
        manifest.update(status=status, completed_count=len(plans), failed_cases=failures,
                        runtime_seconds=round(time.monotonic() - started, 3))
        atomic_write_json(run_dir / MANIFEST_NAME, manifest)

    progress()
    try:
        if len(plans) < len(ids):
            store = EvidenceStore(dataset)
            client = ResponsesClient(config, run_dir, transport=transport) if config else None
            if client is not None and args.require_model_listed:
                listed = set(client.list_models())
                manifest["model_listed"] = config.model in listed
                if not manifest["model_listed"]:
                    raise RunError("The requested model is absent from this account's model list.")
                if judge_config:
                    manifest["review_models_listed"] = {c.model: c.model in listed for c in (judge_config, repair_config) if c}
                    if not all(manifest["review_models_listed"].values()):
                        raise RunError("A requested review or repair model is absent from this account's model list.")
                progress()
            agent = CampaignAgent(store, run_dir, client=client, max_rounds=args.max_rounds)
            judge = SemanticJudge(dataset, ResponsesClient(judge_config, run_dir, transport=transport)) if judge_config else None
            repair_agent = (
                CampaignAgent(store, run_dir, client=ResponsesClient(repair_config, run_dir, transport=transport),
                              max_rounds=args.max_rounds)
                if repair_config else None
            )
            _fill_cases(agent, run_dir, requests, case_fingerprints, plans, failures, args.workers, args.mode, progress,
                        continue_on_case_error=args.continue_on_case_error, judge=judge, repair_agent=repair_agent,
                        max_review_repairs=max_review_repairs, resume=args.resume)
        if failures or len(plans) != len(ids):
            for case_id in ids:
                if case_id in failures:
                    print(f"{case_id}: {failures[case_id]}", file=sys.stderr)
            raise RunError(f"Completed {len(plans)}/{len(ids)} cases. CSV publication was blocked.")
        if inputs != _inputs(dataset, source) or sources != _sources():
            raise RunError("Inputs or code changed during the run. CSV publication was blocked.")
        write_usage_report(run_dir, run_dir / "usage_report.md", len(ids))
        write_output(output, [plans[case_id] for case_id in ids], ids)
        manifest["output_sha256"] = file_sha256(output)
    except (Exception, KeyboardInterrupt) as error:
        manifest["failure_type"] = type(error).__name__
        if judge_config and (run_dir / LEDGER_NAME).is_file():
            try:
                write_usage_report(run_dir, run_dir / "usage_report.md", len(ids))
            except Exception as usage_error:
                manifest["usage_failure"] = type(usage_error).__name__
        progress("failed")
        raise
    progress("complete")
    print(f"Published {len(plans)} {args.mode} plans to {output}")
    print(f"Run artifacts: {run_dir}")
    return 0


def _smoke(args: argparse.Namespace, run_dir: Path, transport=None) -> int:
    if args.resume:
        raise RunError("Use a fresh run directory for an API smoke check.")
    if _in_kickoff_data(run_dir, args.dataset_dir.resolve()):
        raise RunError("Run artifacts must be written outside the kickoff data directory.")
    config = _config(args, 0)
    _check_run_directory(run_dir, False, "")
    sources = _sources()
    _prepare_snapshot(run_dir, sources)
    started = time.monotonic()
    manifest = {
        "mode": "smoke", "status": "failed", "case_ids": [], "completed_count": 0,
        "request_count": 0, "output_sha256": None, "runtime_config": asdict(config),
        "model_listed": False, "structured_response_ok": False,
        "sources": sources, "source_snapshot": SOURCE_SNAPSHOT,
        "schema_sha256": canonical_hash(SMOKE_SCHEMA), "usage_request_count": 1,
    }
    manifest["fingerprint"] = canonical_hash({
        "mode": "smoke", "sources": sources, "runtime_config": manifest["runtime_config"],
        "schema_sha256": manifest["schema_sha256"],
    })
    try:
        client = ResponsesClient(config, run_dir, transport=transport)
        manifest["model_listed"] = config.model in client.list_models()
        if not manifest["model_listed"]:
            raise RunError("The requested model is absent from this account's model list.")
        response = client.respond(input='Return the JSON object {"ok":true}.', schema=SMOKE_SCHEMA, purpose="smoke")
        if response.get("parsed") != {"ok": True}:
            raise RunError("The provider did not return the expected structured result.")
        if sources != _sources():
            raise RunError("Run source changed during the smoke check.")
        manifest.update(status="complete", structured_response_ok=True)
    except (Exception, KeyboardInterrupt) as error:
        manifest["failure_type"] = type(error).__name__
        raise
    finally:
        manifest["runtime_seconds"] = round(time.monotonic() - started, 3)
        atomic_write_json(run_dir / MANIFEST_NAME, manifest)
        write_usage_report(run_dir, run_dir / "usage_report.md", 1)
    print("Model entitlement and structured response verified. No campaign cases ran.")
    print(f"Run artifacts: {run_dir}")
    return 0


def main(argv=None, *, transport=None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.judge_model and (args.mode != "hybrid" or args.smoke):
            raise RunError("--judge-model requires campaign planning in hybrid mode.")
        if args.repair_model and (not args.judge_model or not args.max_review_repairs):
            raise RunError("--repair-model requires --judge-model and an enabled repair pass.")
        run_dir = _run_directory(args)
        return _smoke(args, run_dir, transport) if args.smoke else _run_campaigns(args, run_dir, transport)
    except RunError as error:
        print(str(error), file=sys.stderr)
    except KeyboardInterrupt:
        print("Run interrupted. Completed case checkpoints are available for resume.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Run failed ({type(error).__name__}). {_public_failure(error)}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
