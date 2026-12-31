import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from nexus import downloads


class FakeResponse:
    def __init__(self, status, headers, chunks):
        self.status_code = status
        self.headers = headers
        self._chunks = chunks
        self.closed = False

    def iter_content(self, size):
        yield from self._chunks

    def close(self):
        self.closed = True


class ResumableDocumentDownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.shared = root / "phone"
        self.nexus = root / "nexus-downloads"
        self.shared.mkdir()
        self.nexus.mkdir()
        self.p1 = patch.object(downloads.phone, "SHARED", str(self.shared))
        self.p2 = patch.object(downloads.crawler, "BASE", str(self.nexus))
        self.p1.start()
        self.p2.start()

    def tearDown(self):
        self.p2.stop()
        self.p1.stop()
        self.temp.cleanup()

    def test_download_writes_only_supported_documents_and_hashes_result(self):
        response = FakeResponse(200, {
            "content-type": "application/pdf",
            "content-length": "10",
            "content-disposition": 'attachment; filename="paper.pdf"',
            "etag": '"v1"',
        }, [b"01234", b"56789"])
        with patch.object(downloads.webfiles, "_public", return_value=None), \
             patch.object(downloads.requests, "get", return_value=response):
            result = downloads.download_file({"url": "https://example.com/paper.pdf"})
        self.assertTrue(result["ok"])
        saved = Path(result["saved_to"])
        self.assertEqual(saved.read_bytes(), b"0123456789")
        self.assertEqual(result["sha256"], hashlib.sha256(b"0123456789").hexdigest())
        self.assertTrue(response.closed)

    def test_partial_download_resumes_with_range_and_if_range(self):
        first = FakeResponse(200, {
            "content-type": "application/pdf",
            "content-length": "10",
            "content-disposition": 'attachment; filename="paper.pdf"',
            "etag": '"v1"',
        }, [b"hello"])
        second = FakeResponse(206, {
            "content-type": "application/pdf",
            "content-length": "5",
            "content-disposition": 'attachment; filename="paper.pdf"',
            "content-range": "bytes 5-9/10",
            "etag": '"v1"',
        }, [b"world"])
        with patch.object(downloads.webfiles, "_public", return_value=None), \
             patch.object(downloads.requests, "get", side_effect=[first, second]) as get:
            partial = downloads.download_file({"url": "https://example.com/paper.pdf"})
            self.assertTrue(partial["resumable"])
            complete = downloads.download_file({"url": "https://example.com/paper.pdf"})
        self.assertTrue(complete["ok"])
        self.assertTrue(complete["resumed"])
        self.assertEqual(Path(complete["saved_to"]).read_bytes(), b"helloworld")
        self.assertEqual(get.call_args_list[1].kwargs["headers"]["Range"], "bytes=5-")
        self.assertEqual(get.call_args_list[1].kwargs["headers"]["If-Range"], '"v1"')

    def test_resume_rejects_changed_remote_validator(self):
        first = FakeResponse(200, {
            "content-type": "application/pdf", "content-length": "10",
            "content-disposition": 'attachment; filename="paper.pdf"', "etag": '"v1"',
        }, [b"hello"])
        second = FakeResponse(206, {
            "content-type": "application/pdf", "content-length": "5",
            "content-disposition": 'attachment; filename="paper.pdf"',
            "content-range": "bytes 5-9/10", "etag": '"v2"',
        }, [b"world"])
        with patch.object(downloads.webfiles, "_public", return_value=None), \\
             patch.object(downloads.requests, "get", side_effect=[first, second]):
            partial = downloads.download_file({"url": "https://example.com/paper.pdf"})
            self.assertTrue(partial["resumable"])
            result = downloads.download_file({"url": "https://example.com/paper.pdf"})
        self.assertFalse(result["ok"])
        self.assertIn("changed", result["error"])

    def test_executable_archive_and_non_https_urls_are_rejected(self):
        result = downloads.download_file({"url": "http://example.com/payload.exe"})
        self.assertFalse(result["ok"])
        self.assertIn("HTTPS", result["error"])
        response = FakeResponse(200, {
            "content-type": "application/octet-stream",
            "content-length": "4",
            "content-disposition": 'attachment; filename="payload.exe"',
        }, [b"evil"])
        with patch.object(downloads.webfiles, "_public", return_value=None), \
             patch.object(downloads.requests, "get", return_value=response):
            result = downloads.download_file({"url": "https://example.com/payload.exe"})
        self.assertFalse(result["ok"])
        self.assertIn("Only PDF", result["error"])

    def test_redirect_to_private_or_http_destination_is_blocked(self):
        redirect = FakeResponse(302, {"Location": "http://127.0.0.1/internal"}, [])
        with patch.object(downloads.webfiles, "_public", return_value=None), \
             patch.object(downloads.requests, "get", return_value=redirect):
            result = downloads.download_file({"url": "https://example.com/file.pdf"})
        self.assertFalse(result["ok"])
        self.assertIn("HTTPS", result["error"])


if __name__ == "__main__":
    unittest.main()
