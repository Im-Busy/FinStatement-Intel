# Financial Chatbot Prototype

A Python command-line prototype that answers five predefined financial query
types using the source-linked fiscal 2023-2025 CSV.

## Run

Extract the ZIP. Use Python 3.11 or later:

```text
python chatbot.py
```

No third-party packages, API keys or network access are required.
The script finds the CSV beside itself, regardless of the working directory.
For a single answer:

```text
python chatbot.py --query "What is the total revenue for Microsoft in 2025?"
```

Use `--data PATH` to select a CSV from the SEC financial analysis example.

## Predefined Queries

| Query | Response |
| --- | --- |
| What is the total revenue? | Company-year total revenue |
| How has net income changed over the last year? | Consolidated net income, absolute change and percentage change against the preceding fiscal year |
| What are the total assets? | Company-year total assets |
| What are the total liabilities? | Company-year total liabilities |
| What is the cash flow from operating activities? | Company-year operating cash flow |

Add Apple, Microsoft or Tesla, or the ticker AAPL, MSFT or TSLA, and a fiscal
year from 2023 to 2025. `What is the net income?` also returns the net-income
answer, including the annual change when available.

The bot asks for a company if none is selected. It remembers the company,
fiscal year and metric, so `And Apple?` and `What about 2024?` reuse context.
Without a selected year, it uses FY2025, the latest year in this dataset.
`latest` selects that dataset year even after a different year was selected.
The phrase `over the last year` compares the selected fiscal year with its
preceding fiscal year; it does not mean the trailing twelve months.

`help` lists examples. `companies` and `years` list coverage. `source` shows
the original filing links for the last financial answer, including both
filings for a net-income change. `reset` clears context. `quit` or `exit`
ends the session.

## How It Works

The CSV loader validates all nine company-year rows, five numeric metrics,
units, original reporting basis, filing metadata and duplicate keys.
The parser normalizes case, punctuation, possessives and FY notation, then
matches predefined metric phrases and company aliases. A closed vocabulary
rejects unknown names and qualifiers before changing conversational context.
If/else response logic looks up the matching record and fills a fixed template.
This is rule-based logic; it does not call or train a language model.

Net income change equals current-year income minus prior-year income.
Percentage change equals that difference divided by prior-year income,
multiplied by 100. The bot reports percentage change only when the prior-year
income is positive. For FY2023 it reports the income value and explains that
FY2022 is unavailable. Each answer states the company, fiscal year, amount,
unit, fiscal-year end and source ID.

## Data And Limits

`financial_data_2023_2025.csv` is the workbook export. It contains
Apple, Microsoft and Tesla's fiscal 2023-2025 original 10-K values in USD
millions. `Net Income` is consolidated income before noncontrolling interests;
Tesla's common-stockholder income is a different column and is not substituted.
The CSV retains filing URLs, accession numbers, period dates and source IDs.
`data_provenance.json` records the file hash and reuse basis.

The bot supports a small documented vocabulary, one company, one fiscal year
and one metric per question. It handles unsupported questions with guidance.
It does not support arbitrary natural language, company comparisons, revenue
growth, ratios, charts, forecasts, live financial data or investment advice.
Companies have different fiscal-year ends, and the original-as-filed basis
can differ from later restated comparatives. Net-income changes describe the
numbers; they do not establish business causes or recurring profitability.

## Demonstration And Tests

`demo_transcript.txt` records an actual scripted CLI session covering all five
queries, context follow-ups, unsupported inputs, source links and reset.
`test_results.txt` contains actual test output and exit codes.
Rerun the included tests with:

```text
python -m unittest -v test_chatbot
```

Tests cover the 45 company/year/metric combinations, independently checked
amounts and changes, ticker aliases, state, malformed CSV, reporting basis,
unsupported requests, and the actual CLI from an unrelated working directory.

## Package Contents

The portable ZIP contains the command-line script, test suite, validated CSV,
data provenance, demonstration transcript and package test results. No model,
external service, package installation or network access is required to run it.
