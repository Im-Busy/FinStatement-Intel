"""Build and verify the portable chatbot archive without network access."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from project_paths import CHATBOT_EVIDENCE_DIR, OUTPUT_DIR, PROJECT_ROOT

ROOT = Path(__file__).resolve().parent
OUTPUT = OUTPUT_DIR
EVIDENCE = CHATBOT_EVIDENCE_DIR
DATA_NAME = "financial_data_2023_2025.csv"
DEMO_INPUT = "\n".join((
    "What is the total revenue?",
    "Microsoft",
    "How has net income changed over the last year?",
    "What are the total assets?",
    "What are the total liabilities for Apple in 2024?",
    "What is the cash flow from operating activities for Tesla in 2025?",
    "What about 2024?",
    "How has net income changed over the last year?",
    "2023",
    "What will Tesla's revenue be in 2027?",
    "source",
    "reset",
    "What is Google's revenue?",
    "quit",
    "",
))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def portable_command(command, cwd):
    """Format a package-safe command without machine-specific absolute paths."""
    working_directory = Path(cwd).resolve()
    display = ["python"]
    for argument in command[1:]:
        candidate = Path(argument)
        if candidate.is_absolute():
            try:
                relative = candidate.resolve().relative_to(working_directory)
                display.append(str(relative) if str(relative) else ".")
            except ValueError:
                display.append(candidate.name)
        else:
            display.append(argument)
    return subprocess.list2cmdline(display)


def run_check(name, args, cwd, log, evidence_dir, input_text=None, env=None, portable_log=None):
    command = [sys.executable, "-I", "-S", "-B", *map(str, args)]
    child_env = os.environ.copy()
    if env:
        child_env.update({key: str(value) for key, value in env.items()})
    result = subprocess.run(
        command, cwd=cwd, env=child_env, input=input_text, text=True,
        capture_output=True, timeout=120,
    )
    output = f"Exit: {result.returncode}\n{result.stdout}{result.stderr}\n"
    log.append(
        f"=== {name} ===\nCommand: {subprocess.list2cmdline(command)}\n{output}"
    )
    if portable_log is not None:
        portable_log.append(
            f"=== {name} ===\nCommand: {portable_command(command, cwd)}\n{output}"
        )
    (evidence_dir / "build_checks.txt").write_text("\n".join(log), encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"{name} failed with exit {result.returncode}; see {evidence_dir}")
    return result.stdout


def test_command(folder):
    return ["-m", "unittest", "discover", "-v", "-s", folder, "-p", "test_chatbot.py"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE)
    parser.add_argument(
        "--data",
        type=Path,
        default=OUTPUT / DATA_NAME,
        help="Validated financial data CSV to package.",
    )
    args = parser.parse_args(argv)
    output_dir = args.output_dir
    evidence_dir = args.evidence_dir
    data_path = args.data.resolve()
    if not data_path.is_file():
        parser.error(f"Financial data CSV not found: {data_path}")
    if not ROOT.joinpath("test_chatbot.py").is_file():
        parser.error("Source chatbot tests are missing.")

    output_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    package = output_dir / "chatbot"
    package.mkdir(parents=True, exist_ok=True)
    log = []
    portable_log = []
    run_check(
        "Source regression tests", test_command(ROOT), ROOT, log, evidence_dir,
        env={"SEC_FINANCIAL_ANALYSIS_TEST_DATA": str(data_path)},
    )
    demo = run_check(
        "Scripted CLI demonstration",
        [ROOT / "chatbot.py", "--data", data_path],
        evidence_dir, log, evidence_dir, DEMO_INPUT,
    )
    for source, name in (
        (ROOT / "chatbot.py", "chatbot.py"),
        (ROOT / "test_chatbot.py", "test_chatbot.py"),
        (ROOT / "CHATBOT.md", "README.md"),
        (data_path, DATA_NAME),
    ):
        shutil.copyfile(source, package / name)
    (package / "demo_transcript.txt").write_text(
        "Actual CLI run; scripted input in order:\n"
        f"{DEMO_INPUT}\nCaptured output (piped input is not echoed):\n{demo}",
        encoding="utf-8",
    )
    provenance = {
        "input_file": DATA_NAME,
        "sha256": sha256(data_path),
        "origin": "CSV export from the SEC financial analysis workbook",
        "coverage": "Apple, Microsoft, Tesla; fiscal 2023-2025; nine company-years",
        "units": "USD millions",
        "basis": "Original fiscal-year 10-K; consolidated net income",
        "sources": "Original filing URLs, dates, accessions and IDs remain in the CSV.",
        "verification_scope": "The package preserves the input CSV bytes.",
    }
    (package / "data_provenance.json").write_text(
        json.dumps(provenance, indent=2) + "\n", encoding="utf-8",
    )
    run_check(
        "Portable package regression tests", test_command(package), package, log,
        evidence_dir, portable_log=portable_log,
    )
    run_check(
        "Portable default-data lookup from another working directory",
        [package / "chatbot.py", "--query", "Microsoft revenue in 2025"], evidence_dir, log,
        evidence_dir,
    )
    (package / "test_results.txt").write_text(
        "\n".join(portable_log), encoding="utf-8"
    )
    names = (
        "chatbot.py", "test_chatbot.py", "README.md", DATA_NAME,
        "demo_transcript.txt", "data_provenance.json", "test_results.txt",
    )
    archive = output_dir / "financial_chatbot_submission.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        for name in names:
            handle.write(package / name, name)
    extracted = evidence_dir / "extracted-submission"
    extracted.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as handle:
        if handle.testzip() is not None or set(handle.namelist()) != set(names):
            raise RuntimeError("ZIP integrity or manifest check failed.")
        for name in names:
            if hashlib.sha256(handle.read(name)).hexdigest() != sha256(package / name):
                raise RuntimeError(f"ZIP content mismatch: {name}")
        handle.extractall(extracted)
    run_check(
        "Extracted ZIP regression tests", test_command(extracted), evidence_dir, log,
        evidence_dir,
    )
    run_check(
        "Extracted ZIP interactive demonstration", [extracted / "chatbot.py"],
        evidence_dir, log, evidence_dir, DEMO_INPUT,
    )
    receipt = {
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "archive": str(archive),
        "archive_sha256": sha256(archive),
        "members": {name: sha256(package / name) for name in names},
        "task1_csv_preserved": sha256(package / DATA_NAME) == sha256(data_path),
        "all_recorded_subprocess_exits": 0,
        "zip_crc_and_member_hashes": "passed",
        "isolated_standard_library_execution": "python -I -S",
    }
    (evidence_dir / "verification.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
