import json
import tempfile
import unittest
from pathlib import Path

import openpyxl

from build_workbook import build_workbook
from project_paths import PROJECT_ROOT


class WorkbookBuildTests(unittest.TestCase):
    def test_formula_and_cached_results_match_manual_observations(self):
        with tempfile.TemporaryDirectory(prefix="sec-workbook-test-") as directory:
            output = Path(directory)
            result = build_workbook(output_dir=output, evidence_dir=None)
            path = Path(result["workbook"])
            formulas = openpyxl.load_workbook(path, data_only=False, read_only=True)
            values = openpyxl.load_workbook(path, data_only=True, read_only=True)

            self.assertEqual(result["input_observations"], 45)
            self.assertEqual(result["formula_cells_checked"], 96)
            self.assertTrue(result["cached_values_matched"])
            self.assertEqual(formulas.sheetnames, ["Data", "Analysis"])
            self.assertEqual(values["Data"]["A6"].value, "Apple")
            self.assertEqual(values["Data"]["F6"].value, 96995)
            self.assertEqual(formulas["Analysis"]["C6"].value, '="n.a."')
            self.assertEqual(values["Analysis"]["C6"].value, "n.a.")
            self.assertEqual(
                values["Analysis"]["C11"].value,
                281724 / 245122 - 1,
            )
            formula = formulas["Analysis"]["C11"].value
            self.assertIn('MATCH("MSFT-2025"', formula)
            self.assertIn('MATCH("MSFT-2024"', formula)
            self.assertIn(',"n.a.",', formula)
            self.assertTrue(path.is_file())
            formulas.close()
            values.close()

    def test_build_uses_only_project_source_records(self):
        sources = json.loads((PROJECT_ROOT / "sources.json").read_text(encoding="utf-8"))
        records = json.loads(
            (PROJECT_ROOT / "extracted_financials.json").read_text(encoding="utf-8")
        )["records"]
        self.assertEqual({item["id"] for item in sources}, {item["source_id"] for item in records})
        self.assertEqual(len(sources), 9)
        self.assertEqual(len(records), 9)


if __name__ == "__main__":
    unittest.main()
