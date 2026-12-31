import json
import os
import tempfile
import unittest

from nexus import chat_exports


class ChatExportSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_shared = chat_exports.phone.SHARED
        chat_exports.phone.SHARED = self.temp.name

    def tearDown(self):
        chat_exports.phone.SHARED = self.old_shared
        self.temp.cleanup()

    def test_search_plain_text_export(self):
        path = os.path.join(self.temp.name, "chat.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("12/01/2026, 10:00 - Alex: meet at station\n")
            handle.write("12/01/2026, 10:02 - Sam: see you there\n")
        result = chat_exports.search_chat_export({"path": path, "query": "station"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["match_count_returned"], 1)
        self.assertIn("Alex", result["matches"][0]["text"])

    def test_search_json_export(self):
        path = os.path.join(self.temp.name, "result.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"messages": [{"from": "Alex", "text": "project meeting"}]}, handle)
        result = chat_exports.search_chat_export({"path": path, "query": "meeting"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["match_count_returned"], 1)

    def test_path_outside_shared_storage_is_rejected(self):
        result = chat_exports.search_chat_export({"path": "/etc/passwd", "query": "root"})
        self.assertFalse(result["ok"])
        self.assertIn("shared phone storage", result["error"])

    def test_unsupported_extension_is_rejected(self):
        path = os.path.join(self.temp.name, "chat.db")
        with open(path, "w") as handle:
            handle.write("message")
        result = chat_exports.search_chat_export({"path": path, "query": "message"})
        self.assertFalse(result["ok"])

    def test_oversized_export_is_rejected(self):
        path = os.path.join(self.temp.name, "big.txt")
        with open(path, "wb") as handle:
            handle.truncate(chat_exports.MAX_BYTES + 1)
        result = chat_exports.search_chat_export({"path": path, "query": "x"})
        self.assertFalse(result["ok"])
        self.assertIn("10 MiB", result["error"])


if __name__ == "__main__":
    unittest.main()
