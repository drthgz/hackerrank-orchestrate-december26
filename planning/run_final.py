"""Validate and launch the replacement scored run within the approved $40 total."""

from __future__ import annotations

import argparse
from contextlib import closing
import fcntl
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

import main as runner
from evaluation import evaluate_run
from runtime import LEDGER_NAME, atomic_write_json, file_sha256

NANOS_PER_CENT = 10_000_000
APPROVED_NANOS = 4_000 * NANOS_PER_CENT
VALIDATION_LIMIT_NANOS = 75 * NANOS_PER_CENT
VALIDATION_CASES = ("case_47", "case_50", "case_52", "case_55", "case_70", "case_77")


class FinalRunError(RuntimeError):
    """A fixed, credential-free launch precondition or failure."""


def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise FinalRunError("Expected a run metadata object.")
    return value


def settled_manifest(run_dir):
    manifest = read_object(run_dir / runner.MANIFEST_NAME)
    if manifest.get("status") not in {"failed", "complete"}:
        raise FinalRunError(f"{run_dir.name} has no stopped run manifest. Wait for it to stop before proceeding.")
    return manifest


def ledger_debit(run_dir):
    """Use actual recorded cost or retain the whole outstanding reservation."""
    manifest_path = run_dir / runner.MANIFEST_NAME
    manifest_hash = file_sha256(manifest_path)
    manifest = settled_manifest(run_dir)
    path = run_dir / LEDGER_NAME
    if not path.is_file() or path.is_symlink():
        raise FinalRunError(f"{run_dir.name} has no readable usage ledger. Spend cannot be verified.")
    ledger_hash = file_sha256(path)
    charged = held = attempts = outstanding = 0
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)] or db.execute("""
            SELECT 1 FROM outcomes o LEFT JOIN attempts a ON a.id = o.attempt_id WHERE a.id IS NULL LIMIT 1
        """).fetchone():
            raise FinalRunError(f"{run_dir.name} has an invalid usage ledger.")
        rows = db.execute("""
            SELECT a.id, a.endpoint, a.reserved_nanos, o.cost_nanos
            FROM attempts a LEFT JOIN outcomes o ON o.attempt_id = a.id
        """).fetchall()
    if len(rows) != len({row[0] for row in rows}):
        raise FinalRunError(f"{run_dir.name} has an invalid usage ledger.")
    for _, endpoint, reserved, cost in rows:
        if (endpoint not in {"models", "responses"} or type(reserved) is not int or reserved < 0
                or (endpoint == "responses" and reserved == 0)
                or (cost is not None and (type(cost) is not int or cost < 0))):
            raise FinalRunError(f"{run_dir.name} has an invalid usage debit.")
        attempts += 1
        if cost is None:
            held += reserved
            outstanding += 1
        else:
            charged += cost
    sidecars = [Path(str(path) + suffix) for suffix in ("-wal", "-journal")]
    if (any(sidecar.exists() and sidecar.stat().st_size for sidecar in sidecars)
            or manifest_hash != file_sha256(manifest_path) or ledger_hash != file_sha256(path)):
        raise FinalRunError(f"{run_dir.name} changed while checking spend.")
    return {
        "path": str(path.relative_to(ROOT)), "ledger_sha256": ledger_hash, "manifest_sha256": manifest_hash,
        "run_status": manifest["status"], "charged_nanos": charged, "held_nanos": held,
        "committed_nanos": charged + held, "provider_attempts": attempts, "uncertain_attempts": outstanding,
    }


def floor_cents(nanos):
    return max(nanos, 0) // NANOS_PER_CENT * NANOS_PER_CENT


def dollars(nanos):
    cents = nanos // NANOS_PER_CENT
    return f"{cents // 100}.{cents % 100:02d}"


def command(run_dir, ceiling, *, validation=False):
    args = [
        "--mode", "hybrid", "--run-dir", str(run_dir), "--dataset-dir", str(ROOT / "dataset"),
        "--model", "gpt-6-luna", "--judge-model", "gpt-6.2-sol", "--repair-model", "gpt-6.2-sol",
        "--max-review-repairs", "1", "--reasoning-effort", "medium", "--max-rounds", "16",
        "--max-output-tokens", "8192", "--max-cost-usd", dollars(ceiling),
        "--workers", "2" if validation else "4", "--max-calls", "160" if validation else "12000",
        "--continue-on-case-error", "--require-model-listed",
    ]
    if validation:
        for case_id in VALIDATION_CASES:
            args.extend(("--case-id", case_id))
    else:
        args.extend(("--approved-full-run", "--output", str(ROOT / "output.csv")))
    return args


def run(*, resume=False):
    runs = ROOT / "code" / "runs"
    work = runs / "final-approved40-v7"
    validation_dir, full_dir = work / "validation", runs / "scored-reviewed-v7"
    paused_dir = runs / "scored-reviewed-v6"
    dataset = ROOT / "dataset"
    requests = dataset / "marketing_requests.csv"
    state_path = work / "state.json"
    work.mkdir(parents=True, exist_ok=True)

    with (work / "launcher.lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise FinalRunError("The approved launcher is already running.") from None
        return run_locked(resume, state_path, paused_dir, validation_dir, full_dir, dataset, requests)


def run_locked(resume, state_path, paused_dir, validation_dir, full_dir, dataset, requests):
    paused = settled_manifest(paused_dir)
    if paused.get("status") != "failed" or paused.get("full_scored") is not True or paused.get("request_count") != 500:
        raise FinalRunError("The prior scored run must be stopped and incomplete before replacing it.")
    fingerprints = {
        "launcher_sha256": file_sha256(Path(__file__)),
        "sources": runner._sources(), "inputs": runner._inputs(dataset, requests),
    }
    paused_debit = ledger_debit(paused_dir)

    if resume:
        state = read_object(state_path)
        if (state.get("fingerprints") != fingerprints or state.get("approved_nanos") != APPROVED_NANOS
                or state.get("status") not in {"validating", "validation_blocked", "full_ready", "full_incomplete", "full_complete"}
                or state.get("debits", {}).get("paused") != paused_debit):
            raise FinalRunError("Saved launch settings or the prior debits changed. Resume was blocked.")
        if state["status"] in {"full_ready", "full_incomplete", "full_complete"}:
            if state["debits"].get("validation") != ledger_debit(validation_dir):
                raise FinalRunError("The validation debit changed. Resume was blocked.")
            ceiling = state.get("full_ceiling_nanos")
            prior_debit = paused_debit["committed_nanos"] + state["debits"]["validation"]["committed_nanos"]
            if (type(ceiling) is not int or ceiling < NANOS_PER_CENT or ceiling % NANOS_PER_CENT
                    or prior_debit + ceiling > APPROVED_NANOS or state.get("full_argv") != command(full_dir, ceiling)):
                raise FinalRunError("The saved full-run command or ceiling is invalid.")
    else:
        if state_path.exists() or validation_dir.exists() or full_dir.exists():
            raise FinalRunError("The approved launch directory is already in use. Use --resume for a stopped full run.")
        ceiling = floor_cents(min(VALIDATION_LIMIT_NANOS, APPROVED_NANOS - paused_debit["committed_nanos"]))
        if not ceiling:
            raise FinalRunError("No authorized budget remains for validation.")
        state = {
            "status": "validating", "approved_nanos": APPROVED_NANOS, "fingerprints": fingerprints,
            "debits": {"paused": paused_debit}, "validation_ceiling_nanos": ceiling,
            "validation_argv": command(validation_dir, ceiling, validation=True),
        }
        atomic_write_json(state_path, state)

    if state["status"] in {"validating", "validation_blocked"}:
        validation_ceiling = state.get("validation_ceiling_nanos")
        if (type(validation_ceiling) is not int or validation_ceiling < NANOS_PER_CENT
                or validation_ceiling > VALIDATION_LIMIT_NANOS or validation_ceiling % NANOS_PER_CENT
                or paused_debit["committed_nanos"] + validation_ceiling > APPROVED_NANOS
                or state.get("validation_argv") != command(validation_dir, validation_ceiling, validation=True)
                or full_dir.exists()):
            raise FinalRunError("The saved validation command or ceiling is invalid.")
        validation_args = state["validation_argv"]
        validation_exit = None
        if validation_dir.exists():
            debit = ledger_debit(validation_dir)
            if debit["committed_nanos"] > validation_ceiling:
                raise FinalRunError("Recorded validation spend exceeds its original ceiling.")
            if debit["run_status"] == "complete":
                validation_exit = 0
            else:
                validation_args = [*validation_args, "--resume"]
        state["status"] = "validating"
        atomic_write_json(state_path, state)
        if validation_exit is None:
            validation_exit = runner.main(validation_args)
        state["status"] = "validation_blocked"
        state["validation_exit"] = validation_exit
        atomic_write_json(state_path, state)
        state["debits"]["validation"] = validation_debit = ledger_debit(validation_dir)
        atomic_write_json(state_path, state)
        if validation_exit != 0 or validation_debit["committed_nanos"] > validation_ceiling:
            raise FinalRunError("Validation did not complete within its ceiling. The full run was not started.")
        verdicts = evaluate_run(dataset, validation_dir, validation_dir / "evaluation.md", requests=requests)
        by_case = {row["case_id"]: row["verdict"] for row in verdicts}
        state["validation_verdicts"] = by_case
        atomic_write_json(state_path, state)
        if (len(verdicts) != len(VALIDATION_CASES) or set(by_case) != set(VALIDATION_CASES)
                or any(row["verdict"] not in {"PASS", "REVIEW"} or not row["run_complete"] for row in verdicts)):
            raise FinalRunError("The independent validation audit blocked the full run.")
        if (paused_debit != ledger_debit(paused_dir) or validation_debit != ledger_debit(validation_dir)
                or fingerprints["sources"] != runner._sources()
                or fingerprints["inputs"] != runner._inputs(dataset, requests)):
            raise FinalRunError("Prior spend, source, or inputs changed during validation. The full run was not started.")
        ceiling = floor_cents(APPROVED_NANOS - paused_debit["committed_nanos"] - validation_debit["committed_nanos"])
        if not ceiling:
            raise FinalRunError("No authorized budget remains after validation.")
        state.update(status="full_ready", full_ceiling_nanos=ceiling, full_argv=command(full_dir, ceiling))
        atomic_write_json(state_path, state)

    args = state["full_argv"]
    if full_dir.exists():
        full_debit = ledger_debit(full_dir)
        if full_debit["committed_nanos"] > ceiling:
            raise FinalRunError("Recorded replacement spend exceeds the saved ceiling.")
        if full_debit["run_status"] == "complete":
            state["debits"]["full"] = full_debit
            state["status"] = "full_complete"
            atomic_write_json(state_path, state)
            print("The replacement scored run is already complete.")
            return 0
        args = [*args, "--resume"]
    print(f"Launching the replacement run with a ${dollars(ceiling)} ceiling.", flush=True)
    exit_code = runner.main(args)
    state["status"] = "full_incomplete"
    state["full_exit"] = exit_code
    atomic_write_json(state_path, state)
    full_debit = ledger_debit(full_dir)
    state["debits"]["full"] = full_debit
    if exit_code == 0 and full_debit["run_status"] == "complete" and full_debit["committed_nanos"] <= ceiling:
        state["status"] = "full_complete"
    atomic_write_json(state_path, state)
    return (exit_code or 1) if state["status"] != "full_complete" else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="Resume validation or the replacement run with its original ceiling.")
    args = parser.parse_args(argv)
    try:
        return run(resume=args.resume)
    except FinalRunError as error:
        print(str(error), file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        print(f"The approved launch was blocked because a run artifact could not be verified ({type(error).__name__}).",
              file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
