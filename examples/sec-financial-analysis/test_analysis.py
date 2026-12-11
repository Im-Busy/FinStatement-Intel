import json
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from analysis import GROWTH_COLUMNS, METRICS, add_trends, endpoint_changes, validate_inputs

ROOT = Path(__file__).resolve().parent


def input_frame():
    sources = {row["id"]: row for row in json.loads((ROOT / "sources.json").read_text())}
    records = json.loads((ROOT / "extracted_financials.json").read_text())["records"]
    rows = []
    for record in records:
        source = sources[record["source_id"]]
        rows.append(dict(zip(
            ["Company", "Fiscal Year", *METRICS],
            [source["company"], source["fiscal_year"], *[
                record[key] for key in ["revenue", "net_income", "assets", "liabilities", "operating_cash_flow"]
            ]],
        )))
    return pd.DataFrame(rows)


class FinancialAnalysisTests(unittest.TestCase):
    def test_complete_dataset_and_order_independence(self):
        data = input_frame()
        pd.testing.assert_frame_equal(add_trends(data), add_trends(data.sample(frac=1, random_state=10)))

    def test_first_year_has_no_growth(self):
        result = add_trends(input_frame())
        self.assertTrue(result.loc[result["Fiscal Year"].eq(2023), GROWTH_COLUMNS].isna().all().all())
        self.assertEqual(result[GROWTH_COLUMNS].notna().sum().sum(), 30)

    def test_known_growth(self):
        result = add_trends(input_frame()).set_index(["Company", "Fiscal Year"])
        self.assertAlmostEqual(result.loc[("Microsoft", 2025), GROWTH_COLUMNS[0]], (281724 / 245122 - 1) * 100)
        self.assertAlmostEqual(result.loc[("Tesla", 2025), GROWTH_COLUMNS[1]], (3855 / 7153 - 1) * 100)
        self.assertAlmostEqual(result.loc[("Apple", 2025), GROWTH_COLUMNS[4]], (111482 / 118254 - 1) * 100)

    def test_zero_and_negative_base_are_unavailable(self):
        data = input_frame()
        data.loc[(data["Company"] == "Tesla") & (data["Fiscal Year"] == 2024), "Net Income"] = 0
        result = add_trends(data).set_index(["Company", "Fiscal Year"])
        self.assertTrue(pd.isna(result.loc[("Tesla", 2025), GROWTH_COLUMNS[1]]))
        self.assertTrue(pd.isna(result.loc[("Tesla", 2024), "Operating Cash Flow / Net Income"]))
        data.loc[(data["Company"] == "Tesla") & (data["Fiscal Year"] == 2024), "Net Income"] = -100
        self.assertFalse(np.isinf(add_trends(data).select_dtypes("number").to_numpy()).any())
        self.assertTrue(pd.isna(add_trends(data).iloc[-1][GROWTH_COLUMNS[1]]))

    def test_missing_and_duplicate_records_rejected(self):
        data = input_frame()
        with self.assertRaises(ValueError):
            validate_inputs(data.iloc[:-1])
        with self.assertRaises(ValueError):
            validate_inputs(pd.concat([data, data.iloc[:1]]))
        data.loc[0, "Total Revenue"] = np.nan
        with self.assertRaises(ValueError):
            validate_inputs(data)

    def test_two_interval_cagr(self):
        data = input_frame()
        _, cagr = endpoint_changes(data)
        self.assertAlmostEqual(cagr.loc["Apple", "Total Revenue"], ((416161 / 383285) ** 0.5 - 1) * 100)

    def test_balance_and_income_reconciliations(self):
        records = json.loads((ROOT / "extracted_financials.json").read_text())["records"]
        for record in records:
            with self.subTest(source=record["source_id"]):
                self.assertEqual(
                    record["assets"],
                    record["liabilities"] + record["parent_equity"]
                    + record["noncontrolling_equity"] + record["redeemable_noncontrolling_equity"],
                )
                self.assertEqual(record["net_income"], record["net_income_common"] + record["noncontrolling_income"])


if __name__ == "__main__":
    unittest.main()
