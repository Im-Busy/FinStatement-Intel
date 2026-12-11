"""Deterministic financial calculations shared by the notebook and tests."""

import numpy as np
import pandas as pd

METRICS = [
    "Total Revenue",
    "Net Income",
    "Total Assets",
    "Total Liabilities",
    "Cash Flow from Operating Activities",
]
GROWTH_COLUMNS = [
    "Revenue Growth (%)",
    "Net Income Growth (%)",
    "Assets Growth (%)",
    "Liabilities Growth (%)",
    "Operating Cash Flow Growth (%)",
]
EXPECTED_KEYS = {
    (company, year)
    for company in ["Apple", "Microsoft", "Tesla"]
    for year in [2023, 2024, 2025]
}


def validate_inputs(frame):
    required = ["Company", "Fiscal Year", *METRICS]
    missing = set(required) - set(frame.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    if frame[required].isna().any().any():
        raise ValueError("Missing company, year or financial amount")
    if frame.duplicated(["Company", "Fiscal Year"]).any():
        raise ValueError("Duplicate company-year")
    keys = set(frame[["Company", "Fiscal Year"]].itertuples(index=False, name=None))
    if keys != EXPECTED_KEYS:
        raise ValueError("Expected exactly the nine company-years for fiscal 2023-2025")
    if not all(pd.api.types.is_numeric_dtype(frame[column]) for column in METRICS):
        raise ValueError("Financial amounts must be numeric")
    if not np.isfinite(frame[METRICS].to_numpy()).all():
        raise ValueError("Financial amounts must be finite")
    if (frame[["Total Revenue", "Total Assets", "Total Liabilities"]] < 0).any().any():
        raise ValueError("Revenue, assets and liabilities must be nonnegative")


def add_trends(frame):
    validate_inputs(frame)
    result = frame.sort_values(["Company", "Fiscal Year"]).reset_index(drop=True).copy()
    grouped = result.groupby("Company", sort=False)
    previous = grouped[METRICS].shift()
    consecutive = grouped["Fiscal Year"].diff().eq(1)
    growth = grouped[METRICS].pct_change(fill_method=None) * 100
    growth = growth.where(previous.gt(0)).where(consecutive, axis=0)
    result[GROWTH_COLUMNS] = growth.to_numpy()
    positive_revenue = result["Total Revenue"].where(result["Total Revenue"].gt(0))
    result["Net Margin (%)"] = result["Net Income"] / positive_revenue * 100
    result["Operating Cash Flow Margin (%)"] = (
        result["Cash Flow from Operating Activities"] / positive_revenue * 100
    )
    result["Liabilities / Assets (%)"] = (
        result["Total Liabilities"]
        / result["Total Assets"].where(result["Total Assets"].gt(0))
        * 100
    )
    result["Operating Cash Flow / Net Income"] = (
        result["Cash Flow from Operating Activities"]
        / result["Net Income"].where(result["Net Income"].gt(0))
    )
    return result


def endpoint_changes(frame):
    """Two fiscal-year intervals, not three, separate 2023 from 2025."""
    ordered = frame.sort_values(["Company", "Fiscal Year"])
    first = ordered.groupby("Company")[METRICS].first()
    last = ordered.groupby("Company")[METRICS].last()
    valid = first.gt(0) & last.gt(0)
    total = (last / first - 1).where(first.gt(0)) * 100
    cagr = ((last / first).where(valid).pow(1 / 2) - 1) * 100
    return total, cagr
