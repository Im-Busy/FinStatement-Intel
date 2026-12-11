import csv
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from chatbot import DATA_NAME, FinancialChatbot, load_data

try:
    from project_paths import OUTPUT_DIR, PROJECT_ROOT
except ModuleNotFoundError:
    PROJECT_ROOT = Path(__file__).resolve().parent
    OUTPUT_DIR = PROJECT_ROOT

ROOT = PROJECT_ROOT
DATA = Path(os.environ.get("SEC_FINANCIAL_ANALYSIS_TEST_DATA", ROOT / DATA_NAME))
if not DATA.is_file():
    DATA = OUTPUT_DIR / DATA_NAME


class ChatbotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = load_data(DATA)
        with DATA.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            cls.headers = reader.fieldnames
            cls.rows = list(reader)

    def setUp(self):
        self.bot = FinancialChatbot(self.records)

    def load_rows(self, rows=None, headers=None):
        with tempfile.TemporaryDirectory(prefix="chatbot-data-") as directory:
            path = Path(directory) / DATA_NAME
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=headers or self.headers)
                writer.writeheader()
                writer.writerows(rows if rows is not None else self.rows)
            return load_data(path)

    def test_five_queries_for_all_nine_company_years(self):
        queries = {
            "revenue": "What is the total revenue",
            "net_income": "How has net income changed over the last year",
            "assets": "What are the total assets",
            "liabilities": "What are the total liabilities",
            "cash_flow": "What is the cash flow from operating activities",
        }
        for (company, year), record in self.records.items():
            for metric, question in queries.items():
                with self.subTest(company=company, year=year, metric=metric):
                    answer = self.bot.respond(f"{question} for {company} in {year}?")
                    self.assertIn(f"{company} FY{year}:", answer)
                    self.assertIn(f"USD {record.values[metric]:,.0f} million", answer)
                    self.assertIn(record.period_end, answer)
                    self.assertIn(record.source_id, answer)

    def test_independent_known_revenue_and_assets(self):
        self.assertIn("USD 281,724 million", self.bot.respond("MSFT 2025 total revenue"))
        self.assertIn("USD 359,241 million", self.bot.respond("Apple 2025 assets"))

    def test_company_clarification_preserves_requested_metric_and_year(self):
        self.assertIn("Which company", self.bot.respond("total revenue in 2024"))
        answer = self.bot.respond("Microsoft")
        self.assertIn("Microsoft FY2024", answer)
        self.assertIn("USD 245,122 million", answer)

    def test_latest_available_year_is_default(self):
        answer = self.bot.respond("Apple total revenue")
        self.assertIn("Apple FY2025", answer)
        self.assertIn("USD 416,161 million", answer)

    def test_company_and_year_followups_preserve_metric(self):
        self.bot.respond("Microsoft revenue in 2025")
        self.assertIn("Apple FY2025", self.bot.respond("And Apple?"))
        answer = self.bot.respond("What about 2024?")
        self.assertIn("Apple FY2024", answer)
        self.assertIn("USD 391,035 million", answer)

    def test_latest_command_resets_selected_year(self):
        self.bot.respond("Apple revenue in 2023")
        self.assertIn("Apple FY2025", self.bot.respond("latest"))

    def test_case_possessives_tickers_and_fy_notation(self):
        for question in (
            "  PLEASE, SHOW APPLE'S TOTAL REVENUE IN FY2025! ",
            "Apple\u2019s total revenue for FY 2025?",
            "AAPL 2025 revenue",
        ):
            with self.subTest(question=question):
                self.assertIn("USD 416,161 million", self.bot.respond(question))

    def test_net_income_uses_consolidated_not_common_stockholder_value(self):
        answer = self.bot.respond("Tesla net income in 2025")
        self.assertIn("consolidated net income was USD 3,855 million", answer)
        self.assertNotIn("3,794", answer)

    def test_positive_net_income_change(self):
        answer = self.bot.respond("Microsoft net income change in 2025")
        self.assertIn("increased by USD 13,696 million", answer)
        self.assertIn("+15.54%", answer)
        self.assertIn("MSFT-2025, MSFT-2024", answer)

    def test_negative_net_income_change(self):
        answer = self.bot.respond("Tesla net income change in 2025")
        self.assertIn("decreased by USD 3,298 million", answer)
        self.assertIn("-46.11%", answer)

    def test_earliest_year_does_not_invent_previous_year(self):
        answer = self.bot.respond("Apple net income in 2023")
        self.assertIn("USD 96,995 million", answer)
        self.assertIn("FY2022 is outside this dataset", answer)
        self.assertNotIn("%", answer)

    def test_zero_negative_and_unchanged_prior_net_income(self):
        for base in (Decimal(0), Decimal(-100), Decimal(3855)):
            with self.subTest(base=base):
                records = dict(self.records)
                original = records["Tesla", 2024]
                records["Tesla", 2024] = replace(
                    original, values={**original.values, "net_income": base}
                )
                answer = FinancialChatbot(records).respond("Tesla net income in 2025")
                if base <= 0:
                    self.assertIn("Percentage change is unavailable", answer)
                    self.assertNotIn("%", answer)
                else:
                    self.assertIn("unchanged", answer)
                    self.assertIn("+0.00%", answer)

    def test_source_command_cites_both_periods_for_growth(self):
        self.bot.respond("Tesla net income in 2025")
        answer = self.bot.respond("source")
        self.assertIn(self.records["Tesla", 2025].source_url, answer)
        self.assertIn(self.records["Tesla", 2024].source_url, answer)
        self.assertIn("filed 2026-01-29", answer)

    def test_source_command_without_answer(self):
        self.assertIn("no answer to cite", self.bot.respond("source"))

    def test_company_selection_without_metric(self):
        self.assertIn("Selected Apple, FY2024", self.bot.respond("Apple 2024"))
        self.assertIn("USD 308,030 million", self.bot.respond("total liabilities"))

    def test_reset_clears_all_context(self):
        self.bot.respond("Microsoft revenue in 2024")
        self.bot.respond("reset")
        self.assertIsNone(self.bot.company)
        self.assertIsNone(self.bot.year)
        self.assertIsNone(self.bot.intent)
        self.assertIn("no answer to cite", self.bot.respond("source"))
        self.assertIn("Which company", self.bot.respond("revenue"))

    def test_empty_and_unknown_requests(self):
        self.assertIn("Please enter", self.bot.respond("  "))
        self.assertIn("predefined query", self.bot.respond("hello"))

    def test_unknown_company_never_reuses_selected_company(self):
        self.bot.respond("Apple revenue 2025")
        answer = self.bot.respond("What is Google's total revenue in 2024?")
        self.assertIn("Sorry", answer)
        self.assertEqual((self.bot.company, self.bot.year), ("Apple", 2025))

    def test_unsupported_qualifiers_do_not_return_a_financial_value(self):
        questions = (
            "What will Apple's revenue be next year?",
            "Apple quarterly revenue in 2025",
            "Apple revenue per employee",
            "Apple revenue growth in 2025",
            "Apple net income margin in 2025",
            "Should I buy Apple?",
            "What is Apple's revenue excluding tax in 2025?",
            "What is Apple's current revenue?",
        )
        for question in questions:
            with self.subTest(question=question):
                answer = self.bot.respond(question)
                self.assertIn("Sorry", answer)
                self.assertNotIn("was USD", answer)

    def test_ambiguous_requests(self):
        for question, expected in (
            ("Apple and Tesla revenue 2025", "one company"),
            ("Apple 2024 and 2025 revenue", "one fiscal year"),
            ("Apple 2025 revenue and assets", "one financial metric"),
            ("Apple revenue latest 2024", "either a fiscal year or latest"),
        ):
            with self.subTest(question=question):
                self.assertIn(expected, self.bot.respond(question))
                self.assertIsNone(self.bot.company)

    def test_unavailable_year_does_not_corrupt_context(self):
        self.bot.respond("Apple revenue 2025")
        self.assertIn("unavailable", self.bot.respond("Tesla revenue in 2022"))
        self.assertEqual((self.bot.company, self.bot.year), ("Apple", 2025))

    def test_help_and_coverage_commands(self):
        self.assertIn("predefined queries", self.bot.respond("help").lower())
        self.assertIn("Microsoft (MSFT)", self.bot.respond("companies"))
        self.assertIn("2023, 2024, 2025", self.bot.respond("years"))

    def test_csv_row_order_is_irrelevant(self):
        self.assertEqual(self.load_rows(list(reversed(self.rows))), self.records)

    def test_csv_rejects_missing_and_duplicate_records(self):
        for rows in (self.rows[:-1], [*self.rows, self.rows[0]]):
            with self.subTest(count=len(rows)):
                with self.assertRaises(ValueError):
                    self.load_rows(rows)

    def test_csv_rejects_invalid_values_and_provenance(self):
        changes = (
            ("Total Revenue", "NaN"), ("Net Income", "Infinity"),
            ("Total Assets", "-1"), ("Total Liabilities", "not a number"),
            ("Cash Flow from Operating Activities", ""),
            ("Currency", "EUR"), ("Scale", "billions"),
            ("Source ID", "MSFT-2025"), ("Reporting Basis", "restated"),
            ("Source URL", "https://example.com/filing"),
            ("Fiscal Year End", "2025-12-31"),
            ("Filing Date", "2020-01-01"),
            ("Company", "Google"), ("Fiscal Year", "2022"),
        )
        for key, value in changes:
            with self.subTest(key=key, value=value):
                rows = [dict(row) for row in self.rows]
                rows[0][key] = value
                with self.assertRaises(ValueError):
                    self.load_rows(rows)

    def test_csv_rejects_missing_duplicate_headers_and_extra_cells(self):
        original = DATA.read_text(encoding="utf-8-sig")
        with tempfile.TemporaryDirectory(prefix="chatbot-malformed-") as directory:
            path = Path(directory) / DATA_NAME
            for text in ("", original.replace("Total Revenue", "Company", 1)):
                with self.subTest(text=text[:40]):
                    path.write_text(text, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        load_data(path)
            lines = original.splitlines()
            lines[1] += ",extra"
            path.write_text("\n".join(lines), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_data(path)

    def run_cli(self, *args, input_text=None, script=None, cwd=None):
        return subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(script or ROOT / "chatbot.py"), *args],
            input=input_text, capture_output=True, text=True, cwd=cwd, timeout=15,
        )

    def test_cli_single_query(self):
        result = self.run_cli(
            "--data", str(DATA), "--query", "Microsoft total revenue in 2025"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("USD 281,724 million", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_cli_interactive_state_and_exit(self):
        result = self.run_cli(
            "--data", str(DATA),
            input_text="total revenue\nApple\n2024\nunknown\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for fragment in ("Which company", "Apple FY2025", "Apple FY2024", "Sorry", "Goodbye"):
            self.assertIn(fragment, result.stdout)

    def test_cli_eof_exits_cleanly(self):
        result = self.run_cli("--data", str(DATA), input_text="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Goodbye", result.stdout)

    def test_cli_missing_or_malformed_data_has_actionable_error(self):
        with tempfile.TemporaryDirectory(prefix="chatbot-cli-error-") as directory:
            path = Path(directory) / DATA_NAME
            for exists in (False, True):
                with self.subTest(exists=exists):
                    if exists:
                        path.write_text("invalid\n", encoding="utf-8")
                    result = self.run_cli("--data", str(path), "--query", "Apple revenue")
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("Data error:", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)

    def test_portable_script_finds_csv_from_an_unrelated_working_directory(self):
        with tempfile.TemporaryDirectory(prefix="chatbot-portable-") as directory:
            folder = Path(directory)
            package = folder / "submission"
            package.mkdir()
            shutil.copyfile(ROOT / "chatbot.py", package / "chatbot.py")
            shutil.copyfile(DATA, package / DATA_NAME)
            result = self.run_cli(
                "--query", "Tesla operating cash flow in 2025",
                script=package / "chatbot.py", cwd=folder,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("USD 14,747 million", result.stdout)


if __name__ == "__main__":
    unittest.main()
