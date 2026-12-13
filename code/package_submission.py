"""Verify a completed scored run and build a fresh local submission archive."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from hashlib import sha256
import io
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

from contracts import OUTPUT_HEADER, digest, plan_to_row, validate_plan
from evaluation.main import strict_json
from evidence import load_requests
from main import SOURCE_SNAPSHOT, _inputs
from runtime import _has_private_data, canonical_hash, file_sha256

CASE_COUNT = 500
ARCHIVE_LIMIT = 50_000_000
CODE_DIR = Path(__file__).resolve().parent
ROOT = CODE_DIR.parent
REQUIRED_SOURCES = {
    "README.md", "requirements.txt", "CONTRACTS.md",
    "main.py", "agent.py", "contracts.py", "creative.py", "evidence.py", "metrics.py",
    "optimizer.py", "runtime.py", "evaluation/__init__.py", "evaluation/main.py",
    "evaluation/audit.py", "evaluation/sources.py",
}
OPTIONAL_SOURCES = {"evaluation/judge.py", "replay_finalize.py"}
SOURCE_NAME = re.compile(r"(?:evaluation/)?[a-zA-Z_][a-zA-Z_0-9]*\.py")
CASE_ID = re.compile(r"case_[0-9]+")
VERDICT_ROW = re.compile(r"^\| (case_[0-9]+) \| (PASS|REVIEW|FAIL) \| .+", re.MULTILINE)
PRIVATE_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\b(?:ghp_|github_pat_|xox[baprs]-)[\w-]{12,}"
    r"""|\b(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)\b["']?\s*[:=]\s*["'][\w.~/+=-]{8,}["']""",
    re.IGNORECASE,
)


class PackagingError(ValueError):
    """A failed or incomplete verification, safe to display."""


def require(condition, message):
    if not condition:
        raise PackagingError(message)


def member_path(name):
    require(
        bool(re.fullmatch(r"[a-zA-Z0-9_./-]+", name))
        and all(part not in {"", ".", ".."} for part in name.split("/")),
        "Unsafe path in run metadata or archive.",
    )
    return PurePosixPath(name)


def regular_file(root, name):
    """Find a regular file under root without following nested symlinks."""
    path = root
    for part in member_path(name).parts:
        path /= part
        require(not path.is_symlink(), "Symlink found in a selected run artifact.")
    require(path.is_file(), f"Missing required file {name}.")
    return path


def safe_text(raw):
    text = raw.decode("utf-8")
    require(not _has_private_data(text) and not PRIVATE_TEXT.search(text),
            "Potential private material found in a submission file.")
    return text


def read_json(path):
    data = strict_json(safe_text(path.read_bytes()))
    require(isinstance(data, dict), "Expected an object in run metadata or case trace.")
    require(not _has_private_data(data), "Potential private fields found in a submission file.")
    return data


def verify_run(run, dataset, output):
    manifest = read_json(regular_file(run, "manifest.json"))
    require(manifest.get("full_scored") is True and manifest.get("status") == "complete"
            and manifest.get("request_count") == manifest.get("completed_count") == CASE_COUNT
            and manifest.get("failed_cases") == {}, "Select a completed 500-case scored run.")
    requests_path = regular_file(dataset, "marketing_requests.csv")
    requests = load_requests(requests_path)
    ids = [row["case_id"] for row in requests]
    require(len(ids) == len(set(ids)) == CASE_COUNT and all(CASE_ID.fullmatch(cid) for cid in ids),
            "Kickoff requests must contain 500 unique scored case IDs.")
    require(manifest.get("case_ids") == ids, "Manifest case IDs differ from the scored requests.")
    require(manifest.get("inputs") == _inputs(dataset, requests_path),
            "Current kickoff inputs differ from the selected run's fingerprints.")
    fingerprint = canonical_hash({
        "inputs": manifest["inputs"], "sources": manifest["sources"],
        "requests": requests, "settings": manifest["settings"], "versions": manifest["versions"],
    })
    require(manifest.get("fingerprint") == fingerprint, "Run fingerprint does not match its metadata.")
    if manifest.get("execution_method") == "verified_decision_replay":
        settings = manifest["settings"]
        parents = settings.get("source_runs")
        require(manifest.get("api_disabled") is True and settings.get("api_disabled") is True
                and settings.get("execution_method") == "verified_decision_replay"
                and isinstance(parents, list) and bool(parents)
                and all(isinstance(parent, dict) and isinstance(parent.get("path"), str)
                        and type(parent.get("selected_count")) is int and parent["selected_count"] >= 0 for parent in parents)
                and sum(parent["selected_count"] for parent in parents) == CASE_COUNT,
                "Recorded-decision run lacks complete declared source provenance.")
    raw_csv = output.read_bytes()
    require(sha256(raw_csv).hexdigest() == manifest.get("output_sha256"),
            "The supplied output CSV checksum differs from the selected run.")
    require(b"\r" not in raw_csv and raw_csv.endswith(b"\n"), "Output CSV must use LF line endings.")
    rows = csv.DictReader(io.StringIO(safe_text(raw_csv), newline=""), strict=True)
    require(rows.fieldnames == OUTPUT_HEADER, "Output CSV header differs from the published contract.")
    rows = list(rows)
    require([row["case_id"] for row in rows] == ids, "Output CSV must cover all scored cases exactly once in run order.")
    return manifest, requests, rows


def verify_sources(run, manifest):
    sources = manifest["sources"]
    require(manifest.get("source_snapshot") == SOURCE_SNAPSHOT
            and isinstance(sources, dict) and REQUIRED_SOURCES <= sources.keys(),
            "A complete captured source snapshot is required.")
    selected = {}
    for name, expected in sources.items():
        member_path(name)
        require(name in REQUIRED_SOURCES or SOURCE_NAME.fullmatch(name),
                "Unexpected entry in the captured source list.")
        path = regular_file(run, f"{SOURCE_SNAPSHOT}/{name}")
        content = path.read_bytes()
        require(sha256(content).hexdigest() == expected, f"Captured source checksum mismatch for {name}.")
        if name in REQUIRED_SOURCES or name in OPTIONAL_SOURCES:
            safe_text(content)
            selected[name] = content
    return selected


def reproduction_readme(captured, settings):
    mode = settings["mode"]
    require(mode in {"baseline", "hybrid"}, "The selected run has an unsupported execution mode.")
    command = [
        "python3", "main.py", "--mode", mode, "--dataset-dir", "/path/to/kickoff-dataset",
        "--run-dir", "/path/to/fresh-run", "--output", "/path/to/output.csv",
    ]

    def append(name, value):
        value = str(value)
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,119}", value),
                "Invalid setting in the reproduction command.")
        command.extend(("--" + name.replace("_", "-"), value))

    for name in ("workers", "max_rounds"):
        if name in settings:
            append(name, settings[name])

    setup = "Use the original kickoff dataset and replace the three example paths."
    if mode == "hybrid":
        config = settings["runtime_config"]
        for name in ("model", "reasoning_effort", "max_output_tokens", "max_calls", "max_cost_usd"):
            append(name, config[name])
        if settings.get("judge_model"):
            append("judge_model", settings["judge_model"])
            append("max_review_repairs", settings["max_review_repairs"])
            if settings.get("repair_model"):
                append("repair_model", settings["repair_model"])
        command.append("--approved-full-run")
        setup += (" Configure the API key and authorize a new run at the recorded ceiling before using this command."
                  " Model responses may vary between runs.")

    for name in ("require_model_listed", "continue_on_case_error"):
        if settings.get(name) is True:
            command.append("--" + name.replace("_", "-"))

    title, _, body = captured.decode("utf-8").partition("\n")
    section = f"## Reproduce the packaged run\n\n{setup}\n\n```bash\n{shlex.join(command)}\n```\n\n"
    if settings.get("execution_method") == "verified_decision_replay":
        require(settings.get("api_disabled") is True, "Recorded-decision finalization must disable new API calls.")
        section = (
            "## How this output was finalized\n\n"
            "The output was rebuilt through the solution from previously recorded, paid model decisions. "
            "The finalizer verified the original requests, source-data hashes, checkpoint and trace digests, "
            "then recomputed metrics, constraints and output records with the corrected code. "
            "It retained the actual model responses, observations, source provenance and failed-attempt history. "
            "It made no additional API calls and did not read or patch CSV rows. "
            "The usage report includes all actual calls in the contributing run ledgers, including retries "
            "and unknown-charge reservations. Cached semantic opinions remain identified as cached; "
            "the independent source audit was run again on every final plan.\n\n"
            "## Generate fresh predictions\n\n"
            + setup + " This command makes a new paid run; model responses can differ from the recorded decisions.\n\n"
            + f"```bash\n{shlex.join(command)}\n```\n\n"
        )
    result = (title + "\n\n" + section + body.lstrip("\n")).encode("utf-8")
    safe_text(result)
    return result


def verify_trace(run, request, row, manifest):
    cid = request["case_id"]
    path = regular_file(run, f"traces/{cid}.json")
    raw = path.read_bytes()
    trace = strict_json(safe_text(raw))
    require(isinstance(trace, dict) and not _has_private_data(trace),
            f"Malformed trace or potential private fields for {cid}.")
    fingerprint = canonical_hash({"run": manifest["fingerprint"], "request": request})
    checkpoint = read_json(regular_file(run, f"checkpoints/{cid}.json"))
    value = checkpoint["value"]
    require(checkpoint.get("fingerprint") == fingerprint and checkpoint.get("digest") == canonical_hash(value)
            and value.get("trace_sha256") == sha256(raw).hexdigest(),
            f"Checkpoint or trace digest mismatch for {cid}.")
    require(trace.get("case_id") == cid and trace.get("request") == request and trace.get("run_status") == "complete"
            and trace.get("case_fingerprint") == fingerprint and trace.get("mode") == manifest["settings"]["mode"],
            f"Trace for {cid} differs from the selected run.")
    if manifest.get("execution_method") == "verified_decision_replay":
        provenance = trace.get("provenance", {})
        review = trace.get("semantic_review", {})
        require(provenance.get("source_run") in {parent["path"] for parent in manifest["settings"]["source_runs"]}
                and all(isinstance(provenance.get(key), str) and re.fullmatch(r"[a-f0-9]{64}", provenance[key])
                        for key in ("source_trace_sha256", "source_plan_digest", "source_case_fingerprint", "source_run_fingerprint"))
                and review.get("cached") is True
                and review.get("reviewed_plan_digest") == provenance["source_plan_digest"],
                f"Recorded decision or cached review provenance is incomplete for {cid}.")
    plan = trace["plan"]
    require(trace.get("plan_digest") == digest(plan) == digest(value["plan"]) and not validate_plan(plan, request),
            f"Invalid or mismatched plan digest for {cid}.")
    expected = {key: str(value) for key, value in plan_to_row(plan).items()}
    require(expected == row, f"Output CSV record differs from the recorded plan for {cid}.")
    return raw


def write_member(stage, name, data):
    path = stage / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)


def run_offline(cwd, *args):
    """Run checked solution source without inheriting provider credentials or Python overrides."""
    return subprocess.run(
        [sys.executable, "-B", *args], cwd=cwd, env={}, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=False,
    ).returncode


def verify_usage(run, stage, mode):
    recorded = regular_file(run, "usage_report.md").read_bytes()
    safe_text(recorded)
    require(mode in {"baseline", "hybrid"}, "The selected run has an unsupported execution mode.")
    if mode == "hybrid" or os.path.lexists(run / "usage.sqlite"):
        regular_file(run, "usage.sqlite")
    with TemporaryDirectory() as temp:
        usage = Path(temp) / "usage_report.md"
        status = run_offline(
            stage, "-c", "import sys; from runtime import write_usage_report; "
            "write_usage_report(sys.argv[1], sys.argv[2], int(sys.argv[3]))",
            str(run), str(usage), str(CASE_COUNT),
        )
        require(status == 0 and usage.is_file() and usage.read_bytes() == recorded,
                "Recorded usage report does not match the selected run's usage ledger.")
    return recorded


def verdict_counts(report, ids):
    text = safe_text(report)
    rows = VERDICT_ROW.findall(text)
    require(len(rows) == len(ids) and {cid for cid, _ in rows} == set(ids),
            "Independent evaluator must write exactly one verdict for each scored case.")
    return Counter(verdict for _, verdict in rows)


def write_archive(stage, archive, members):
    # Verify a temporary archive before publishing it at the requested filename.
    with TemporaryDirectory(dir=archive.parent) as temp:
        temporary = Path(temp) / "archive.zip"
        extracted = Path(temp) / "extracted"
        actual = {path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()}
        require(actual == members, "The staged files differ from the submission allowlist.")
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED) as zipped:
            for name in sorted(members):
                zipped.write(regular_file(stage, name), name)
        require(temporary.stat().st_size <= ARCHIVE_LIMIT, "Code archive exceeds the provisional 50 MB limit.")
        with zipfile.ZipFile(temporary) as zipped:
            entries = zipped.infolist()
            require(len(entries) == len(members) and set(zipped.namelist()) == members,
                    "ZIP entries differ from the staged allowlist.")
            for entry in entries:
                member_path(entry.filename)
                require(stat.S_ISREG(entry.external_attr >> 16), "Unexpected non-file ZIP entry.")
            require(zipped.testzip() is None, "ZIP integrity check failed.")
            zipped.extractall(extracted)
        for name in sorted(members):
            require(file_sha256(extracted / name) == file_sha256(regular_file(stage, name)),
                    "Extracted ZIP content differs from the staged files.")
        for entry in ("main.py", "evaluation/main.py"):
            require(run_offline(extracted, entry, "--help") == 0,
                    "An extracted solution entry point could not start.")
        # link refuses an existing destination even if it appeared during validation.
        os.link(temporary, archive)


def package(run_dir, output, stage_dir, archive_path, dataset_dir):
    require(not os.path.lexists(stage_dir) and not os.path.lexists(archive_path),
            "Choose a fresh staging directory and archive path.")
    require(not run_dir.is_symlink() and not output.is_symlink(),
            "Select the original run directory and generated output CSV.")
    run, output, stage, archive, dataset = map(
        Path.resolve, (run_dir, output, stage_dir, archive_path, dataset_dir),
    )
    require(output.name == "output.csv" and output.is_file(), "Select the generated output.csv.")
    require(all(not target.is_relative_to(protected)
                for target in (stage, archive) for protected in (run, dataset, output))
            and not archive.is_relative_to(stage) and not stage.is_relative_to(archive),
            "Staging and archive destinations must be outside each other and the run, dataset, and CSV.")
    manifest, requests, rows = verify_run(run, dataset, output)
    sources = verify_sources(run, manifest)
    sources["README.md"] = reproduction_readme(sources["README.md"], manifest["settings"])
    stage.mkdir()
    members = set(sources)
    for name, data in sources.items():
        write_member(stage, name, data)
    template = ".env.example"
    write_member(stage, template, b"OPENAI_API_KEY=\n")
    members.add(template)
    for request, row in zip(requests, rows, strict=True):
        name = f"traces/{request['case_id']}.json"
        write_member(stage, name, verify_trace(run, request, row, manifest))
        members.add(name)
    usage = "evaluation/usage_report.md"
    write_member(stage, usage, verify_usage(run, stage, manifest["settings"]["mode"]))
    members.add(usage)
    report = "evaluation/evaluation.md"
    status = run_offline(
        stage, "evaluation/main.py", "--run-dir", str(stage), "--dataset-dir", str(dataset),
        "--output", str(output), "--evaluation-dir", str(stage / "evaluation"),
    )
    require((stage / report).is_file(), "Independent evaluator exited without producing a report.")
    counts = verdict_counts(regular_file(stage, report).read_bytes(), manifest["case_ids"])
    require(status == 0 and not counts["FAIL"],
            f"Independent evaluator found {counts['FAIL']} FAIL verdicts or returned an error. Review the staged report.")
    members.add(report)
    require(file_sha256(output) == manifest["output_sha256"], "Output CSV changed while the run was audited.")
    write_archive(stage, archive, members)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "output.csv")
    parser.add_argument("--dataset-dir", type=Path, default=ROOT / "dataset")
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        counts = package(args.run_dir, args.output, args.stage, args.archive, args.dataset_dir)
    except PackagingError as exc:
        print(f"Packaging stopped. {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error, zipfile.BadZipFile) as exc:
        print(f"Packaging stopped. An artifact could not be read, verified, or written ({type(exc).__name__}).",
              file=sys.stderr)
        return 1
    print(f"Created and verified {args.archive} "
          f"({counts['PASS']} PASS, {counts['REVIEW']} REVIEW, {counts['FAIL']} FAIL).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
