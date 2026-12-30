import unittest
from allanva.cli import valid_base_url

class URLValidationTests(unittest.TestCase):
    def test_accepts_https_endpoint(self):
        self.assertTrue(valid_base_url("https://api.example.com/v1"))

    def test_rejects_http(self):
        self.assertFalse(valid_base_url("http://api.example.com/v1"))

    def test_rejects_embedded_credentials(self):
        self.assertFalse(valid_base_url("https://user:pass@example.com/v1"))

    def test_rejects_missing_host(self):
        self.assertFalse(valid_base_url("https:///v1"))

if __name__ == "__main__":
    unittest.main()
