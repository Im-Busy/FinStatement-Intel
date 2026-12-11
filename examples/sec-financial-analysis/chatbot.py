"""Rule-based financial chatbot for the fiscal 2023-2025 SEC dataset."""

import argparse
import csv
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

DATA_NAME = "financial_data_2023_2025.csv"
COMPANIES = {"Apple": "AAPL", "Microsoft": "MSFT", "Tesla": "TSLA"}
YEARS = (2023, 2024, 2025)
METRICS = {
    "revenue": ("Total Revenue", ("total revenue", "revenue")),
    "net_income": ("Net Income", ("net income",)),
    "assets": ("Total Assets", ("total assets", "assets")),
    "liabilities": ("Total Liabilities", ("total liabilities", "liabilities")),
    "cash_flow": (
        "Cash Flow from Operating Activities",
        ("cash flow from operating activities", "operating cash flow"),
    ),
}
BASIS = "Original fiscal-year 10-K; consolidated net income"
FILLERS = set(
    "a an and are at can company did do does fiscal for from give has have how "
    "i in is it last latest me of over please show tell the to was were what "
    "about with year".split()
)
CHANGE_WORDS = {"change", "changed", "growth", "increase", "increased", "decrease", "decreased"}
UNSUPPORTED = (
    "Sorry, I can answer one predefined query at a time: total revenue, net "
    "income and its year-over-year change, total assets, total liabilities, "
    "or operating cash flow. Coverage: Apple, Microsoft and Tesla, FY2023-2025. "
    "Type help for examples."
)
HELP = """Predefined queries (add a company or ticker and fiscal year):
  What is the total revenue?
  How has net income changed over the last year?
  What are the total assets?
  What are the total liabilities?
  What is the cash flow from operating activities?

Example: What is the total revenue for Microsoft in 2025?
Follow-ups: And Apple? / What about 2024?
Omit the year to use the selected year, or FY2025 if none is selected.
Use latest to select the latest year in this dataset, not live data.
Commands: help, companies, years, source (last answer), reset, quit.
Amounts: USD millions. Years: fiscal years. Net income: consolidated."""


@dataclass(frozen=True)
class Record:
    company: str
    year: int
    period_end: str
    filing_date: str
    source_id: str
    source_url: str
    values: dict[str, Decimal]


def load_data(path):
    """Validate the complete nine-row handoff, without changing the CSV."""
    required = {
        "Company", "Fiscal Year", "Fiscal Year End", "Filing Date", "Source ID",
        "Source URL", "Currency", "Scale", "Reporting Basis",
        *(column for column, _ in METRICS.values()),
    }
    records = {}
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)) or not required.issubset(headers):
            raise ValueError("CSV has missing or duplicate required columns.")
        for number, row in enumerate(reader, start=2):
            try:
                if None in row or any(row.get(key) in (None, "") for key in required):
                    raise ValueError("Missing fields or extra cells.")
                company = row["Company"]
                year = int(row["Fiscal Year"])
                if company not in COMPANIES or year not in YEARS:
                    raise ValueError("Unexpected company or fiscal year.")
                if (row["Currency"], row["Scale"], row["Reporting Basis"]) != (
                    "USD", "millions", BASIS
                ):
                    raise ValueError("Expected USD millions and original consolidated-income basis.")
                if row["Source ID"] != f"{COMPANIES[company]}-{year}":
                    raise ValueError("Source ID does not match company and year.")
                period_end = date.fromisoformat(row["Fiscal Year End"])
                filing_date = date.fromisoformat(row["Filing Date"])
                if period_end.year != year or filing_date < period_end:
                    raise ValueError("Invalid fiscal-year end or filing date.")
                source = urlsplit(row["Source URL"])
                if (
                    source.scheme != "https"
                    or source.netloc != "www.sec.gov"
                    or not source.path.startswith("/Archives/edgar/data/")
                ):
                    raise ValueError("Expected a public SEC filing URL.")
                values = {
                    key: Decimal(row[column]) for key, (column, _) in METRICS.items()
                }
                if not all(value.is_finite() for value in values.values()):
                    raise ValueError("Financial amounts must be finite.")
                if any(values[key] < 0 for key in ("revenue", "assets", "liabilities")):
                    raise ValueError("Revenue, assets and liabilities must be nonnegative.")
                key = company, year
                if key in records:
                    raise ValueError("Duplicate company-year.")
                records[key] = Record(
                    company, year, period_end.isoformat(), filing_date.isoformat(),
                    row["Source ID"], row["Source URL"], values,
                )
            except (ValueError, InvalidOperation) as error:
                raise ValueError(f"CSV row {number}: {error}") from error
    expected = {(company, year) for company in COMPANIES for year in YEARS}
    if set(records) != expected:
        raise ValueError("Expected exactly nine company-years for fiscal 2023-2025.")
    return records


def normalize(query):
    text = query.lower().replace("\u2019", "'")
    text = re.sub(r"(?<=[a-z])'s\b", "", text)
    text = re.sub(r"\bfy\s*(\d{4})\b", r" \1 ", text)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def money(value):
    return f"USD {value:,.0f} million"


class FinancialChatbot:
    def __init__(self, records):
        self.records = records
        self.reset()

    def reset(self):
        self.company = None
        self.year = None
        self.intent = None
        self.last_sources = ()

    def respond(self, query):
        text = normalize(query)
        if text == "help":
            return HELP
        if text == "companies":
            return ", ".join(f"{name} ({ticker})" for name, ticker in COMPANIES.items())
        if text == "years":
            return "Available fiscal years: 2023, 2024, 2025."
        if text == "reset":
            self.reset()
            return "Conversation reset. Select a company or ask a predefined query."
        if text == "source":
            if not self.last_sources:
                return "Ask a financial question first; there is no answer to cite yet."
            return "\n".join(
                f"{record.source_id}: period ended {record.period_end}; "
                f"filed {record.filing_date}; {record.source_url}"
                for record in self.last_sources
            )
        if not text:
            return "Please enter a predefined query, or type help."

        years = {int(year) for year in re.findall(r"\b\d{4}\b", text)}
        if len(years) > 1:
            return "Please ask about one fiscal year at a time."
        if years - set(YEARS):
            return "That fiscal year is unavailable. Choose 2023, 2024 or 2025."
        if years and "latest" in text.split():
            return "Choose either a fiscal year or latest, not both."
        remainder = re.sub(r"\b\d{4}\b", " ", text)
        companies = set()
        for company, ticker in COMPANIES.items():
            remainder, count = re.subn(
                rf"\b(?:{company.lower()}|{ticker.lower()})\b", " ", remainder
            )
            if count:
                companies.add(company)
        if len(companies) > 1:
            return "Please ask about one company at a time."

        intents = set()
        for intent, (_, phrases) in METRICS.items():
            for phrase in phrases:
                remainder, count = re.subn(rf"\b{phrase}\b", " ", remainder)
                if count:
                    intents.add(intent)
        if len(intents) > 1:
            return "Please ask about one financial metric at a time."
        intent = next(iter(intents), self.intent)
        words = set(remainder.split())
        # A closed vocabulary keeps unknown entities or qualifiers from using stale context.
        if words - FILLERS - CHANGE_WORDS:
            return UNSUPPORTED
        if (words & CHANGE_WORDS or "last" in words) and intent != "net_income":
            return UNSUPPORTED
        if not (years or companies or intents or "latest" in words):
            return UNSUPPORTED

        company = next(iter(companies), self.company)
        year = next(iter(years), self.year)
        if "latest" in words:
            year = None
        if company is None:
            self.intent, self.year = intent, year
            return "Which company: Apple (AAPL), Microsoft (MSFT), or Tesla (TSLA)?"
        if year is None:
            year = max(value for name, value in self.records if name == company)
        self.company, self.year, self.intent = company, year, intent
        if intent is None:
            return f"Selected {company}, FY{year}. Ask a predefined query or type help."
        record = self.records[company, year]
        label = METRICS[intent][0].lower()
        if intent == "net_income":
            label = "consolidated net income"
        verb = "were" if intent in {"assets", "liabilities"} else "was"
        answer = f"{company} FY{year}: {label} {verb} {money(record.values[intent])}."
        sources = [record]
        if intent == "net_income":
            previous = self.records.get((company, year - 1))
            if previous is None:
                answer += (
                    f" Year-over-year change is unavailable: FY{year - 1} "
                    "is outside this dataset."
                )
            else:
                sources.append(previous)
                base = previous.values[intent]
                change = record.values[intent] - base
                if change == 0:
                    answer += f" Net income was unchanged from FY{year - 1}."
                else:
                    direction = "increased" if change > 0 else "decreased"
                    answer += (
                        f" Net income {direction} by {money(abs(change))} "
                        f"from FY{year - 1} ({money(base)})."
                    )
                if base > 0:
                    answer += f" Year-over-year change: {change / base * 100:+.2f}%."
                else:
                    answer += (
                        " Percentage change is unavailable because prior-year "
                        "net income was zero or negative."
                    )
        self.last_sources = tuple(sources)
        answer += (
            f" Fiscal year ended {record.period_end}. "
            f"Source: {', '.join(item.source_id for item in sources)}; original 10-K."
        )
        return answer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(__file__).with_name(DATA_NAME))
    parser.add_argument("--query", help="Answer one query without an interactive session.")
    args = parser.parse_args(argv)
    try:
        chatbot = FinancialChatbot(load_data(args.data))
    except (OSError, UnicodeError, ValueError, csv.Error) as error:
        parser.exit(2, f"Data error: {error}\n")
    if args.query is not None:
        print(chatbot.respond(args.query))
        return 0
    print("Financial Chatbot | Apple, Microsoft, Tesla | FY2023-2025 | USD millions")
    print("Historical data only. Type help for queries, or quit to exit.")
    while True:
        try:
            query = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return 0
        if normalize(query) in {"quit", "exit"}:
            print("Bot: Goodbye.")
            return 0
        print(f"Bot: {chatbot.respond(query)}")


if __name__ == "__main__":
    raise SystemExit(main())
