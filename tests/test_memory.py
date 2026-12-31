import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from allanva import memory as memory_module

class MemoryNotesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patcher = patch.multiple(
            memory_module,
            APP_DIR=root,
            DB=root / "memory.sqlite3",
        )
        self.patcher.start()
        self.memory = memory_module.Memory()

    def tearDown(self):
        self.memory.close()
        self.patcher.stop()
        self.temp.cleanup()

    def test_notes_can_be_added_listed_and_deleted(self):
        note_id = self.memory.add_note("Use the Termux branch.")
        notes = self.memory.saved_notes()
        self.assertEqual(notes[0][0], note_id)
        self.assertEqual(notes[0][1], "Use the Termux branch.")
        self.assertTrue(self.memory.delete_note(note_id))
        self.assertEqual(self.memory.saved_notes(), [])

    def test_empty_and_oversized_notes_are_rejected(self):
        with self.assertRaises(ValueError):
            self.memory.add_note("  ")
        with self.assertRaises(ValueError):
            self.memory.add_note("x" * 2001)

    def test_search_history_retrieves_relevant_older_turns(self):
        self.memory.add("user", "We chose the AllanVA Termux branch for the assistant project.")
        self.memory.add("assistant", "The Termux-first plan keeps the Android APK deferred.")
        self.memory.add("user", "What is the weather today?")
        found = self.memory.search_history("AllanVA Termux assistant", limit=5)
        self.assertTrue(found)
        self.assertTrue(any("AllanVA" in item["content"] for item in found))
        self.assertNotIn("weather today", " ".join(item["content"] for item in found))

    def test_search_history_is_bounded_and_ignores_short_queries(self):
        self.assertEqual(self.memory.search_history("a to"), [])
        for i in range(20):
            self.memory.add("user", f"Project AllanVA milestone number {i}")
        found = self.memory.search_history("AllanVA milestone", limit=100)
        self.assertLessEqual(len(found), 12)

    def test_notes_reject_secrets(self):
        with self.assertRaisesRegex(ValueError, "cannot contain"):
            self.memory.add_note("api_key=gsk_" + "A" * 28)

    def test_chat_history_redacts_secret_tokens(self):
        secret = "gsk_" + "B" * 28
        self.memory.add("user", "please remember " + secret)
        stored = self.memory.recent(1)[0]["content"]
        self.assertNotIn(secret, stored)
        self.assertIn("[REDACTED]", stored)

if __name__ == "__main__":
    unittest.main()
