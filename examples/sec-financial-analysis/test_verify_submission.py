import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_submission
from project_paths import OUTPUT_DIR

SUBMISSION_FILES = (
    "financial_data_2023_2025.csv",
    "financial_data_2023_2025.xlsx",
    "financial_observations.csv",
    "financial_analysis_2023_2025.ipynb",
    "financial_analysis_2023_2025.html",
)


class SubmissionDirectoryTests(unittest.TestCase):
    def test_custom_output_directory_supplies_its_own_notebook(self):
        with tempfile.TemporaryDirectory(prefix="submission-output-") as directory:
            root = Path(directory)
            output_dir = root / "submission"
            output_dir.mkdir()
            for name in SUBMISSION_FILES:
                shutil.copyfile(OUTPUT_DIR / name, output_dir / name)
            evidence_dir = root / "evidence"
            incorrect_default = root / "default-must-not-be-read"

            with patch.object(verify_submission, "OUTPUT", incorrect_default):
                verify_submission.main([
                    "--output-dir", str(output_dir),
                    "--evidence-dir", str(evidence_dir),
                ])

            self.assertTrue((evidence_dir / "saved-file-verification.json").is_file())


if __name__ == "__main__":
    unittest.main()
