"""Verify recorded model decisions and recompose the full scored submission offline.

Supply original hybrid runs in chronological order. Each selected checkpoint is bound
to its original trace, strategy, input files and recorded provider calls. No previous
predictions CSV is consumed. Only comparison count labels may change on recomposition.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

if __package__:
    from . import main as runner, runtime
    from .evaluation import main as audit
else:
    import main as runner
    import runtime
    from evaluation import main as audit

METHOD = "verified_decision_replay"
CASE_COUNT = 500
CRITICAL = ("agent.py", "contracts.py", "evidence.py", "optimizer.py", "runtime.py")


class ReplayError(ValueError):
    """The original run cannot be verified or reproduced."""


def require(condition, message):
    if not condition:
        raise ReplayError(message)


def _path(path):
    return path.relative_to(runner.ROOT).as_posix() if path.is_relative_to(runner.ROOT) else str(path)


def _read(path):
    require(path.is_file() and not path.is_symlink(), f"Missing or linked artifact {path}")
    raw = path.read_bytes()
    return audit.strict_json(raw.decode("utf-8")), sha256(raw).hexdigest()


def _fingerprint(manifest, rows):
    return runtime.canonical_hash(dict(inputs=manifest["inputs"], sources=manifest["sources"],
                                       requests=rows, settings=manifest["settings"], versions=manifest["versions"]))


def _versions():
    return dict(prompt_version=runner.PROMPT_VERSION, schema_version=runner.SCHEMA_VERSION,
                strategy_sha256=runtime.canonical_hash([runner.SYSTEM_PROMPT, runner.DECISION_SCHEMA,
                                                       runner.TOOLS, runner.OUTPUT_HEADER]))


def _source(folder, requests, inputs, sources):
    m, sha = _read(folder / runner.MANIFEST_NAME)
    ids = m["case_ids"]
    require(ids and len(ids) == len(set(ids)) == m["request_count"] and set(ids) <= requests.keys(),
            f"Invalid source request selection in {folder}")
    require(m["inputs"] == inputs, f"Source dataset differs in {folder}")
    require(m["status"] in {"failed", "complete"} and m["settings"]["mode"] == "hybrid"
            and m["settings"].get("judge_model") and not m.get("execution_method"),
            f"Expected an original reviewed hybrid run in {folder}")
    require(_fingerprint(m, [requests[cid] for cid in ids]) == m["fingerprint"],
            f"Source fingerprint mismatch in {folder}")
    require(m["versions"] == _versions() and all(m["sources"].get(k) == sources[k] for k in CRITICAL),
            f"Source strategy or critical module mismatch in {folder}")
    require(m["source_snapshot"] == runner.SOURCE_SNAPSHOT, "Unexpected source snapshot")
    runner._prepare_snapshot(folder, m["sources"], resume=True)
    for name in ("traces", "checkpoints"):
        require(not (folder / name).is_symlink(), f"Linked {name} in {folder}")
    traced = {p.stem for p in (folder / "traces").glob("*.json")}
    checked = {p.stem for p in (folder / "checkpoints").glob("*.json")}
    require(traced <= set(ids) and checked <= traced and len(checked) == m["completed_count"]
            and traced - checked == set(m["failed_cases"]), f"Trace coverage mismatch in {folder}")
    ledger = folder / runtime.LEDGER_NAME
    require(ledger.is_file() and not ledger.is_symlink(), f"Missing source usage ledger in {folder}")
    meta = dict(path=_path(folder), fingerprint=m["fingerprint"], manifest_sha256=sha,
                ledger_sha256=runtime.file_sha256(ledger), versions=m["versions"], status=m["status"],
                attempted_count=len(traced), completed_count=len(checked), selected_count=0)
    return meta, traced, checked


def _combine_ledgers(folders, target):
    """Insert all attempts in source order. Keep null costs, orphan reservations and actual outcomes."""
    require(not target.exists(), "Usage ledger destination already exists")
    responses = {}
    with closing(sqlite3.connect(target)) as out, out:
        out.executescript(runtime._SCHEMA)
        out.execute("PRAGMA foreign_keys=ON")
        out.execute("CREATE TABLE origin (id INTEGER PRIMARY KEY REFERENCES attempts(id), "
                    "source_index INTEGER, source_attempt_id INTEGER, UNIQUE(source_index, source_attempt_id))")
        for index, folder in enumerate(folders):
            path = folder / runtime.LEDGER_NAME
            uri = path.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                db.execute("BEGIN")
                require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                        and not db.execute("PRAGMA foreign_key_check").fetchone(), f"Corrupt ledger in {folder}")
                remap = {}
                for original, *row in db.execute("SELECT * FROM attempts ORDER BY id"):
                    new = out.execute("INSERT INTO attempts VALUES(NULL,?,?,?,?,?)", row).lastrowid
                    remap[original] = new
                    out.execute("INSERT INTO origin VALUES(?,?,?)", (new, index, original))
                for original, *row in db.execute("SELECT * FROM outcomes ORDER BY attempt_id"):
                    require(original in remap, "Outcome without an attempt")
                    out.execute("INSERT INTO outcomes VALUES(?,?,?,?,?,?,?,?,?)", (remap[original], *row))
        for rid, index, purpose, status, model, usage in out.execute(
                "SELECT response_id, source_index, purpose, status, o.model, usage_json "
                "FROM attempts a JOIN origin USING(id) JOIN outcomes o ON o.attempt_id=a.id "
                "WHERE response_id IS NOT NULL"):
            require(rid not in responses, "Duplicate provider response ID across source usage records")
            responses[rid] = (index, purpose, status, model, json.loads(usage) if usage else None)
    return responses


def _verify_responses(trace, index, responses):
    cid = trace["case_id"]
    require(trace.get("model_responses"), f"{cid} missing planner history")
    review = trace["semantic_review"]
    require(review["case_id"] == cid and review["verdict"] in {"PASS", "REVIEW"}
            and not review.get("offline_failures"), f"{cid} lacks a successful original review")
    calls = [(m["id"], "strategy", m) for m in trace["model_responses"]]
    calls.append((review["response_id"], "semantic_judge", review))
    for rid, role, row in calls:
        require(responses.get(rid) == (index, f"{cid}:{role}", "completed", row["model"], row["usage"]),
                f"{cid} original {role} response not corroborated by its ledger")


def _read_attempt(folder, meta, req, complete):
    cid = req["case_id"]
    path = folder / "traces" / f"{cid}.json"
    trace, sha = _read(path)
    case_fp = runner._case_fingerprint(meta["fingerprint"], req)
    require(trace["case_id"] == cid and trace["request"] == req and trace["as_of"] == req["as_of"]
            and trace["case_fingerprint"] == case_fp and trace["mode"] == "hybrid"
            and trace["run_status"] == ("complete" if complete else "failed"),
            f"{cid} original request, fingerprint or status mismatch")
    if "plan" in trace:
        require(runner.digest(trace["plan"]) == trace["plan_digest"], f"{cid} original plan digest mismatch")
    provenance = dict(source_run=meta["path"], source_run_fingerprint=meta["fingerprint"],
                      source_case_fingerprint=case_fp, source_trace=_path(path), source_trace_sha256=sha,
                      source_plan_digest=trace.get("plan_digest"), source_versions=meta["versions"])
    if complete:
        cp = folder / "checkpoints" / f"{cid}.json"
        checkpoint, cp_sha = _read(cp)
        value = checkpoint["value"]
        require(checkpoint["fingerprint"] == case_fp and checkpoint["digest"] == runtime.canonical_hash(value)
                and value["trace_sha256"] == sha and runner.digest(value["plan"]) == trace["plan_digest"]
                and trace["prompt_version"] == meta["versions"]["prompt_version"]
                and not runner.validate_plan(trace["plan"], req), f"{cid} invalid original checkpoint or trace")
        provenance.update(source_checkpoint=_path(cp), source_checkpoint_sha256=cp_sha)
    return trace, provenance


def _verify_delta(saved, fresh):
    """Compare all fields including model prose. The only migration is a generated count label."""
    if runner.digest(saved) == runner.digest(fresh):
        return False
    comparable = deepcopy(fresh)
    for comp in comparable["comparisons"]:
        if "calculated_finding" not in comp:
            continue
        prefix = comp["calculated_finding"]
        require(comp["finding"].startswith(prefix + " Interpretation: "), "Invalid comparison boundary")
        old_label = prefix.replace(" reported outcomes within this delivery only,", " qualifying,")
        # Only this throwaway comparator uses the old wording. Never edit the recomposed plan.
        comp["calculated_finding"] = old_label
        comp["finding"] = old_label + comp["finding"][len(prefix):]
    require(runner.digest(saved) == runner.digest(comparable),
            f"{saved['case_id']} recomposition changed a decision or non-label field")
    return True


def _recompose(agent, req, trace, provenance, history, fingerprint):
    cid = req["case_id"]
    retrievals = [e for e in trace["tool_events"] if e["name"] == "retrieve_evidence" and "error" not in e["result"]]
    require(retrievals and trace.get("decision_drafts"), f"{cid} missing tool history or final draft")
    bundle = agent.store.bundle(req, include_peer=retrievals[-1]["arguments"].get("include_peer", False))
    decision = trace["decision_drafts"][-1]
    interpretation = decision["interpretation"]
    require(trace["interpretation"] == interpretation and trace["brief"] == bundle["brief"]
            and set(trace["retrieved_sources"]) == set(bundle["source_registry"]),
            f"{cid} original model interpretation or retrieval mismatch")
    saved = trace["plan"]
    analysis, allocation = agent._numeric(bundle, interpretation)
    agent._check_recommendations(bundle, trace, decision["creative_recommendations"])
    composed = agent._compose(bundle, req, trace, analysis, allocation, interpretation, decision)
    # The runner serializes nested objects in canonical key order in both CSV and checkpoint.
    fresh = json.loads(runner.canonical(composed))
    trace.update(plan=fresh, plan_digest=runner.digest(fresh))
    changed = _verify_delta(saved, fresh)
    provenance.update(comparison_labels_updated=changed, source_decision_digest=runner.digest(decision))
    if changed:
        provenance["source_plan"] = saved
    trace["semantic_review"] = dict(trace["semantic_review"], cached=True,
                                    reviewed_plan_digest=provenance["source_plan_digest"])
    trace.update(execution_method=METHOD, api_disabled=True, case_fingerprint=fingerprint,
                 provenance=provenance, prior_run_attempts=history)
    return fresh


def _select(sources, ids):
    selected = {}
    for index, (meta, _, completed) in enumerate(sources):
        selected.update(dict.fromkeys(completed, index))
    require(set(selected) == set(ids), f"Checkpoint coverage incomplete: {len(set(ids)-set(selected))} missing")
    for index, count in Counter(selected.values()).items():
        sources[index][0]["selected_count"] = count
    return selected


def _replay_cases(requests, folders, sources, selected, responses, fingerprint, dataset, run):
    agent = runner.CampaignAgent(runner.EvidenceStore(dataset), run, client=None)
    archive = audit.Archive(dataset)
    plans, results = [], []
    for req in requests:
        cid = req["case_id"]
        history = []
        for index, (meta, traced, completed) in enumerate(sources):
            if cid not in traced:
                continue
            original, origin = _read_attempt(folders[index], meta, req, cid in completed)
            if cid in completed:
                _verify_responses(original, index, responses)
            if index == selected[cid]:
                trace, provenance = original, origin
            else:
                history.append(dict(provenance=origin, trace=original))
        case_fp = runner._case_fingerprint(fingerprint, req)
        plan = _recompose(agent, req, trace, provenance, history, case_fp)
        v = audit.Verdict(cid)
        audit.check_plan(v, audit.Snapshot(archive, req), plan, trace, from_csv=False)
        results.append(v.result())
        path = run / "traces" / f"{cid}.json"
        runtime.atomic_write_json(path, trace)
        runtime.save_checkpoint(run / "checkpoints" / path.name, case_fp,
                                dict(plan=plan, trace_sha256=runtime.file_sha256(path)))
        plans.append(plan)
    audit.write_report(run / "evaluation.md", results, "Offline audit of recomposed plans before CSV publication.")
    require(not any(r["verdict"] == "FAIL" for r in results), "Independent source audit failed")
    return plans


def finalize(dataset, folders, run, output):
    """Replay only the supplied original runs. Block publication on any mismatch or hard audit error."""
    dataset, run, output = (Path(p).resolve() for p in (dataset, run, output))
    folders = [Path(f).resolve() for f in folders]
    require(folders and len(set(folders)) == len(folders), "Provide distinct original runs in chronological order")
    require(not any(run.is_relative_to(f) or output.is_relative_to(f) for f in folders),
            "Cannot overwrite a source run")
    require(not runner._in_kickoff_data(run, dataset) and not runner._in_kickoff_data(output, dataset),
            "Cannot write inside the dataset")
    require(output.suffix == ".csv" and not output.exists() and
            (not output.is_relative_to(run) or output == run / "output.csv"), "Choose a fresh output CSV")
    runner._check_run_directory(run, False, "")
    started = time.monotonic()
    request_path = dataset / "marketing_requests.csv"
    requests = audit.read_requests(request_path)
    ids = [r["case_id"] for r in requests]
    require(len(ids) == CASE_COUNT, f"Expected the {CASE_COUNT} original scored requests")
    by_id = {r["case_id"]: r for r in requests}
    inputs = runner._inputs(dataset, request_path)
    current = runner._sources()
    sources = [_source(f, by_id, inputs, current) for f in folders]
    selected = _select(sources, ids)
    metadata = [meta for meta, _, _ in sources]
    # Retain the primary run's generation settings for the separate fresh-run instructions.
    primary = max(range(len(folders)), key=lambda i: metadata[i]["selected_count"])
    settings = _read(folders[primary] / runner.MANIFEST_NAME)[0]["settings"]
    settings["runtime_config"].pop("env_path", None)
    settings.update(execution_method=METHOD, api_disabled=True, source_runs=metadata,
                    replay_python_version=sys.version.split()[0])
    manifest = dict(settings=settings, inputs=inputs, sources=current, versions=_versions(),
                    source_snapshot=runner.SOURCE_SNAPSHOT, case_ids=ids, request_count=len(ids),
                    completed_count=0, resumed_count=0, failed_cases={}, full_scored=True,
                    execution_method=METHOD, api_disabled=True, status="running",
                    output=str(output), output_sha256=None)
    manifest["fingerprint"] = _fingerprint(manifest, requests)
    runner._prepare_snapshot(run, current)
    runtime.atomic_write_json(run / runner.MANIFEST_NAME, manifest)
    try:
        responses = _combine_ledgers(folders, run / runtime.LEDGER_NAME)
        runtime.write_usage_report(run, run / "usage_report.md", len(ids))
        plans = _replay_cases(requests, folders, sources, selected, responses,
                              manifest["fingerprint"], dataset, run)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".verify-replay-") as tmp:
            staged = Path(tmp) / "output.csv"
            runner.write_output(staged, plans, ids)
            results = audit.evaluate(dataset, staged, run / "traces", run / "evaluation.md")
            require([r["case_id"] for r in results] == ids and all(r["verdict"] in {"PASS", "REVIEW"}
                                                                   for r in results),
                    "CSV verification failed")
            require(inputs == runner._inputs(dataset, request_path) and current == runner._sources(),
                    "Inputs or code changed during replay")
            for folder, meta in zip(folders, metadata):
                require(runtime.file_sha256(folder / runtime.LEDGER_NAME) == meta["ledger_sha256"]
                        and runtime.file_sha256(folder / runner.MANIFEST_NAME) == meta["manifest_sha256"],
                        "Original run changed during replay")
            manifest.update(completed_count=len(ids), audit_counts=dict(Counter(r["verdict"] for r in results)),
                            output_sha256=runtime.file_sha256(staged),
                            usage_sha256=runtime.file_sha256(run / runtime.LEDGER_NAME))
            require(not output.exists(), "Output already exists")
            staged.replace(output)
        manifest.update(status="complete")
    except (Exception, KeyboardInterrupt) as error:
        manifest.update(status="failed", failure_type=type(error).__name__)
        raise
    finally:
        manifest["runtime_seconds"] = round(time.monotonic() - started, 3)
        runtime.atomic_write_json(run / runner.MANIFEST_NAME, manifest)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run", type=Path, action="append", required=True,
                        help="Original hybrid run. Repeat from oldest to newest.")
    parser.add_argument("--dataset-dir", type=Path, default=runner.ROOT / "dataset")
    parser.add_argument("--run-dir", type=Path, required=True, help="Fresh replay artifact directory")
    parser.add_argument("--output", type=Path, default=runner.ROOT / "output.csv")
    args = parser.parse_args(argv)
    try:
        manifest = finalize(args.dataset_dir, args.source_run, args.run_dir, args.output)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as error:
        print(f"Replay blocked. {error}", file=sys.stderr)
        return 1
    print(f"Verified {manifest['completed_count']} plans offline. Published {manifest['output']}")
    print(f"Independent audit results {manifest['audit_counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
