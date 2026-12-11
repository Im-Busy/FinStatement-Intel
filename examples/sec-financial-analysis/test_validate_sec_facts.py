import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from validate_sec_facts import (
    COMPANIES,
    CONCEPTS,
    companyfacts_url,
    load_offline_snapshots,
    parse_companyfacts,
    validate_records,
)

TICKERS = {"Apple": "AAPL", "Microsoft": "MSFT", "Tesla": "TSLA"}
PERIODS = {
    "Apple": {
        2023: ("2022-09-25", "2023-09-30"),
        2024: ("2023-10-01", "2024-09-28"),
        2025: ("2024-09-29", "2025-09-27"),
    },
    "Microsoft": {
        2023: ("2022-07-01", "2023-06-30"),
        2024: ("2023-07-01", "2024-06-30"),
        2025: ("2024-07-01", "2025-06-30"),
    },
    "Tesla": {
        2023: ("2023-01-01", "2023-12-31"),
        2024: ("2024-01-01", "2024-12-31"),
        2025: ("2025-01-01", "2025-12-31"),
    },
}


def make_fixture():
    sources = {}
    records = []
    facts_by_company = {company: {} for company in COMPANIES}
    for company_index, (company, cik) in enumerate(COMPANIES.items()):
        for year in (2023, 2024, 2025):
            period_start, period_end = PERIODS[company][year]
            source_id = f"{TICKERS[company]}-{year}"
            accession = f"{cik:010d}-{year}-000001"
            sources[source_id] = {
                "id": source_id,
                "company": company,
                "cik": cik,
                "period_start": period_start,
                "period_end": period_end,
                "accession": accession,
            }
            record = {
                "source_id": source_id,
                "revenue": 1000 + company_index * 100 + year,
                "net_income": 200 + company_index * 10 + year,
                "assets": 10000 + company_index * 100 + year,
                "liabilities": 5000 + company_index * 100 + year,
                "operating_cash_flow": 300 + company_index * 10 + year,
            }
            records.append(record)
            for metric, default_concept in CONCEPTS.items():
                concept = (
                    "ProfitLoss"
                    if metric == "net_income" and company == "Tesla"
                    else default_concept
                )
                entry = {
                    "accn": accession,
                    "form": "10-K",
                    "end": period_end,
                    "val": record[metric] * 1_000_000,
                }
                if metric not in {"assets", "liabilities"}:
                    entry["start"] = period_start
                facts_by_company[company].setdefault(
                    concept, {"units": {"USD": []}}
                )["units"]["USD"].append(entry)
    return sources, records, facts_by_company


class CompanyFactsValidationTests(unittest.TestCase):
    def test_all_45_matches_require_exact_accession_form_and_period(self):
        sources, records, facts = make_fixture()
        facts["Apple"][CONCEPTS["revenue"]]["units"]["USD"].append({
            "accn": "0000000000-2025-000999",
            "form": "10-K",
            "start": PERIODS["Apple"][2025][0],
            "end": PERIODS["Apple"][2025][1],
            "val": -1,
        })

        checks = validate_records(records, sources, facts)

        self.assertEqual(len(checks), 45)
        self.assertTrue(all(check["matches"] for check in checks))

    def test_wrong_form_or_duration_start_fails_to_match(self):
        sources, records, facts = make_fixture()
        source = sources["AAPL-2025"]
        revenue_entry = facts["Apple"][CONCEPTS["revenue"]]["units"]["USD"][-1]
        revenue_entry["start"] = "2024-09-28"
        check = next(
            check for check in validate_records(records, sources, facts)
            if check["source_id"] == source["id"] and check["metric"] == "revenue"
        )
        self.assertFalse(check["matches"])

        revenue_entry["start"] = source["period_start"]
        revenue_entry["form"] = "10-Q"
        check = next(
            check for check in validate_records(records, sources, facts)
            if check["source_id"] == source["id"] and check["metric"] == "revenue"
        )
        self.assertFalse(check["matches"])

    def test_instant_facts_must_not_contain_duration_start(self):
        sources, records, facts = make_fixture()
        entry = facts["Apple"][CONCEPTS["assets"]]["units"]["USD"][-1]
        entry["start"] = PERIODS["Apple"][2025][0]
        check = next(
            check for check in validate_records(records, sources, facts)
            if check["source_id"] == "AAPL-2025" and check["metric"] == "assets"
        )
        self.assertFalse(check["matches"])

    def test_conflicting_values_and_missing_usd_facts_fail(self):
        sources, records, facts = make_fixture()
        entries = facts["Tesla"]["ProfitLoss"]["units"]["USD"]
        entries.append({**entries[-1], "val": entries[-1]["val"] + 1})
        checks = validate_records(records, sources, facts)
        self.assertFalse(next(
            check for check in checks
            if check["source_id"] == "TSLA-2025" and check["metric"] == "net_income"
        )["matches"])

        facts["Tesla"]["ProfitLoss"]["units"]["USD"] = [
            entry for entry in entries
            if entry["accn"] != sources["TSLA-2024"]["accession"]
        ]
        checks = validate_records(records, sources, facts)
        self.assertFalse(next(
            check for check in checks
            if check["source_id"] == "TSLA-2024" and check["metric"] == "net_income"
        )["matches"])

    def test_snapshot_requires_expected_cik_and_us_gaap_facts(self):
        valid = json.dumps({
            "cik": 320193,
            "facts": {"us-gaap": {"Assets": {}}},
        }).encode()
        self.assertEqual(parse_companyfacts(valid, 320193), {"Assets": {}})
        with self.assertRaisesRegex(ValueError, "does not match"):
            parse_companyfacts(valid, 1318605)

        malformed = json.dumps({"cik": 320193, "facts": {}}).encode()
        with self.assertRaisesRegex(ValueError, "no us-gaap"):
            parse_companyfacts(malformed, 320193)

    def test_source_company_cik_mismatch_is_rejected(self):
        sources, records, facts = make_fixture()
        sources["AAPL-2025"]["cik"] = COMPANIES["Tesla"]
        with self.assertRaisesRegex(ValueError, "Source CIK"):
            validate_records(records, sources, facts)

    def test_offline_snapshots_require_matching_receipt_hashes(self):
        _, _, facts = make_fixture()
        with tempfile.TemporaryDirectory(prefix="sec-facts-snapshot-") as directory:
            facts_dir = Path(directory)
            receipts = []
            for company, cik in COMPANIES.items():
                payload = json.dumps({
                    "cik": cik,
                    "facts": {"us-gaap": facts[company]},
                }).encode()
                (facts_dir / f"{company.lower()}-sec-companyfacts.json").write_bytes(payload)
                receipts.append({
                    "company": company,
                    "url": companyfacts_url(cik),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                })
            manifest_path = facts_dir / "sec-validation.json"
            manifest_path.write_text(json.dumps({
                "retrieved_on": "2026-10-21",
                "passed": 45,
                "total": 45,
                "receipts": receipts,
            }), encoding="utf-8")

            loaded, verified_receipts, retrieved_on = load_offline_snapshots(
                facts_dir, manifest_path
            )
            self.assertEqual(set(loaded), set(COMPANIES))
            self.assertEqual(retrieved_on, "2026-10-21")
            self.assertTrue(all(
                item["origin"] == "verified local snapshot"
                for item in verified_receipts
            ))

            path = facts_dir / "apple-sec-companyfacts.json"
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                load_offline_snapshots(facts_dir, manifest_path)

    def test_offline_snapshots_reject_wrong_company_receipt_url(self):
        _, _, facts = make_fixture()
        with tempfile.TemporaryDirectory(prefix="sec-facts-url-") as directory:
            facts_dir = Path(directory)
            receipts = []
            for company, cik in COMPANIES.items():
                payload = json.dumps({
                    "cik": cik,
                    "facts": {"us-gaap": facts[company]},
                }).encode()
                (facts_dir / f"{company.lower()}-sec-companyfacts.json").write_bytes(payload)
                receipts.append({
                    "company": company,
                    "url": companyfacts_url(cik),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                })
            receipts[0]["url"] = companyfacts_url(COMPANIES["Tesla"])
            manifest_path = facts_dir / "sec-validation.json"
            manifest_path.write_text(json.dumps({
                "retrieved_on": "2026-10-21",
                "passed": 45,
                "total": 45,
                "receipts": receipts,
            }), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "matching receipt"):
                load_offline_snapshots(facts_dir, manifest_path)


if __name__ == "__main__":
    unittest.main()
