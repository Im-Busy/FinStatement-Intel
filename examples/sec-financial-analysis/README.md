# SEC Financial Analysis

Analyze Microsoft, Tesla and Apple across fiscal 2023-2025 and query the
results with a rule-based command-line chatbot. The dataset covers revenue,
consolidated net income, assets, liabilities and operating cash flow.

## Setup

Run these commands from `examples/sec-financial-analysis` with Python
3.11-3.13 and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked --extra report --extra sec-source-review
uv run --locked --no-sync python build_workbook.py
```

The workbook builds from the bundled observations and filing registry. Reports
go in `outputs/`, and verification results go in `evidence/`. Set
`SEC_FINANCIAL_ANALYSIS_OUTPUT` or `SEC_FINANCIAL_ANALYSIS_EVIDENCE` to choose
different directories.

## Validate And Build The Report

`sources.json` identifies the nine original SEC Form 10-K filings.
`extracted_financials.json` records the manually transcribed values and
statement labels. The independent SEC CompanyFacts check matches each
observation by its original accession, unit and reporting period.

Set `SEC_USER_AGENT` in your shell to your application name and contact
address before running the online check. See the [SEC EDGAR API
documentation](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
and [automated access guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data).

```sh
uv run --locked --no-sync python validate_sec_facts.py
```

For offline validation, supply a directory with all three SEC CompanyFacts
snapshots and their matching `sec-validation.json` manifest. The validator
checks each snapshot's CIK, URL and SHA-256. Obtain these files separately.

```sh
uv run --locked --no-sync python validate_sec_facts.py --facts-dir PATH_TO_SNAPSHOTS
```

After the workbook and validation steps succeed, build the notebook and HTML
report, export the CSV, and run the checks:

```sh
uv run --locked --no-sync python build_submission.py
uv run --locked --no-sync python verify_submission.py
uv run --locked --no-sync python verify_html.py
uv run --locked --no-sync python -m unittest discover -v
```

## Output Files

| File | Content |
| --- | --- |
| `financial_data_2023_2025.xlsx` | Original 10-K inputs, filing links, year-over-year growth, ratios and compound annual growth |
| `financial_data_2023_2025.csv` | Nine company-year records with filing provenance and reporting basis |
| `financial_observations.csv` | Forty-five metric-level records with statement labels, periods and sources |
| `financial_analysis_2023_2025.ipynb` | Executed analysis with methodology and two charts |
| `financial_analysis_2023_2025.html` | Self-contained report with the same charts |

Amounts are in USD millions and years refer to the companies' fiscal years.
`Net Income` uses the consolidated statement line before allocating income
to noncontrolling interests. The CSV also records Tesla's income attributable
to common stockholders in a separate column. The verification scripts check
workbook formulas and cached values, notebook execution, and HTML structure.

## Financial Chatbot

The chatbot uses the generated CSV and the Python standard library. See
[CHATBOT.md](CHATBOT.md) for supported queries and conversation controls.

```sh
uv run --locked --no-sync python chatbot.py --data outputs/financial_data_2023_2025.csv --query "Microsoft revenue in 2025"
uv run --locked --no-sync python build_chatbot_submission.py
```

The archive includes the chatbot, CSV, regression tests and documentation.
Its build checks test both the unpacked package and the extracted ZIP with
Python's isolated mode and third-party site packages disabled.

## Review Filing Tables

With `SEC_USER_AGENT` set, request a filing and extract its statement rows:

```sh
uv run --locked --no-sync python review_sources.py --company Apple --year 2025
```

Results include the filing URL and source hash.
