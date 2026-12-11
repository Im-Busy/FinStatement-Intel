import os
import unittest
from unittest.mock import patch

from sec_access import SEC_USER_AGENT_ENV, build_sec_request, get_sec_user_agent


class SECRequestTests(unittest.TestCase):
    def test_missing_user_agent_fails_before_request(self):
        with patch.dict(os.environ, {SEC_USER_AGENT_ENV: ""}, clear=False):
            with self.assertRaisesRegex(ValueError, SEC_USER_AGENT_ENV):
                build_sec_request(
                    "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
                )

    def test_request_uses_trimmed_configured_user_agent(self):
        expected = "Financial Analysis Test/1.0 test-contact@example.org"
        with patch.dict(os.environ, {SEC_USER_AGENT_ENV: f" {expected} "}, clear=False):
            request = build_sec_request(
                "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
            )
            self.assertEqual(get_sec_user_agent(), expected)
        self.assertEqual(request.get_header("User-agent"), expected)
        self.assertEqual(request.get_header("Accept-encoding"), "gzip, deflate")


if __name__ == "__main__":
    unittest.main()
