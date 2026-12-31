import unittest
from unittest.mock import patch

from nexus import crawler


class CrawlerNetworkSafetyTests(unittest.TestCase):
    def setUp(self):
        crawler._robots.clear()
        crawler._dom.clear()

    def test_fetch_uses_validated_public_redirect_handler(self):
        response = object()
        with patch("nexus.webfiles._get", return_value=(response, "https://example.com/final.pdf")) as get, \
             patch("nexus.crawler.time.sleep"):
            result = crawler._fetch("https://example.com/start.pdf")
        self.assertIs(result, response)
        get.assert_called_once()
        self.assertEqual(get.call_args.args[0], "https://example.com/start.pdf")

    def test_fetch_propagates_public_url_validation_failure(self):
        with patch("nexus.webfiles._get", side_effect=RuntimeError("private target blocked")), \
             patch("nexus.crawler.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "private target blocked"):
                crawler._fetch("https://example.com/start.pdf")

    def test_robots_failure_fails_closed(self):
        with patch("nexus.webfiles._get", side_effect=RuntimeError("network unavailable")):
            self.assertFalse(crawler._allowed("https://example.com/private/page"))

    def test_robots_policy_is_respected(self):
        class Response:
            status_code = 200
            text = "User-agent: *" + chr(10) + "Disallow: /private"
            def close(self):
                pass

        with patch("nexus.webfiles._get", return_value=(Response(), "https://example.com/robots.txt")):
            self.assertTrue(crawler._allowed("https://example.com/public/page"))
            self.assertFalse(crawler._allowed("https://example.com/private/page"))


if __name__ == "__main__":
    unittest.main()
