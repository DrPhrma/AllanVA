import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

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

    def test_download_writes_supported_pdf_and_hashes_result(self):
        content = b"%PDF-1.7\nabc"
        response = FakeResponse(200, {
            "content-type": "application/pdf",
            "content-length": str(len(content)),
            "content-disposition": 'attachment; filename="paper.pdf"',
            "etag": '"v1"',
        }, [content[:8], content[8:]])
        with patch.object(downloads.webfiles, "_public", return_value=None), patch.object(downloads.requests, "get", return_value=response):
            result = downloads.download_file({"url": "https://example.com/paper.pdf"})
        self.assertTrue(result["ok"])
        saved = Path(result["saved_to"])
        self.assertEqual(saved.read_bytes(), content)
        self.assertEqual(result["sha256"], hashlib.sha256(content).hexdigest())
        self.assertTrue(response.closed)

    def test_partial_download_resumes_with_range_and_if_range(self):
        content = b"%PDF-1.7\nworld"
        first = FakeResponse(200, {
            "content-type": "application/pdf",
            "content-length": str(len(content)),
            "content-disposition": 'attachment; filename="paper.pdf"',
            "etag": '"v1"',
        }, [content[:9]])
        second = FakeResponse(206, {
            "content-type": "application/pdf",
            "content-length": "5",
            "content-disposition": 'attachment; filename="paper.pdf"',
            "content-range": "bytes 9-13/14",
            "etag": '"v1"',
        }, [b"world"])
        with patch.object(downloads.webfiles, "_public", return_value=None), patch.object(downloads.requests, "get", side_effect=[first, second]) as get:
            partial = downloads.download_file({"url": "https://example.com/paper.pdf"})
            self.assertTrue(partial["resumable"])
            complete = downloads.download_file({"url": "https://example.com/paper.pdf"})
        self.assertTrue(complete["ok"])
        self.assertTrue(complete["resumed"])
        self.assertEqual(Path(complete["saved_to"]).read_bytes(), content)
        self.assertEqual(get.call_args_list[1].kwargs["headers"]["Range"], "bytes=9-")
        self.assertEqual(get.call_args_list[1].kwargs["headers"]["If-Range"], '"v1"')

    def test_resume_rejects_changed_remote_validator(self):
        first = FakeResponse(200, {
            "content-type": "application/pdf", "content-length": "14",
            "content-disposition": 'attachment; filename="paper.pdf"', "etag": '"v1"',
        }, [b"%PDF-1.7\n"])
        second = FakeResponse(206, {
            "content-type": "application/pdf", "content-length": "5",
            "content-disposition": 'attachment; filename="paper.pdf"',
            "content-range": "bytes 9-13/14", "etag": '"v2"',
        }, [b"world"])
        with patch.object(downloads.webfiles, "_public", return_value=None), patch.object(downloads.requests, "get", side_effect=[first, second]):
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
        with patch.object(downloads.webfiles, "_public", return_value=None), patch.object(downloads.requests, "get", return_value=response):
            result = downloads.download_file({"url": "https://example.com/payload.exe"})
        self.assertFalse(result["ok"])
        self.assertIn("Only PDF", result["error"])

    def test_redirect_to_private_or_http_destination_is_blocked(self):
        redirect = FakeResponse(302, {"Location": "http://127.0.0.1/internal"}, [])
        with patch.object(downloads.webfiles, "_public", return_value=None), patch.object(downloads.requests, "get", return_value=redirect):
            result = downloads.download_file({"url": "https://example.com/file.pdf"})
        self.assertFalse(result["ok"])
        self.assertIn("HTTPS", result["error"])

    def test_pdf_signature_is_validated_before_publishing(self):
        response = FakeResponse(200, {
            "content-type": "application/pdf", "content-length": "5",
            "content-disposition": 'attachment; filename="fake.pdf"',
        }, [b"hello"])
        with patch.object(downloads.webfiles, "_public", return_value=None), patch.object(downloads.requests, "get", return_value=response):
            result = downloads.download_file({"url": "https://example.com/fake.pdf"})
        self.assertFalse(result["ok"])
        self.assertIn("PDF signature", result["error"])
        self.assertFalse((self.shared / "Download" / "AllanVA" / "fake.pdf").exists())

    def test_docx_container_and_text_encoding_are_validated(self):
        good = self.shared / "good.docx"
        with zipfile.ZipFile(good, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
        downloads._validate_document(good, ".docx")
        bad = self.shared / "bad.txt"
        bad.write_bytes(b"not utf8: \xff")
        with self.assertRaisesRegex(downloads.DownloadError, "UTF-8/UTF-16"):
            downloads._validate_document(bad, ".txt")

    def test_no_overwrite_commit_preserves_existing_destination(self):
        part = self.shared / ".partial"
        target = self.shared / "paper.pdf"
        part.write_bytes(b"%PDF-1.7")
        target.write_bytes(b"existing")
        with self.assertRaisesRegex(downloads.DownloadError, "already exists"):
            downloads._commit_part(part, target, False)
        self.assertEqual(target.read_bytes(), b"existing")
        self.assertTrue(part.exists())


if __name__ == "__main__":
    unittest.main()
