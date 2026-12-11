"""Independently compare preserved observations with SEC CompanyFacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from project_paths import EVIDENCE_DIR, PROJECT_ROOT
from sec_access import build_sec_request, get_sec_user_agent

ROOT = PROJECT_ROOT
EVIDENCE = EVIDENCE_DIR
COMPANIES = {"Apple": 320193, "Microsoft": 789019, "Tesla": 1318605}
CONCEPTS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "net_income": "NetIncomeLoss",
    "assets": "Assets",
    "liabilities": "Liabilities",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
}
INSTANT_METRICS = {"assets", "liabilities"}
EXPECTED_CHECKS = 45


def companyfacts_url(cik: int) -> str:
    """Return the public SEC CompanyFacts endpoint for a CIK."""
    return f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


def parse_companyfacts(payload: bytes, expected_cik: int) -> dict[str, Any]:
    """Validate snapshot identity and return its US-GAAP facts."""
    try:
        document = json.loads(payload)
        actual_cik = int(document["cik"])
    except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("CompanyFacts snapshot is malformed or has no valid CIK.") from error
    if actual_cik != expected_cik:
        raise ValueError(f"CompanyFacts snapshot CIK {actual_cik} does not match {expected_cik}.")
    fact_root = document.get("facts")
    facts = fact_root.get("us-gaap") if isinstance(fact_root, dict) else None
    if not isinstance(facts, dict):
        raise ValueError(f"CompanyFacts snapshot for CIK {expected_cik} has no us-gaap facts.")
    return facts


def validate_records(
    records: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    facts_by_company: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Match manual values to the same filing, unit, and reporting period."""
    checks = []
    for record in records:
        source = sources[record["source_id"]]
        expected_cik = COMPANIES.get(source["company"])
        if expected_cik is None or source.get("cik") != expected_cik:
            raise ValueError(f"Source CIK does not match {source['company']}: {source['id']}")
        company_facts = facts_by_company.get(source["company"], {})
        for metric, default_concept in CONCEPTS.items():
            concept = (
                "ProfitLoss"
                if metric == "net_income" and source["company"] == "Tesla"
                else default_concept
            )
            concept_data = company_facts.get(concept)
            units = concept_data.get("units") if isinstance(concept_data, dict) else None
            entries = units.get("USD") if isinstance(units, dict) else None
            if not isinstance(entries, list):
                entries = []
            candidates = [
                observation
                for observation in entries
                if isinstance(observation, dict)
                and observation.get("accn") == source["accession"]
                and observation.get("form") == "10-K"
                and observation.get("end") == source["period_end"]
                and (
                    not observation.get("start")
                    if metric in INSTANT_METRICS
                    else observation.get("start") == source["period_start"]
                )
            ]
            values = sorted({
                value
                for observation in candidates
                if isinstance((value := observation.get("val")), (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
            })
            expected = record[metric] * 1_000_000
            checks.append({
                "source_id": source["id"],
                "metric": metric,
                "concept": concept,
                "unit": "USD",
                "manual_usd_millions": record[metric],
                "sec_values_usd": values,
                "matches": values == [expected],
            })
    return checks


def load_offline_snapshots(
    facts_dir: Path,
    manifest_path: Path,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], str]:
    """Load snapshots only when their prior receipt verifies their bytes."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Offline snapshot manifest must be a JSON object.")
    if manifest.get("passed") != EXPECTED_CHECKS or manifest.get("total") != EXPECTED_CHECKS:
        raise ValueError("Offline snapshot manifest must record all 45 prior checks passing.")
    retrieved_on = manifest.get("retrieved_on")
    if not isinstance(retrieved_on, str) or not retrieved_on:
        raise ValueError("Offline snapshot manifest must include its original retrieval date.")
    prior_receipts = manifest.get("receipts")
    if not isinstance(prior_receipts, list) or not all(
        isinstance(item, dict) for item in prior_receipts
    ):
        raise ValueError("Offline snapshot manifest has no valid receipt list.")
    receipts_by_company = {item.get("company"): item for item in prior_receipts}
    if len(receipts_by_company) != len(prior_receipts):
        raise ValueError("Offline snapshot manifest has duplicate company receipts.")
    if set(receipts_by_company) != set(COMPANIES):
        raise ValueError("Offline snapshot manifest must contain exactly the three target companies.")

    facts_by_company = {}
    receipts = []
    for company, cik in COMPANIES.items():
        expected_url = companyfacts_url(cik)
        prior = receipts_by_company.get(company)
        if not prior or prior.get("url") != expected_url:
            raise ValueError(f"Offline snapshot manifest has no matching receipt for {company}.")
        payload = (facts_dir / f"{company.lower()}-sec-companyfacts.json").read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if digest != prior.get("sha256"):
            raise ValueError(f"Offline CompanyFacts snapshot hash mismatch for {company}.")
        facts_by_company[company] = parse_companyfacts(payload, cik)
        receipts.append({
            "company": company,
            "url": expected_url,
            "sha256": digest,
            "origin": "verified local snapshot",
            "snapshot_retrieved_on": retrieved_on,
        })
    return facts_by_company, receipts, retrieved_on


def _write_live_snapshots(evidence_dir: Path, payloads: dict[str, bytes]) -> None:
    """Write complete live responses without replacing different retained bytes."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    destinations = {
        company: evidence_dir / f"{company.lower()}-sec-companyfacts.json"
        for company in COMPANIES
    }
    for company, payload in payloads.items():
        path = destinations[company]
        if path.exists() and hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(payload).digest():
            raise FileExistsError(
                f"Refusing to replace existing {company} CompanyFacts evidence: {path}"
            )
    for company, payload in payloads.items():
        path = destinations[company]
        if path.exists():
            continue
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{path.stem}-",
            suffix=".tmp",
            dir=evidence_dir,
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    """Atomically write one validation receipt."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{path.stem}-",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    ) as handle:
        temporary_path = Path(handle.name)
        json.dump(value, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE)
    parser.add_argument(
        "--facts-dir",
        type=Path,
        help="Use cached CompanyFacts JSON files and their sec-validation.json receipt; never access the network.",
    )
    parser.add_argument(
        "--facts-manifest",
        type=Path,
        help="Receipt for cached snapshot hashes; defaults to <facts-dir>/sec-validation.json.",
    )
    args = parser.parse_args(argv)
    if args.facts_manifest and not args.facts_dir:
        parser.error("--facts-manifest requires --facts-dir.")

    sources_list = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    sources = {item["id"]: item for item in sources_list}
    records = json.loads(
        (ROOT / "extracted_financials.json").read_text(encoding="utf-8")
    )["records"]
    if len(sources) != 9 or len(records) != 9:
        raise ValueError("Expected nine source filings and nine preserved observations.")

    today = datetime.now().date().isoformat()
    payloads: dict[str, bytes] = {}
    if args.facts_dir:
        manifest_path = args.facts_manifest or args.facts_dir / "sec-validation.json"
        facts_by_company, receipts, retrieved_on = load_offline_snapshots(
            args.facts_dir, manifest_path
        )
        validation_mode = "offline-snapshot"
    else:
        try:
            get_sec_user_agent()
        except ValueError as error:
            parser.error(str(error))
        facts_by_company = {}
        receipts = []
        retrieved_on = today
        validation_mode = "live-sec-api"
        for company, cik in COMPANIES.items():
            url = companyfacts_url(cik)
            request = build_sec_request(url)
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = response.read()
            facts_by_company[company] = parse_companyfacts(payload, cik)
            payloads[company] = payload
            receipts.append({
                "company": company,
                "url": url,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "origin": "live SEC API",
                "snapshot_retrieved_on": today,
            })
            time.sleep(0.4)

    checks = validate_records(records, sources, facts_by_company)
    if len(checks) != EXPECTED_CHECKS:
        raise ValueError(f"Expected {EXPECTED_CHECKS} checks, got {len(checks)}.")

    evidence_dir = args.evidence_dir
    evidence_dir.mkdir(parents=True, exist_ok=True)
    if payloads:
        _write_live_snapshots(evidence_dir, payloads)
    result = {
        "purpose": "Independent validation only. Manual inputs are never replaced.",
        "validated_on": today,
        "retrieved_on": retrieved_on,
        "validation_mode": validation_mode,
        "receipts": receipts,
        "passed": sum(check["matches"] for check in checks),
        "total": len(checks),
        "checks": checks,
    }
    _write_json(evidence_dir / "sec-validation.json", result)
    print(f"SEC independent checks: {result['passed']}/{result['total']}")
    for check in checks:
        if not check["matches"]:
            print(json.dumps(check))
    return 0 if result["passed"] == result["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
