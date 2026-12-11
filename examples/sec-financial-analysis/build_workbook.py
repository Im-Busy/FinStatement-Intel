"""Build the source-linked workbook from the preserved manual observations."""

import argparse
import json
import math
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
import xlsxwriter

from analysis import GROWTH_COLUMNS, METRICS, add_trends, endpoint_changes
from project_paths import EVIDENCE_DIR, OUTPUT_DIR, PROJECT_ROOT

DATA_NAME = "financial_data_2023_2025.xlsx"
SOURCE_PATH = PROJECT_ROOT / "sources.json"
EXTRACTION_PATH = PROJECT_ROOT / "extracted_financials.json"
OUTPUT_PATH = OUTPUT_DIR / DATA_NAME
NUMBER_FORMAT = '#,##0;(#,##0);"-"'
PERCENT_FORMAT = '0.0%;(0.0%);"-"'
INK = "#172E35"
HEADER = "#253D45"
SOURCE_BLUE = "#1957A6"


def _number(value: Any) -> float | int | None:
    """Convert a pandas scalar to a value supported by XlsxWriter."""
    if pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def _cached(value: Any) -> int | float | str:
    """Return the deterministic displayed result for a workbook formula."""
    result = _number(value)
    return "n.a." if result is None else result


def _source_cell(column: str, source_id: str) -> str:
    """Return an input lookup that remains stable when the input rows move."""
    return (
        f'INDEX(Data!${column}$6:${column}$14,'
        f'MATCH("{source_id}",Data!$J$6:$J$14,0))'
    )


def _frame(records: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> pd.DataFrame:
    """Build the calculation input without changing the stored observations."""
    rows = []
    for record in records:
        source = sources[record["source_id"]]
        rows.append({
            "Company": source["company"],
            "Fiscal Year": source["fiscal_year"],
            **{
                metric: record[key]
                for key, metric in zip(
                    ("revenue", "net_income", "assets", "liabilities", "operating_cash_flow"),
                    METRICS,
                    strict=True,
                )
            },
        })
    return pd.DataFrame(rows)


def _formats(workbook: xlsxwriter.Workbook) -> dict[str, Any]:
    """Create the workbook's reusable cell formats."""
    return {
        "title": workbook.add_format({
            "font_name": "Arial", "font_size": 15, "bold": True, "font_color": HEADER,
            "bottom": 1, "bottom_color": "#8BA1A7",
        }),
        "subtitle": workbook.add_format({
            "font_name": "Arial", "font_size": 10, "italic": True, "font_color": "#52666C",
        }),
        "header": workbook.add_format({
            "bold": True, "font_color": "#FFFFFF", "bg_color": HEADER,
            "align": "center", "valign": "vcenter", "text_wrap": True,
        }),
        "text": workbook.add_format({"font_name": "Arial", "font_color": INK, "valign": "vcenter"}),
        "number": workbook.add_format({
            "font_name": "Arial", "font_color": SOURCE_BLUE,
            "num_format": NUMBER_FORMAT, "align": "right", "valign": "vcenter",
        }),
        "date": workbook.add_format({
            "font_name": "Arial", "font_color": SOURCE_BLUE,
            "num_format": "yyyy-mm-dd", "align": "right", "valign": "vcenter",
        }),
        "percent": workbook.add_format({
            "font_name": "Arial", "num_format": PERCENT_FORMAT,
            "align": "right", "valign": "vcenter",
        }),
        "ratio": workbook.add_format({
            "font_name": "Arial", "num_format": '0.00"x"', "align": "right", "valign": "vcenter",
        }),
        "link": workbook.add_format({"font_color": "#246058", "underline": True}),
        "note": workbook.add_format({
            "font_name": "Arial", "font_size": 10, "font_color": INK,
            "text_wrap": True, "valign": "top",
        }),
        "section": workbook.add_format({"bold": True, "font_color": HEADER}),
        "center": workbook.add_format({"align": "center", "valign": "vcenter"}),
        "negative": workbook.add_format({"font_color": "#A12D35"}),
    }


def _write_inputs(
    worksheet: Any,
    records: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    formats: dict[str, Any],
) -> None:
    worksheet.hide_gridlines(2)
    worksheet.set_default_row(23)
    worksheet.set_tab_color("#D9D1BF")
    worksheet.set_column("A:A", 17)
    worksheet.set_column("B:B", 12)
    worksheet.set_column("C:C", 23)
    worksheet.set_column("D:D", 17)
    worksheet.set_column("E:G", 17)
    worksheet.set_column("H:H", 18)
    worksheet.set_column("I:I", 26)
    worksheet.set_column("J:J", 17)
    worksheet.merge_range(
        "A2:J2", "Financial Statement Inputs", formats["title"],
    )
    worksheet.merge_range(
        "A3:J3",
        "USD millions. Original fiscal-year 10-K values. "
        "Net income is consolidated, before noncontrolling interests.",
        formats["subtitle"],
    )
    headers = [
        "Company", "Fiscal Year", "Fiscal Year Start", "Fiscal Year End",
        *METRICS, "Source ID",
    ]
    worksheet.set_row(4, 48, formats["header"])
    worksheet.write_row(4, 0, headers, formats["header"])
    for row_index, record in enumerate(records, start=5):
        source = sources[record["source_id"]]
        values = [
            source["company"],
            source["fiscal_year"],
            datetime.fromisoformat(source["period_start"]),
            datetime.fromisoformat(source["period_end"]),
            *[record[key] for key in (
                "revenue", "net_income", "assets", "liabilities", "operating_cash_flow",
            )],
            record["source_id"],
        ]
        for column, value in enumerate(values):
            if column in (2, 3):
                worksheet.write_datetime(row_index, column, value, formats["date"])
            elif 4 <= column <= 8:
                worksheet.write_number(row_index, column, value, formats["number"])
            elif column == 9:
                worksheet.write(row_index, column, value, formats["center"])
            else:
                worksheet.write(row_index, column, value, formats["text"])
    worksheet.autofilter("A5:J14")
    worksheet.freeze_panes(5, 2)

    worksheet.write("A17", "Additional Statement Controls (USD millions)", formats["section"])
    control_headers = [
        "Company", "Fiscal Year", "Net Income Attributable to Common", "Parent Equity",
        "Noncontrolling Equity", "Redeemable Noncontrolling Equity",
        "Noncontrolling Income", "Source ID",
    ]
    worksheet.set_row(18, 48, formats["header"])
    worksheet.write_row(18, 0, control_headers, formats["header"])
    for row_index, record in enumerate(records, start=19):
        source = sources[record["source_id"]]
        values = [
            source["company"], source["fiscal_year"], record["net_income_common"],
            record["parent_equity"], record["noncontrolling_equity"],
            record["redeemable_noncontrolling_equity"], record["noncontrolling_income"],
            record["source_id"],
        ]
        for column, value in enumerate(values):
            worksheet.write(
                row_index, column, value,
                formats["number"] if 2 <= column <= 6 else formats["text"],
            )

    worksheet.write("A31", "Filing References", formats["section"])
    worksheet.set_row(32, 36, formats["header"])
    worksheet.write_row(32, 0, ["Source ID", "Filing Date", "Accession"], formats["header"])
    worksheet.write("E33", "SEC 10-K URL", formats["section"])
    for index, record in enumerate(records):
        source = sources[record["source_id"]]
        row_index = 33 + index
        worksheet.write(row_index, 0, source["id"], formats["center"])
        filed = datetime.fromisoformat(source["filing_date"])
        worksheet.write_datetime(row_index, 1, filed, formats["date"])
        worksheet.write(row_index, 2, source["accession"], formats["center"])
        worksheet.write_url(row_index, 4, source["url"], formats["link"], string=source["url"])
    worksheet.set_column("E:E", 78)

    worksheet.write("A45", "Definitions and Comparison Limits", formats["section"])
    notes = [
        "All five metrics are in Part II, Item 8, in the consolidated income/operations, "
        "balance-sheet and cash-flow statements.",
        "Revenue labels: Microsoft = Total revenue; Tesla = Total revenues; "
        "Apple = Total net sales. Operating cash-flow labels differ by issuer.",
        "Net income is the consolidated line, not Tesla's common-stockholder result or EPS numerator.",
        "Assets and liabilities are fiscal-year-end stocks. Revenue, earnings and operating cash flow "
        "cover the fiscal year.",
        "Apple FY2023 spans 53 weeks; FY2024 and FY2025 span 52. Microsoft ends in June, "
        "Apple in September, and Tesla in December.",
        "Apple's FY2024 tax charge and Tesla's FY2023 tax benefit affect comparability. "
        "Tesla adopted crypto fair-value accounting from January 1, 2024.",
        "No missing values were imputed. Original 10-K observations are not a current-restatement "
        "or investment-advice dataset.",
    ]
    for index, note in enumerate(notes, start=46):
        worksheet.merge_range(index, 0, index, 9, note, formats["note"])
        worksheet.set_row(index, 34)


def _write_analysis(
    worksheet: Any,
    records: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    trends: pd.DataFrame,
    cagr: pd.DataFrame,
    formats: dict[str, Any],
) -> None:
    worksheet.hide_gridlines(2)
    worksheet.set_default_row(23)
    worksheet.set_tab_color(HEADER)
    worksheet.set_column("A:A", 17)
    worksheet.set_column("B:B", 12)
    worksheet.set_column("C:F", 17)
    worksheet.set_column("G:G", 21)
    worksheet.set_column("H:J", 20)
    worksheet.set_column("K:K", 27)
    worksheet.merge_range(
        "A2:K2", "Financial Trends", formats["title"],
    )
    worksheet.merge_range(
        "A3:K3",
        "Fiscal 2023-2025. YoY rates use the preceding fiscal year; "
        "2023 has no in-range baseline. n.a. = unavailable.",
        formats["subtitle"],
    )
    headers = [
        "Company", "Fiscal Year", "Revenue YoY", "Net Income YoY", "Assets YoY",
        "Liabilities YoY", "Operating Cash Flow YoY", "Net Margin",
        "Operating Cash Flow Margin", "Liabilities / Assets",
        "Operating Cash Flow / Net Income",
    ]
    worksheet.set_row(4, 48, formats["header"])
    worksheet.write_row(4, 0, headers, formats["header"])
    metric_columns = ("E", "F", "G", "H", "I")
    ratio_definitions = (
        ("F", "E"), ("I", "E"), ("H", "G"), ("I", "F"),
    )
    trend_lookup = trends.set_index(["Company", "Fiscal Year"])

    for row_index, record in enumerate(records, start=5):
        source = sources[record["source_id"]]
        company, year = source["company"], source["fiscal_year"]
        worksheet.write_formula(
            row_index, 0, f"={_source_cell('A', source['id'])}", formats["text"], company,
        )
        worksheet.write_formula(
            row_index, 1, f"={_source_cell('B', source['id'])}", formats["center"], year,
        )
        for growth_index, column in enumerate(metric_columns):
            column_index = growth_index + 2
            if year == 2023:
                expression = '="n.a."'
            else:
                previous_id = f"{source['ticker']}-{year - 1}"
                current = _source_cell(column, source["id"])
                previous = _source_cell(column, previous_id)
                expression = (
                    f'=IF(OR(ISBLANK({current}),ISBLANK({previous}),'
                    f'NOT(ISNUMBER({current})),NOT(ISNUMBER({previous})),'
                    f'{previous}<=0),"n.a.",{current}/{previous}-1)'
                )
            cached = _cached(
                trend_lookup.loc[(company, year), GROWTH_COLUMNS[growth_index]] / 100
            )
            worksheet.write_formula(
                row_index, column_index, expression, formats["percent"], cached,
            )
        for offset, (numerator, denominator) in enumerate(ratio_definitions, start=7):
            top = _source_cell(numerator, source["id"])
            bottom = _source_cell(denominator, source["id"])
            expression = (
                f'=IF(OR(ISBLANK({top}),ISBLANK({bottom}),NOT(ISNUMBER({top})),'
                f'NOT(ISNUMBER({bottom})),{bottom}<=0),"n.a.",{top}/{bottom})'
            )
            metric = (
                "Net Margin (%)", "Operating Cash Flow Margin (%)",
                "Liabilities / Assets (%)", "Operating Cash Flow / Net Income",
            )[offset - 7]
            value = trend_lookup.loc[(company, year), metric]
            cached = _cached(value / 100 if metric != "Operating Cash Flow / Net Income" else value)
            cell_format = formats["ratio"] if metric == "Operating Cash Flow / Net Income" else formats["percent"]
            worksheet.write_formula(row_index, offset, expression, cell_format, cached)

    worksheet.autofilter("A5:K14")
    worksheet.freeze_panes(5, 2)
    worksheet.conditional_format("C6:G14", {
        "type": "cell", "criteria": "<", "value": 0, "format": formats["negative"],
    })
    worksheet.write("A18", "Annualized Change, FY2023 to FY2025", formats["section"])
    cagr_headers = [
        "Company", "Revenue CAGR", "Net Income CAGR", "Assets CAGR",
        "Liabilities CAGR", "Operating Cash Flow CAGR",
    ]
    worksheet.set_row(19, 48, formats["header"])
    worksheet.write_row(19, 0, cagr_headers, formats["header"])
    ticker_by_company = {
        source["company"]: source["ticker"] for source in sources.values()
    }
    for row_index, company in enumerate(("Apple", "Microsoft", "Tesla"), start=20):
        ticker = ticker_by_company[company]
        source_id = f"{ticker}-2023"
        source = sources[source_id]
        worksheet.write_formula(
            row_index, 0, f"={_source_cell('A', source_id)}", formats["text"], company,
        )
        for offset, column in enumerate(metric_columns, start=1):
            first = _source_cell(column, source_id)
            last = _source_cell(column, f"{ticker}-2025")
            formula = (
                f'=IF(OR(ISBLANK({first}),ISBLANK({last}),NOT(ISNUMBER({first})),'
                f'NOT(ISNUMBER({last})),{first}<=0,{last}<=0),"n.a.",({last}/{first})^(1/2)-1)'
            )
            cached = _cached(cagr.loc[company, METRICS[offset - 1]] / 100)
            worksheet.write_formula(row_index, offset, formula, formats["percent"], cached)
    worksheet.merge_range(
        "A26:K26",
        "CAGR covers two fiscal-year intervals. It does not normalize Apple's 53-week FY2023 "
        "or changes in accounting basis.",
        formats["note"],
    )
    worksheet.merge_range(
        "A27:K27",
        "Net income includes noncontrolling interests. Liabilities / assets is not a debt ratio. "
        "Operating cash flow is not free cash flow.",
        formats["note"],
    )
    worksheet.merge_range(
        "A28:K28",
        "See the notebook for fiscal-calendar caveats, unusual tax items and interpretation. "
        "Source data and filing links are on Data.",
        formats["note"],
    )


def _verify_workbook(
    path: Path,
    trends: pd.DataFrame,
    cagr: pd.DataFrame,
) -> list[dict[str, Any]]:
    """Compare stored formulas and cached results with the Python calculations."""
    formulas = openpyxl.load_workbook(path, data_only=False, read_only=True)
    values = openpyxl.load_workbook(path, data_only=True, read_only=True)
    formula_sheet = formulas["Analysis"]
    value_sheet = values["Analysis"]
    expected_rows = trends.set_index(["Company", "Fiscal Year"])
    checks = []
    keys = trends[["Company", "Fiscal Year"]].itertuples(index=False, name=None)
    for row_index, (company, year) in enumerate(keys, start=6):
        for column in range(3, 12):
            formula = formula_sheet.cell(row_index, column)
            actual = value_sheet.cell(row_index, column).value
            if formula.data_type != "f":
                raise ValueError(f"Missing formula at Analysis!{formula.coordinate}")
            if column <= 7:
                expected = _cached(expected_rows.loc[(company, year), GROWTH_COLUMNS[column - 3]] / 100)
            else:
                metric = (
                    "Net Margin (%)", "Operating Cash Flow Margin (%)",
                    "Liabilities / Assets (%)", "Operating Cash Flow / Net Income",
                )[column - 8]
                expected_value = expected_rows.loc[(company, year), metric]
                if metric != "Operating Cash Flow / Net Income":
                    expected_value /= 100
                expected = _cached(expected_value)
            passed = (
                actual == expected if isinstance(expected, str)
                else isinstance(actual, (int, float)) and math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)
            )
            checks.append({
                "cell": f"Analysis!{formula.coordinate}",
                "formula": formula.value,
                "actual": actual,
                "expected": expected,
                "passed": passed,
            })
            if not passed:
                formulas.close()
                values.close()
                raise ValueError(f"Cached workbook result differs at {formula.coordinate}")
    for row_index, company in enumerate(("Apple", "Microsoft", "Tesla"), start=21):
        for column, metric in enumerate(METRICS, start=2):
            formula = formula_sheet.cell(row_index, column)
            actual = value_sheet.cell(row_index, column).value
            expected = _cached(cagr.loc[company, metric] / 100)
            if formula.data_type != "f" or not (
                actual == expected if isinstance(expected, str)
                else isinstance(actual, (int, float)) and math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)
            ):
                formulas.close()
                values.close()
                raise ValueError(f"Cached CAGR differs at {formula.coordinate}")
            checks.append({
                "cell": f"Analysis!{formula.coordinate}",
                "formula": formula.value,
                "actual": actual,
                "expected": expected,
                "passed": True,
            })
    formulas.close()
    values.close()
    return checks


def build_workbook(
    output_dir: Path = OUTPUT_DIR,
    evidence_dir: Path | None = EVIDENCE_DIR,
) -> dict[str, Any]:
    """Create and verify the workbook from the as-filed source records."""
    sources_list = json.loads(SOURCE_PATH.read_text(encoding="utf-8"))
    extraction = json.loads(EXTRACTION_PATH.read_text(encoding="utf-8"))
    sources = {item["id"]: item for item in sources_list}
    records = extraction["records"]
    if len(records) != 9 or set(sources) != {record["source_id"] for record in records}:
        raise ValueError("Expected one source filing for each of the nine manual records.")
    input_frame = _frame(records, sources)
    trends = add_trends(input_frame)
    _, cagr = endpoint_changes(input_frame)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if evidence_dir is not None:
        Path(evidence_dir).mkdir(parents=True, exist_ok=True)
    output_path = output_dir / DATA_NAME
    with tempfile.NamedTemporaryFile(
        prefix="financial-data-", suffix=".xlsx", dir=output_dir, delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)

    workbook = xlsxwriter.Workbook(temporary_path)
    workbook.set_properties({
        "title": "Financial Statements, Fiscal 2023-2025",
        "author": "SEC Financial Analysis",
        "comments": "Original 10-K observations with deterministic calculated results.",
    })
    formats = _formats(workbook)
    data_sheet = workbook.add_worksheet("Data")
    analysis_sheet = workbook.add_worksheet("Analysis")
    try:
        _write_inputs(data_sheet, records, sources, formats)
        _write_analysis(analysis_sheet, records, sources, trends, cagr, formats)
    finally:
        workbook.close()
    try:
        checks = _verify_workbook(temporary_path, trends, cagr)
        os.replace(temporary_path, output_path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise

    result = {
        "workbook": str(output_path),
        "input_observations": 45,
        "formula_cells_checked": len(checks),
        "cached_values_matched": all(item["passed"] for item in checks),
        "spreadsheet_recalculation": "Not required to verify cached results; Excel GUI not tested.",
    }
    if evidence_dir is not None:
        Path(evidence_dir, "workbook-recalculation-checks.json").write_text(
            json.dumps(checks, indent=2), encoding="utf-8",
        )
        Path(evidence_dir, "workbook-verification.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8",
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    print(json.dumps(build_workbook(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
