"""Verify the saved submission, including all Excel cached analytical results."""

import argparse
import json
from pathlib import Path

import nbformat
import numpy as np
import openpyxl
import pandas as pd
from bs4 import BeautifulSoup

from analysis import GROWTH_COLUMNS, METRICS, add_trends, endpoint_changes
from project_paths import EVIDENCE_DIR, OUTPUT_DIR, PROJECT_ROOT

ROOT = PROJECT_ROOT
OUTPUT = OUTPUT_DIR
EVIDENCE = EVIDENCE_DIR


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE)
    args = parser.parse_args(argv)
    output_dir = args.output_dir
    evidence_dir = args.evidence_dir
    data = pd.read_csv(output_dir / "financial_data_2023_2025.csv")
    trends = add_trends(data)
    workbook = openpyxl.load_workbook(output_dir / "financial_data_2023_2025.xlsx", data_only=True)
    formulas = openpyxl.load_workbook(output_dir / "financial_data_2023_2025.xlsx", data_only=False)
    ratio_columns = [
        "Net Margin (%)", "Operating Cash Flow Margin (%)",
        "Liabilities / Assets (%)", "Operating Cash Flow / Net Income",
    ]
    rate_checks = 0
    input_checks = 0
    for index, record in trends.iterrows():
        excel_row = index + 6
        for col_index, metric in enumerate(METRICS, start=5):
            assert workbook["Data"].cell(excel_row, col_index).value == record[metric]
            input_checks += 1
        assert workbook["Analysis"].cell(excel_row, 1).value == record["Company"]
        assert workbook["Analysis"].cell(excel_row, 2).value == record["Fiscal Year"]
        for col_index, metric in enumerate([*GROWTH_COLUMNS, *ratio_columns], start=3):
            expected = record[metric]
            if metric != "Operating Cash Flow / Net Income":
                expected /= 100
            actual = workbook["Analysis"].cell(excel_row, col_index).value
            if pd.isna(expected):
                assert actual == "n.a.", (record["Company"], metric, actual)
            else:
                assert np.isclose(actual, expected, rtol=1e-12, atol=1e-12), (metric, actual, expected)
            assert formulas["Analysis"].cell(excel_row, col_index).data_type == "f"
            rate_checks += 1
    _, cagr = endpoint_changes(data)
    cagr_checks = 0
    for row, company in enumerate(["Apple", "Microsoft", "Tesla"], start=21):
        for col, metric in enumerate(METRICS, start=2):
            assert np.isclose(workbook["Analysis"].cell(row, col).value, cagr.loc[company, metric] / 100)
            assert formulas["Analysis"].cell(row, col).data_type == "f"
            cagr_checks += 1
    errors = [
        f"{sheet.title}!{cell.coordinate}"
        for sheet in workbook for row in sheet for cell in row if cell.data_type == "e"
    ]
    assert not errors, errors
    for column in [3, 4]:
        for row in range(6, 15):
            assert hasattr(workbook["Data"].cell(row, column).value, "strftime")
    observations = pd.read_csv(output_dir / "financial_observations.csv")
    assert len(observations) == 45
    assert not observations.duplicated(["Company", "Fiscal Year", "Metric"]).any()
    for record in observations.to_dict("records"):
        amount = data.loc[
            data["Company"].eq(record["Company"]) & data["Fiscal Year"].eq(record["Fiscal Year"]),
            record["Metric"],
        ].iloc[0]
        assert amount == record["Value"]
        assert record["Source URL"].startswith("https://www.sec.gov/Archives/edgar/data/")
        assert record["Source Label"]
        assert record["Statement"]
    notebook = nbformat.read(
        output_dir / "financial_analysis_2023_2025.ipynb", as_version=4
    )
    nbformat.validate(notebook)
    executable = [cell for cell in notebook.cells if cell.cell_type == "code"]
    assert all(cell.execution_count is not None for cell in executable)
    assert not [
        item for cell in executable for item in cell.get("outputs", []) if item.output_type == "error"
    ]
    html = BeautifulSoup(
        (output_dir / "financial_analysis_2023_2025.html").read_text(encoding="utf-8"), "html.parser"
    )
    assert len(html.find_all("img")) == 2
    assert all(image["src"].startswith("data:image/png;base64,") for image in html.find_all("img"))
    assert not html.find_all("script")
    sources = json.loads((ROOT / "sources.json").read_text())
    for source in sources:
        assert html.find("a", href=source["url"]), source["id"]
    report = {
        "excel_input_values_match_csv": input_checks,
        "excel_annual_analysis_results_match_python": rate_checks,
        "excel_cagr_results_match_python": cagr_checks,
        "saved_excel_error_cells": errors,
        "observation_provenance_rows": len(observations),
        "executed_notebook_code_cells": len(executable),
        "sec_filing_links_present": len(sources),
        "embedded_chart_images": 2,
        "excel_gui_test": "Verified cached Excel results against Python calculations. Excel desktop recalculation was not run.",
    }
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / "saved-file-verification.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
