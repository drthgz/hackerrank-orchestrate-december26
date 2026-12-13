"""Build reviewed transcript archives; never collect unrelated session history."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 50_000_000


def configured_secrets():
    values = [os.environ.get("OPENAI_API_KEY", "")]
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*(.*)", line)
            if match:
                value = match[1].strip()
                quoted = re.fullmatch(r"(['\"])(.*?)\1\s*(?:#.*)?", value)
                values.append(quoted[2] if quoted else re.split(r"\s+#", value, maxsplit=1)[0])
    return [value.encode() for value in values if value]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    state = parser.add_mutually_exclusive_group(required=True)
    state.add_argument("--provisional", action="store_true", help="Declare that the contributing session is still active.")
    state.add_argument("--sessions-closed", action="store_true", help="Attest that the staged contributing sessions are finished.")
    parser.add_argument("--allow-missing-exports", action="store_true", help="Explicitly document unavailable native exports.")
    args = parser.parse_args(argv)
    traces = ROOT / "agent-trace"
    traces.mkdir(exist_ok=True)
    files = []
    for path in sorted(traces.rglob("*")):
        if path.is_symlink():
            parser.error("The staged trace directory contains a symlink.")
        if path.is_file() and path.name != "EXPORT_STATUS.md":
            if path.name in {"auth.json", "config.toml"} or path.name.startswith(".env"):
                parser.error("Application configuration or credentials were staged instead of selected exports.")
            files.append(path)
    exports = [path for path in files if "supporting-reviews" not in path.relative_to(traces).parts]
    if not exports and not args.allow_missing_exports:
        parser.error("No native session exports are staged. Add the selected completed exports or explicitly document their unavailability.")
    now = datetime.now(timezone.utc)
    status = "PROVISIONAL: the contributing coding session is still active." if args.provisional else "The participant attests that the staged contributing sessions are closed."
    missing = ("No supported native coding-session export was available. Supporting review documents are not substitutes for a native session trace."
               if not exports else f"{len(exports)} participant-selected export files are staged. Completion is attested by the caller; inspect their contents before upload.")
    (traces / "EXPORT_STATUS.md").write_text(
        f"# Coding-session export status\n\nPrepared {now.isoformat(timespec='seconds')}.\n\n{status}\n\n{missing}\n\n"
        "The append-only development record is log.txt in the outer archive. Only this project's selected exports belong here. "
        "The local rollout lookup and Codex app export tools did not provide the active hosted session. "
        "After the session closes, use the product's supported export if available, stage it under agent-trace/codex/, "
        "and rerun the finalizer with --sessions-closed. Keep missing-export limitations explicit.\n",
        encoding="utf-8", newline="\n",
    )
    entry = (
        f"\n## [{now.isoformat(timespec='seconds')}] Transcript archive preparation\n\n"
        f"User Prompt:\nLocal finalization invoked with sessions_closed={args.sessions_closed}, provisional={args.provisional}.\n\n"
        f"Agent Response Summary:\nAutomated archive preparation. {status} {missing}\n\n"
        "Actions:\n- Selected staged files only; reviewed known-key matches, archive membership and CRC. Earlier ZIPs preserved under code/runs/transcript-backups.\n\n"
        "Context:\ntool=python3 transcript finalizer\nNo model is used by this script. No provider requests or upload.\n"
    )
    with (ROOT / "log.txt").open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(entry)
    files = sorted(path for path in traces.rglob("*") if path.is_file())
    secrets = configured_secrets()
    for path in [ROOT / "log.txt", *files]:
        data = path.read_bytes()
        if any(secret in data for secret in secrets):
            parser.error(f"A configured credential occurs in {path.name}; no archives were published.")
    backup = ROOT / "code/runs/transcript-backups" / now.strftime("%Y%m%dT%H%M%S%fZ")
    with tempfile.TemporaryDirectory(dir=ROOT / "code/runs", prefix="transcript-stage-") as temporary:
        staged = Path(temporary)
        inner = staged / "agent-trace.zip"
        with zipfile.ZipFile(inner, "x", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(traces).as_posix())
        outer = staged / "chat_transcript.zip"
        with zipfile.ZipFile(outer, "x", zipfile.ZIP_DEFLATED) as archive:
            archive.write(ROOT / "log.txt", "log.txt")
            archive.write(inner, "agent-trace.zip")
        for path in (inner, outer):
            with zipfile.ZipFile(path) as archive:
                if archive.testzip() is not None or path.stat().st_size > LIMIT:
                    parser.error("Archive verification or the 50 MB limit failed.")
        with zipfile.ZipFile(outer) as archive:
            if set(archive.namelist()) != {"log.txt", "agent-trace.zip"}:
                parser.error("Transcript archive root membership is invalid.")
        for path in (inner, outer):
            destination = ROOT / path.name
            if destination.exists():
                backup.mkdir(parents=True, exist_ok=True)
                destination.rename(backup / path.name)
            path.replace(destination)
    print("Created and verified chat_transcript.zip. " + status)
    print(missing)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
