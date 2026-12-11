import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import review_sources
from sec_access import SEC_USER_AGENT_ENV


class FilingReviewTests(unittest.TestCase):
    def setUp(self):
        self.source = {
            "id": "AAPL-2025",
            "url": "https://www.sec.gov/Archives/edgar/data/320193/example.htm",
            "period_end": "2025-09-27",
        }

    def test_fetch_uses_user_agent_and_does_not_cache_full_html(self):
        payload = b"10-K 20250927"
        with tempfile.TemporaryDirectory(prefix="sec-review-fetch-") as directory:
            root = Path(directory)
            with (
                patch.object(review_sources, "ROOT", root),
                patch.dict(
                    os.environ,
                    {SEC_USER_AGENT_ENV: "Financial Analysis Test/1.0 test-contact@example.org"},
                    clear=False,
                ),
                patch("urllib.request.urlopen", return_value=io.BytesIO(payload)) as urlopen,
            ):
                actual = review_sources.fetch(self.source)
            request = urlopen.call_args.args[0]
            self.assertEqual(actual, payload)
            self.assertEqual(
                request.get_header("User-agent"),
                "Financial Analysis Test/1.0 test-contact@example.org",
            )
            self.assertFalse((root / "filings").exists())

    def test_fetch_rejects_missing_user_agent_before_network(self):
        with (
            patch.dict(os.environ, {SEC_USER_AGENT_ENV: ""}, clear=False),
            patch("urllib.request.urlopen") as urlopen,
        ):
            with self.assertRaisesRegex(ValueError, SEC_USER_AGENT_ENV):
                review_sources.fetch(self.source)
        urlopen.assert_not_called()

    def test_unmatched_company_year_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory(prefix="sec-review-empty-") as directory:
            with self.assertRaises(SystemExit) as error:
                review_sources.main([
                    "--company", "Apple", "--year", "2022", "--evidence-dir", directory,
                ])
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
