"""Convert the verified workbook, execute the analysis, and export the report."""

import argparse
import hashlib
import inspect
import json
import os
import sys
import tempfile
import textwrap
from pathlib import Path
from zoneinfo import ZoneInfo
from datetime import datetime

import nbformat
import pandas as pd
from bs4 import BeautifulSoup
from jupyter_client import KernelManager
from jupyter_client.kernelspec import KernelSpecManager
from nbclient import NotebookClient
from nbconvert import HTMLExporter

import analysis
from analysis import GROWTH_COLUMNS, METRICS, add_trends, endpoint_changes

from project_paths import EVIDENCE_DIR, OUTPUT_DIR, PROJECT_ROOT

ROOT = PROJECT_ROOT
OUTPUT = OUTPUT_DIR
EVIDENCE = EVIDENCE_DIR


def code(text):
    return nbformat.v4.new_code_cell(textwrap.dedent(text).strip())


def markdown(text):
    return nbformat.v4.new_markdown_cell(textwrap.dedent(text).strip())


def main(argv=None):
    global OUTPUT, EVIDENCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE)
    parser.add_argument("--validation-file", type=Path)
    args = parser.parse_args(argv)
    OUTPUT, EVIDENCE = args.output_dir, args.evidence_dir
    OUTPUT.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    extraction = json.loads((ROOT / "extracted_financials.json").read_text(encoding="utf-8"))
    by_id = {source["id"]: source for source in sources}
    validation_path = args.validation_file or (EVIDENCE / "sec-validation.json")
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    if validation["passed"] != validation["total"] or validation["total"] != 45:
        raise ValueError("SEC fact validation must report 45 passing observations.")
    workbook_path = OUTPUT / "financial_data_2023_2025.xlsx"
    data = pd.read_excel(workbook_path, sheet_name="Data", header=4, nrows=9, usecols="A:J")
    for index, record in enumerate(extraction["records"]):
        assert data.iloc[index]["Source ID"] == record["source_id"]
        expected = [
            record[key] for key in ["revenue", "net_income", "assets", "liabilities", "operating_cash_flow"]
        ]
        assert data.iloc[index][METRICS].tolist() == expected
        source = by_id[record["source_id"]]
        assert data.iloc[index]["Company"] == source["company"]
        assert data.iloc[index]["Fiscal Year"] == source["fiscal_year"]
        assert data.iloc[index]["Fiscal Year Start"].strftime("%Y-%m-%d") == source["period_start"]
        assert data.iloc[index]["Fiscal Year End"].strftime("%Y-%m-%d") == source["period_end"]
    controls = pd.DataFrame(extraction["records"]).rename(columns={
        "source_id": "Source ID", "net_income_common": "Net Income Attributable to Common",
        "parent_equity": "Parent Equity", "noncontrolling_equity": "Noncontrolling Equity",
        "redeemable_noncontrolling_equity": "Redeemable Noncontrolling Equity",
        "noncontrolling_income": "Noncontrolling Income",
    })
    extra = ["Net Income Attributable to Common", "Parent Equity", "Noncontrolling Equity",
             "Redeemable Noncontrolling Equity", "Noncontrolling Income"]
    data = data.merge(controls[["Source ID", *extra]], on="Source ID", validate="one_to_one")
    metadata = pd.DataFrame([{
        "Source ID": source["id"], "Ticker": source["ticker"],
        "Filing Date": source["filing_date"], "Accession": source["accession"],
        "Source URL": source["url"],
    } for source in sources])
    data = data.merge(metadata, on="Source ID", validate="one_to_one")
    data["Currency"] = "USD"
    data["Scale"] = "millions"
    data["Reporting Basis"] = "Original fiscal-year 10-K; consolidated net income"
    csv_path = OUTPUT / "financial_data_2023_2025.csv"
    data.to_csv(csv_path, index=False, date_format="%Y-%m-%d")

    observations = []
    for record in extraction["records"]:
        source = by_id[record["source_id"]]
        for key, label in zip(
            ["revenue", "net_income", "assets", "liabilities", "operating_cash_flow"], METRICS
        ):
            statement, source_label = extraction["statement_labels"][source["company"]][key]
            observations.append({
                "Company": source["company"], "Fiscal Year": source["fiscal_year"],
                "Metric": label, "Value": record[key], "Currency": "USD", "Scale": "millions",
                "Period Type": "instant" if key in ["assets", "liabilities"] else "duration",
                "Period Start": "" if key in ["assets", "liabilities"] else source["period_start"],
                "Period End": source["period_end"], "Source ID": source["id"],
                "Filed": source["filing_date"], "Accession": source["accession"],
                "Statement": f"Part II, Item 8, {statement}", "Source Label": source_label,
                "Source URL": source["url"], "Reporting Basis": "Original fiscal-year 10-K",
            })
    pd.DataFrame(observations).to_csv(OUTPUT / "financial_observations.csv", index=False)
    results = add_trends(data)
    latest = results.loc[results["Fiscal Year"].eq(2025)].set_index("Company")
    total_change, cagr = endpoint_changes(data)
    apple = latest.loc["Apple"]
    microsoft = latest.loc["Microsoft"]
    tesla = latest.loc["Tesla"]
    source_rows = "\n".join(
        f"| {source['company']} | {source['fiscal_year']} | {source['period_end']} "
        f"| {source['filing_date']} | [{source['id']}]({source['url']}) |"
        for source in sorted(sources, key=lambda value: (value["company"], value["fiscal_year"]))
    )
    notes = "\n\n".join(
        f"- {note['note']} [{note['source_id']}, {note['location']}]({by_id[note['source_id']]['url']})"
        for note in extraction["context_notes"]
    )
    validation_date = validation.get("validated_on") or validation.get("retrieved_on")
    if not validation_date:
        raise ValueError("SEC validation results have no validation or retrieval date.")
    validation_mode = validation.get("validation_mode", "legacy-sec-api")
    summary = f"""
    # Financial Trends in Microsoft, Tesla and Apple
    Fiscal 2023-2025. SEC fact validation performed {validation_date} using {validation_mode}. All statement amounts are USD millions.

    ## tl;dr

    - **Microsoft:** FY2025 revenue grew {microsoft['Revenue Growth (%)']:.2f}% and operating cash flow grew
      {microsoft['Operating Cash Flow Growth (%)']:.2f}%. Revenue CAGR from FY2023 to FY2025 was
      {cagr.loc['Microsoft', 'Total Revenue']:.2f}%.
    - **Apple:** FY2025 revenue grew {apple['Revenue Growth (%)']:.2f}% and net income grew
      {apple['Net Income Growth (%)']:.2f}%, but operating cash flow fell
      {abs(apple['Operating Cash Flow Growth (%)']):.2f}%. Earnings growth and cash-flow growth diverged.
    - **Tesla:** FY2025 revenue fell {abs(tesla['Revenue Growth (%)']):.2f}% and consolidated net income fell
      {abs(tesla['Net Income Growth (%)']):.2f}%. Operating cash flow fell
      {abs(tesla['Operating Cash Flow Growth (%)']):.2f}%, a smaller decline.

    The related command-line prototype answers a fixed set of queries using these source-linked observations.
    The findings below describe reported history. They do not establish causes or forecast returns.
    """
    cells = [
        markdown(summary),
        markdown("""
        ## Context & Methods

        This analysis compares reported revenue, earnings, assets, liabilities and operating cash flow
        across three fiscal years. A separate rule-based command-line prototype answers a small set of
        questions from the same source-linked data.

        The dataset records manually transcribed totals from the consolidated statements in each
        company's original fiscal-year 10-K. The SEC CompanyFacts check compares all **45 figures**
        with XBRL facts for the same accession, unit and reporting period. The filing URLs below link
        to the statements used for the transcription.

        ### Key Assumptions

        - Years mean **fiscal years**, not filing years or calendar-aligned years. Microsoft ends June 30,
          Apple ends on the last Saturday of September, and Tesla ends December 31.
        - Amounts remain in **USD millions**. One billion dollars equals 1,000 in these tables.
        - Revenue, net income and cash flow are full-year flows. Assets and liabilities are year-end stocks.
          Do not sum assets or liabilities over time.
        - **Net Income means the consolidated "Net income" line before noncontrolling interests.**
          Tesla also reports net income attributable to common stockholders. Both are retained, but the
          primary analysis uses the consolidated line for all years.
        - The dataset preserves original 10-K observations. It is not a claim that no later amendment
          or revision exists. Comparisons to later as-filed versions require a separately identified,
          provenance-backed dataset and are not performed here.
        - YoY = (current / prior - 1) x 100, after sorting within each company. FY2023 has no prior-year
          baseline in this dataset. A missing, zero or negative prior denominator yields unavailable,
          not zero or infinity. All observed prior bases here are positive.
        - CAGR = ((FY2025 / FY2023) ** (1/2) - 1) x 100. There are **two annual intervals**.
          Ratio changes in percentage points differ from percentage growth.
        - There are only three annual observations per company. No causal test, model training,
          forecast or investment recommendation follows from this sample.
        """),
        markdown("### Imports and Reproducibility"),
        code("""
        import pandas as pd
        import numpy as np
        import matplotlib.pyplot as plt
        from IPython.display import display
        from pathlib import Path
        import hashlib
        import importlib.metadata
        import platform

        %matplotlib inline

        DATA_FILE = Path("financial_data_2023_2025.csv")
        pd.set_option("display.max_columns", 15)
        plt.rcParams.update({
            "font.family": "DejaVu Sans", "font.size": 10,
            "axes.spines.top": False, "axes.spines.right": False,
            "axes.titleweight": "bold", "figure.dpi": 120,
        })
        print("Python:", platform.python_version())
        print("pandas:", pd.__version__)
        print("Notebook:", importlib.metadata.version("notebook"))
        print("Data SHA256:", hashlib.sha256(DATA_FILE.read_bytes()).hexdigest())
        """),
        markdown("### Metric Definitions and Validation"),
        code(
            f"METRICS = {METRICS!r}\n"
            f"GROWTH_COLUMNS = {GROWTH_COLUMNS!r}\n"
            "EXPECTED_KEYS = {(c, y) for c in ['Apple', 'Microsoft', 'Tesla'] "
            "for y in [2023, 2024, 2025]}\n\n" + inspect.getsource(analysis.validate_inputs)
        ),
        markdown("""
        ## Data

        The Excel workbook's `Data` sheet holds the transcribed inputs. The build reads its nine rows,
        compares them with the manual source record, and exports the CSV below. This notebook loads
        that CSV without network access. `financial_observations.csv` provides one row per requested
        figure, including the original statement label and SEC source.

        ### Load the Excel-Derived CSV
        """),
        code("""
        df = pd.read_csv(
            DATA_FILE,
            parse_dates=["Fiscal Year Start", "Fiscal Year End", "Filing Date"],
        ).sort_values(["Company", "Fiscal Year"]).reset_index(drop=True)
        validate_inputs(df)
        assert df["Currency"].eq("USD").all()
        assert df["Scale"].eq("millions").all()
        assert not df["Source ID"].duplicated().any()
        display(df[["Company", "Fiscal Year", "Fiscal Year End", *METRICS]].style.format(
            {**{column: "{:,.0f}" for column in METRICS}, "Fiscal Year End": "{:%Y-%m-%d}"},
            na_rep="n.a.",
        ))
        """),
        markdown("""
        ### Reconcile the Statements

        Reported assets must equal liabilities plus parent equity, noncontrolling equity and any
        redeemable noncontrolling interest. The final component matters for Tesla. Consolidated net
        income must also reconcile to common-stockholder income plus noncontrolling income.
        These arithmetic checks complement the 45 independent SEC fact matches.
        """),
        code("""
        balance_difference = (
            df["Total Assets"] - df["Total Liabilities"] - df["Parent Equity"]
            - df["Noncontrolling Equity"] - df["Redeemable Noncontrolling Equity"]
        )
        income_difference = (
            df["Net Income"] - df["Net Income Attributable to Common"] - df["Noncontrolling Income"]
        )
        assert balance_difference.eq(0).all()
        assert income_difference.eq(0).all()
        assert (df["Filing Date"] > df["Fiscal Year End"]).all()
        df["Period Days"] = (df["Fiscal Year End"] - df["Fiscal Year Start"]).dt.days + 1
        print("9 company-years; 45 requested values; 18 balance/income reconciliations passed.")
        display(df[["Company", "Fiscal Year", "Fiscal Year Start", "Fiscal Year End", "Period Days"]]
                .style.format({"Fiscal Year Start": "{:%Y-%m-%d}", "Fiscal Year End": "{:%Y-%m-%d}"}))
        """),
        markdown(textwrap.dedent("""
        ### Filing Sources

        All five metrics come from **Part II, Item 8**, the consolidated income/operations statement,
        balance sheet and statement of cash flows. The dates below separate the financial period
        from public filing availability. In particular, Tesla's FY2025 10-K was filed in January 2026.

        | Company | Fiscal Year | Period End | Filed | SEC 10-K |
        | --- | --- | --- | --- | --- |
        """).strip() + "\n" + source_rows),
        markdown("### Comparison Notes\n\n" + notes),
        markdown("""
        ## Results

        ### Year-Over-Year Changes

        Calculate growth separately within each company for all five requested metrics.
        The table displays percentages; the source amounts remain unchanged.
        """),
        code(inspect.getsource(analysis.add_trends)),
        code("""
        trends = add_trends(df)
        assert trends.loc[trends["Fiscal Year"].eq(2023), GROWTH_COLUMNS].isna().all().all()
        assert trends[GROWTH_COLUMNS].notna().sum().sum() == 30
        display(trends.loc[trends["Fiscal Year"].gt(2023),
                          ["Company", "Fiscal Year", *GROWTH_COLUMNS]].style.format(
            {column: "{:+.2f}%" for column in GROWTH_COLUMNS}, na_rep="n.a."
        ))
        """),
        markdown("### Revenue, Net Income and Operating Cash Flow"),
        code("""
        COLORS = {"Apple": "#4B57A6", "Microsoft": "#087F65", "Tesla": "#B63F47"}
        flow_metrics = ["Total Revenue", "Net Income", "Cash Flow from Operating Activities"]
        short_titles = ["Revenue", "Consolidated net income", "Cash flow from operating activities"]
        fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), layout="constrained")
        for axis, metric, title in zip(axes, flow_metrics, short_titles):
            for company, group in trends.groupby("Company"):
                axis.plot(group["Fiscal Year"], group[metric] / 1000,
                          marker="o", color=COLORS[company], label=company, linewidth=2)
            axis.set(title=title, xlabel="Fiscal year", ylabel="USD billions")
            axis.set_xticks([2023, 2024, 2025])
            axis.set_ylim(bottom=0)
            axis.grid(axis="y", alpha=0.18)
        axes[0].legend(frameon=False)
        plt.show()
        """),
        markdown(f"""
        Microsoft increased revenue from USD 211.915 billion to USD 281.724 billion, a
        {total_change.loc['Microsoft', 'Total Revenue']:.2f}% increase over the two intervals.
        It had the highest revenue CAGR in this three-company sample.

        Apple had the largest FY2025 revenue, USD 416.161 billion. Its FY2025 earnings rose while cash
        from operations fell. The FY2024 tax charge and FY2025 tax-provision comparison qualify the
        earnings rebound. The five totals alone do not explain the cash-flow decline.

        Tesla's revenue was nearly flat in FY2024 and declined in FY2025. Its FY2023 one-time tax
        benefit inflates the starting earnings base, and the 2024 crypto accounting change affects
        comparability. The fall in reported net income is not, by itself, a measure of operating deterioration.
        """),
        markdown("### Assets and Liabilities at Fiscal Year End"),
        code("""
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.1), layout="constrained")
        for axis, metric in zip(axes, ["Total Assets", "Total Liabilities"]):
            for company, group in trends.groupby("Company"):
                axis.plot(group["Fiscal Year"], group[metric] / 1000,
                          marker="o", color=COLORS[company], label=company, linewidth=2)
            axis.set(title=metric, xlabel="Fiscal year", ylabel="USD billions")
            axis.set_xticks([2023, 2024, 2025])
            axis.set_ylim(bottom=0)
            axis.grid(axis="y", alpha=0.18)
        axes[0].legend(frameon=False)
        plt.show()
        """),
        markdown(f"""
        Microsoft expanded assets by {total_change.loc['Microsoft', 'Total Assets']:.2f}% from FY2023 to
        FY2025, faster than its {total_change.loc['Microsoft', 'Total Liabilities']:.2f}% liabilities increase.
        Tesla expanded assets despite declining FY2025 revenue. Apple ended FY2025 with lower assets
        and liabilities than FY2024. These are balance-sheet changes, not evidence of their causes.
        """),
        markdown("""
        ### Profitability, Cash Generation and Liability Structure

        Net margin = net income / revenue. Operating cash flow margin = operating cash flow / revenue.
        Liabilities / assets includes all reported liabilities, not only debt. Cash flow / net income
        compares two different accounting measures and is not a standalone earnings-quality score.
        """),
        code("""
        ratio_columns = ["Net Margin (%)", "Operating Cash Flow Margin (%)",
                         "Liabilities / Assets (%)", "Operating Cash Flow / Net Income"]
        display(trends[["Company", "Fiscal Year", *ratio_columns]].style.format(
            {**{column: "{:.2f}%" for column in ratio_columns[:3]},
             ratio_columns[3]: "{:.2f}x"}, na_rep="n.a."
        ))
        """),
        markdown(f"""
        Microsoft's net margin rose from
        {results.loc[(results['Company'].eq('Microsoft')) & (results['Fiscal Year'].eq(2023)), 'Net Margin (%)'].iloc[0]:.2f}%
        to {microsoft['Net Margin (%)']:.2f}%.
        Its FY2025 operating cash flow margin was {microsoft['Operating Cash Flow Margin (%)']:.2f}%.

        Apple's liabilities / assets ratio fell to {apple['Liabilities / Assets (%)']:.2f}% in FY2025,
        but remained above Microsoft's {microsoft['Liabilities / Assets (%)']:.2f}% and Tesla's
        {tesla['Liabilities / Assets (%)']:.2f}%. This ranking does not establish insolvency risk.

        Tesla's FY2025 operating cash flow / net income ratio was
        {tesla['Operating Cash Flow / Net Income']:.2f}x, versus
        {microsoft['Operating Cash Flow / Net Income']:.2f}x for Microsoft and
        {apple['Operating Cash Flow / Net Income']:.2f}x for Apple. A chatbot should investigate noncash
        adjustments and working capital before interpreting the difference.
        """),
        markdown("""
        ### Company Aggregations and Annualized Growth

        Sum only flow measures across a company's three fiscal years. Weighted net margin uses
        total net income / total revenue, not the simple mean of annual margins.
        The CAGR table reports annualized change between FY2023 and FY2025.
        """),
        code("""
        company_summary = df.groupby("Company").agg(
            Revenue_2023_2025=("Total Revenue", "sum"),
            Net_Income_2023_2025=("Net Income", "sum"),
            Operating_Cash_Flow_2023_2025=("Cash Flow from Operating Activities", "sum"),
        )
        company_summary["Revenue_Weighted_Net_Margin_Pct"] = (
            company_summary["Net_Income_2023_2025"] / company_summary["Revenue_2023_2025"] * 100
        )
        display(company_summary.style.format(
            {**{column: "{:,.0f}" for column in company_summary.columns[:3]},
             "Revenue_Weighted_Net_Margin_Pct": "{:.2f}%"}
        ))
        """),
        code(inspect.getsource(analysis.endpoint_changes)),
        code("""
        total_changes, cagr = endpoint_changes(df)
        display(cagr.rename(columns=lambda name: name + " CAGR (%)").style.format("{:+.2f}%", na_rep="n.a."))
        """),
        markdown("""
        ### Verify the Net-Income Definition

        Tesla's FY2024 common-stockholder net income is 7,091. The 7,130 amount used in EPS includes
        a buy-out adjustment. Neither is the 7,153 consolidated net-income line used here.
        Preserving the reported label prevents a chatbot from giving conflicting "profit" answers.
        """),
        code("""
        display(df.loc[df["Company"].eq("Tesla"),
                       ["Fiscal Year", "Net Income", "Net Income Attributable to Common", "Noncontrolling Income"]]
                .style.format({column: "{:,.0f}" for column in
                               ["Net Income", "Net Income Attributable to Common", "Noncontrolling Income"]}))
        """),
        markdown("""
        ## Takeaways

        ### Findings

        Microsoft combined the fastest revenue growth in this sample with higher reported margins and
        cash generation. Apple grew sales and earnings in FY2025 while operating cash flow declined.
        Tesla's FY2025 revenue and earnings fell, although operating cash flow changed much less.
        Fiscal calendars, unusual tax items and the crypto accounting change qualify those comparisons.

        ### Chatbot Scope and Data Requirements

        - The command-line prototype uses fixed query templates for revenue, consolidated net income
          and its year-over-year change, assets, liabilities and operating cash flow.
        - Answers retain fiscal year, period end, units and original filing source IDs. A net-income
          change cites both the current and prior filing when both periods are present.
        - It rejects unsupported comparisons, explanations, ratios, forecasts and live-data requests.
          Narrative retrieval from filing text is outside this prototype's scope.
        - Deterministic calculations and filing-period metadata remain the source of numeric answers.
          The standalone chatbot package uses only Python's standard library.

        ### Limits

        No calendar alignment, inflation/FX adjustment, tax normalization, weekly normalization,
        forecast or valuation is included. A high cash-flow ratio or a high liabilities-to-assets ratio
        does not, alone, establish business quality or solvency. Additional statements and operating
        disclosures are required to attribute causes or support an investment decision.
        """),
        markdown("### Execution Checks"),
        code("""
        assert len(df) == 9
        assert df[METRICS].notna().sum().sum() == 45
        assert trends[GROWTH_COLUMNS].notna().sum().sum() == 30
        assert not np.isinf(trends.select_dtypes("number").to_numpy()).any()
        latest = trends.loc[trends["Fiscal Year"].eq(2025)].set_index("Company")
        assert latest.loc["Apple", "Net Income Growth (%)"] > 0
        assert latest.loc["Apple", "Operating Cash Flow Growth (%)"] < 0
        assert latest.loc["Tesla", "Revenue Growth (%)"] < 0
        print("Notebook executed top-to-bottom. All completeness, period and arithmetic assertions passed.")
        """),
    ]
    notebook = nbformat.v4.new_notebook(cells=cells)
    notebook.metadata = {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": platform_version()},
        "sec_analysis": {
            "basis": extraction["basis"], "sec_validation_date": validation_date,
            "sec_validation_mode": validation_mode,
            "independent_sec_checks": 45, "data_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
        },
    }
    notebook_path = OUTPUT / "financial_analysis_2023_2025.ipynb"
    nbformat.validate(notebook)
    with tempfile.TemporaryDirectory(prefix="sec-financial-analysis-") as runtime:
        runtime_path = Path(runtime)
        kernel_directory = runtime_path / "kernels" / "python3"
        kernel_directory.mkdir(parents=True)
        (kernel_directory / "kernel.json").write_text(json.dumps({
            "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
            "display_name": "SEC Financial Analysis", "language": "python",
        }), encoding="utf-8")
        previous_env = {}
        manager = None
        try:
            for name, subdir in {
                "MPLCONFIGDIR": "matplotlib",
                "IPYTHONDIR": "ipython",
                "JUPYTER_CONFIG_DIR": "jupyter-config",
                "JUPYTER_DATA_DIR": "jupyter-data",
                "JUPYTER_RUNTIME_DIR": "jupyter-runtime",
            }.items():
                directory = runtime_path / subdir
                directory.mkdir()
                previous_env[name] = os.environ.get(name)
                os.environ[name] = str(directory)
            manager = KernelManager(
                kernel_name="python3",
                kernel_spec_manager=KernelSpecManager(
                    kernel_dirs=[str(kernel_directory.parent)], ensure_native_kernel=False,
                ),
            )
            client = NotebookClient(
                notebook, km=manager, timeout=180, resources={"metadata": {"path": str(OUTPUT)}},
                record_timing=True,
            )
            print("Executing the analysis notebook...", flush=True)
            client.execute()
        finally:
            if manager is not None:
                if manager.has_kernel:
                    manager.shutdown_kernel(now=True)
                manager.cleanup_resources()
            for name, value in previous_env.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
    nbformat.validate(notebook)
    nbformat.write(notebook, notebook_path)
    html, _ = HTMLExporter(template_name="lab", embed_images=True).from_notebook_node(notebook)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script"):
        tag.decompose()
    for link in soup.find_all("link", href=True):
        if link["href"].startswith(("http:", "https:", "//")):
            link.decompose()
    style = soup.new_tag("style")
    style.string = """
    body { background: #fff; color: #1c2c33; }
    .jp-Notebook { max-width: 1220px; margin: 0 auto; padding: 36px 28px 70px; }
    .jp-RenderedHTMLCommon h1 { font-size: 28px; line-height: 1.25; }
    .jp-RenderedHTMLCommon h2 { font-size: 22px; margin-top: 30px; }
    .jp-RenderedHTMLCommon h3 { font-size: 17px; }
    .jp-RenderedHTMLCommon p, .jp-RenderedHTMLCommon li { line-height: 1.65; }
    .jp-OutputArea-output { overflow-x: auto; }
    .jp-RenderedHTMLCommon table { font-size: 12px; }
    .jp-RenderedHTMLCommon th { white-space: normal; max-width: 165px; }
    .jp-RenderedHTMLCommon td { white-space: nowrap; }
    .jp-InputArea-editor { border-radius: 4px; }
    img { max-width: 100%; height: auto; }
    @media (max-width: 720px) {
      .jp-Notebook { padding: 18px 10px 40px; }
      .jp-RenderedHTMLCommon h1 { font-size: 24px; }
      .jp-Cell-inputWrapper { overflow-x: auto; }
      .jp-RenderedImage img { min-width: 900px; max-width: none; }
    }
    """
    soup.head.append(style)
    if soup.title:
        soup.title.string = "Financial Analysis 2023-2025"
    html_path = OUTPUT / "financial_analysis_2023_2025.html"
    html_path.write_text(str(soup), encoding="utf-8")
    results.to_csv(EVIDENCE / "calculated-trends.csv", index=False, date_format="%Y-%m-%d")
    code_cells = [cell for cell in notebook.cells if cell.cell_type == "code"]
    assert all(cell.execution_count is not None for cell in code_cells)
    errors = [
        item for cell in code_cells for item in cell.get("outputs", []) if item.output_type == "error"
    ]
    assert not errors
    figures = [
        item for cell in code_cells for item in cell.get("outputs", [])
        if "image/png" in item.get("data", {})
    ]
    assert len(figures) == 2
    verification = {
        "executed_code_cells": len(code_cells), "error_outputs": len(errors),
        "embedded_figures": len(figures), "company_years": 9,
        "requested_values": 45, "independent_sec_matches": 45,
        "sec_validation_date": validation_date, "sec_validation_mode": validation_mode,
        "excel_to_csv_values_matched": 45, "computed_yoy_rates": 30,
        "submission_files": [
            {"name": file.name, "bytes": file.stat().st_size,
             "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
            for file in sorted(OUTPUT.iterdir()) if file.is_file()
        ],
    }
    (EVIDENCE / "submission-verification.json").write_text(
        json.dumps(verification, indent=2), encoding="utf-8"
    )
    print(json.dumps({key: value for key, value in verification.items() if key != "submission_files"}, indent=2))
    print(latest[GROWTH_COLUMNS].round(4).to_string())


def platform_version():
    import platform
    return platform.python_version()


if __name__ == "__main__":
    main()
