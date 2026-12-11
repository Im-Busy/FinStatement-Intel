# FinStatement-Intel

A Python financial statement analysis pipeline for Cash Flow Statements, Income Statements and Balance Sheets. Extract data from SEC EDGAR or supported local documents, map line items, compute ratios and trends, flag potential issues, and render JSON, Markdown or HTML reports.

The [SEC financial analysis example](examples/sec-financial-analysis/README.md) builds a workbook and notebook from values transcribed from nine original 10-K filings. A rule-based CLI queries the exported data.

The package name remains `reading-cfs-is-bs`. Automated checks and scores support financial review; they do not certify accounting or legal compliance.

## Features

- **Ticker extraction** from SEC companyfacts and supplemental 10-K XBRL instances; optional HTML, PDF and OCR escalation with `--source auto`
- **Local document extraction** for text/scanned PDFs, images, DOCX and XLSX, with format-specific dependencies and limits below
- **22 ratios and financial metrics** across profitability, liquidity, solvency, efficiency and cash flow quality, including free cash flow and working capital
- **11 red flag checks** in `detect_all_red_flags()`, with severity labels
- **5 cross-statement validation checks** (earnings quality, revenue quality, demand health, depreciation consistency, interest consistency)
- **Heuristic 0-100 financial health scorecard** across 5 dimensions, plus trend and anomaly checks
- **Multi-format output** — JSON (machine), Markdown (readable), HTML (shareable)
- **US GAAP parser path** with label mapping and unit normalization; requested ticker history via `--periods` (default 5), subject to source availability

## Quick Start

```bash
# Install dependencies
uv sync

# Analyze SEC data and save a Markdown report
uv run main.py analyze AAPL --periods 5 --format markdown --output output/aapl_report.md

# Opt into the ticker fallback chain
uv run main.py extract MSFT --source auto

# Analyze a local text PDF; the ticker is positional
uv run main.py analyze AAPL --file statement.pdf --format html --output output/aapl_report.html
```

Use Python 3.13+ and run commands from the repository root after installing [uv](https://github.com/astral-sh/uv). Local document filenames above are examples; supply your own files.

The individual stages accept JSON from the preceding stage. For example, in a Bash shell:

```bash
mkdir -p output
uv run main.py extract MSFT --source edgar > output/extracted_data.json
uv run main.py parse output/extracted_data.json > output/parsed_data.json
uv run main.py ratio output/parsed_data.json > output/analyzed_data.json
uv run main.py report output/analyzed_data.json --format html --output output/msft_report.html
```

Check extraction status, warnings and mapped fields before interpreting the report. The examples were checked against CLI declarations; installation and runtime behavior were not tested in this documentation review.

## Extraction Routes and Dependencies

`--source edgar` is the default for ticker commands. It can supplement companyfacts with 10-K XBRL instances, but does not automatically run every other extractor. `--source auto` tries EDGAR, HTML, PDF and OCR in order, stopping at the first `SUCCESS` result with periods. Available filings, SEC access and extraction quality determine the usable history.

| Input | Current route | Requirements and limits |
|-------|---------------|-------------------------|
| Ticker | SEC companyfacts / 10-K XBRL; HTML, PDF and OCR handlers | Network access; availability of usable filings is not guaranteed |
| Local text PDF | Optional Camelot attempt, then PyMuPDF text/coordinate extraction | PyMuPDF is a core dependency; Camelot is not declared in the package extras |
| Local scanned PDF | First-page text-yield classification, then the OCR handler | `ocr` extra and a working OCR engine; the file router uses the default Tesseract path, not cloud vision fallback |
| PNG/JPG and other recognized images | Configured vision backend, then local OCR fallback | `vision` extra and backend settings for cloud vision; `ocr` extra and a working engine for local OCR |
| DOCX | Word table extraction | `docx` extra (`python-docx`); convert legacy `.doc` files first |
| XLSX | Worksheet scanning | `xlsx` extra (`openpyxl`); convert legacy `.xls` files first |

The router recognizes CSV/TSV extensions but has no extraction dispatch for them. Direct URL input and local HTML files are not routes in `--file`. Download or convert documents to a supported format first.

Install the extras needed for your documents, for example:

```bash
uv sync --extra docx --extra xlsx
```

The other declared extras are `ocr`, `vision` and `dev`; combine `--extra` options when you need more than one. Installing the `ocr` Python packages does not install the Tesseract executable. Image vision uses `--vision-backend openai_compatible` or `anthropic` with `VISION_API_KEY`, `VISION_MODEL` and, for compatible endpoints, `VISION_BASE_URL`. Choose settings supported by your provider. The default backend is local OCR.

`--periods` requests ticker history; it does not guarantee multiple years from a local document. Several local extractors return a single period with fiscal year `0` or an empty date when they cannot infer the period.

## Analysis and Reporting

[`ratio_calculator.py`](src/analysis/ratio_calculator.py) calls the profitability, liquidity, solvency, efficiency and cash-flow-quality modules. [`red_flag_detector.py`](src/analysis/red_flag_detector.py) wires 11 checks, including earnings quality, liquidity, leverage, interest coverage, negative equity and cash burn. [`cross_validator.py`](src/analysis/cross_validator.py) runs the five cross-statement comparisons listed above.

[`analyzer.py`](src/analysis/analyzer.py) combines these with trends, anomalies, scoring and peer comparisons when local peer samples are available. [`reporter.py`](src/reporting/reporter.py) assembles summaries, scorecards, findings and recommendations; [`main.py`](main.py) selects the JSON, Markdown or HTML renderer.

## Interpretation Limits

The public tree includes US GAAP, IFRS and Chinese-accounting mapping dictionaries, but [`parser.py`](src/parsing/parser.py) currently selects `us-gaap` and labels output `US GAAP`, `USD` and `millions`. The CLI has no accounting-standard switch. Additional dictionaries do not establish an end-to-end IFRS or jurisdiction-specific compliance workflow.

Review extracted values, source currencies, units, fiscal periods and unmapped labels against the filing. Several metrics use zero defaults for missing inputs or undefined ratios, which can affect flags and scores. Rule thresholds, a `PASS` result or a high score do not establish that a filing is complete, accurate or compliant.

## Pipeline Architecture

```
extractor → parser → analyzer → reporter
     ↓           ↓          ↓           ↓
raw data   structured  ratios +    report
           statements  red flags   (JSON/MD/HTML)
```

## Project Structure

```
src/
├── extraction/    # EDGAR, HTML, PDF, OCR, image, DOCX and XLSX routes
├── parsing/       # Label mapping, unit normalization, validation
├── analysis/      # Ratios, trends, red flags, scoring
├── reporting/     # Report generation (JSON, Markdown, HTML)
└── models/        # Financial dataclasses and enums

tests/             # Component and pipeline tests
data/              # Mapping dictionaries and peer-group definitions
skills/            # AI skill definitions
```

## Development

```bash
# Install the declared development extra
uv sync --extra dev

# Run tests
uv run pytest

# Lint
uv run ruff check src/ tests/
```

This review inspected tests for extraction, parsing, ratios, red flags, cross-statement checks and reporting. It did not run tests, install extras, contact SEC or vision services, or establish extraction accuracy across document formats.

## Documentation

The [multi-format blueprint](docs/blueprint-multi-format-extraction.md), [external-services audit](docs/external-services-audit.md) and [tech-stack insights](docs/tech-stack-insights.md) preserve dated design and research notes. Their desired features and historical gap tables are not current support matrices; use the source-linked routes above for the public implementation.

## License

This public snapshot does not include a license file or a license declaration in `pyproject.toml`. Confirm the owner's licensing terms before redistributing it.
