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

    def test_rolling_summary_only_covers_messages_outside_recent_context(self):
        for i in range(30):
            self.memory.add("user", f"Conversation detail {i}")
        pending = self.memory.messages_for_summary(keep_recent=24, limit=60)
        self.assertEqual(len(pending), 6)
        self.assertEqual(pending[0]["content"], "Conversation detail 0")
        self.assertEqual(pending[-1]["content"], "Conversation detail 5")
        self.memory.save_summary("Project uses a local-first Termux assistant.", pending[-1]["id"])
        self.assertIn("local-first", self.memory.conversation_summary())
        self.assertEqual(self.memory.messages_for_summary(keep_recent=24), [])

    def test_rolling_summary_advances_incrementally_and_redacts_secrets(self):
        for i in range(30):
            self.memory.add("user", f"Old item {i}")
        first = self.memory.messages_for_summary()
        self.memory.save_summary("Summary with api_key=secret-value", first[-1]["id"])
        self.assertNotIn("secret-value", self.memory.conversation_summary())
        for i in range(12):
            self.memory.add("assistant", f"New item {i}")
        next_batch = self.memory.messages_for_summary()
        self.assertEqual(len(next_batch), 12)
        self.assertEqual(next_batch[0]["content"], "Old item 6")
        self.assertEqual(next_batch[-1]["content"], "Old item 17")

    def test_summary_size_and_cursor_are_validated(self):
        with self.assertRaisesRegex(ValueError, "1 to 8000"):
            self.memory.save_summary(" ", 1)
        with self.assertRaisesRegex(ValueError, "8000"):
            self.memory.save_summary("x" * 8001, 1)
        with self.assertRaisesRegex(ValueError, "cursor"):
            self.memory.save_summary("valid summary", -1)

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

    def test_full_text_search_ranks_multi_term_matches_first(self):
        self.memory.add("user", "PageForge OCR batch processing needs reliable cancellation.")
        self.memory.add("assistant", "PageForge user interface uses an orange tablet layout.")
        self.memory.add("user", "Unrelated notes about football training and school.")
        self.memory.add("user", "This is the newest message and must not be retrieved.")
        found = self.memory.search_history("PageForge OCR batch", limit=5)
        self.assertGreaterEqual(len(found), 2)
        self.assertIn("OCR batch processing", found[0]["content"])
        self.assertNotIn("newest message", " ".join(item["content"] for item in found))

    def test_full_text_index_tracks_new_messages_and_clear(self):
        self.memory.add("user", "Remember the special AllanVA workspace milestone.")
        self.memory.add("user", "A newer unrelated message.")
        self.assertTrue(self.memory.search_history("AllanVA workspace"))
        self.memory.save_summary("Old conversation summary.", 1)
        self.memory.clear()
        self.assertEqual(self.memory.conversation_summary(), "")
        self.memory.add("user", "A new conversation after clearing.")
        self.memory.add("user", "Current turn.")
        self.assertEqual(self.memory.search_history("AllanVA workspace"), [])

    def test_search_query_syntax_is_treated_as_literal_text(self):
        self.memory.add("user", "The project uses a safe local memory index.")
        self.memory.add("user", "Current question.")
        found = self.memory.search_history('memory " OR * :', limit=5)
        self.assertTrue(found)
        self.assertIn("safe local memory index", found[0]["content"])

    def test_like_fallback_remains_available(self):
        self.memory.add("user", "The fallback search finds this AllanVA record.")
        self.memory.add("user", "Current turn.")
        self.memory._fts_available = False
        found = self.memory.search_history("AllanVA fallback")
        self.assertTrue(found)
        self.assertIn("fallback search", found[0]["content"])

    def test_notes_reject_secrets(self):
        with self.assertRaisesRegex(ValueError, "cannot contain"):
            self.memory.add_note("api_key=gsk_" + "A" * 28)

    def test_chat_history_redacts_secret_tokens(self):
        secret = "gsk_" + "B" * 28
        self.memory.add("user", "please remember " + secret)
        stored = self.memory.recent(1)[0]["content"]
        self.assertNotIn(secret, stored)
        self.assertIn("[REDACTED]", stored)

    def test_tool_audit_redacts_secrets(self):
        secret = "gsk_" + "C" * 28
        self.memory.record_tool_event("example", "error", {"message": secret})
        stored = self.memory.db.execute(
            "SELECT details FROM tool_audit ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        self.assertNotIn(secret, stored)
        self.assertIn("[REDACTED]", stored)


    def test_saved_notes_reject_unicode_and_whitespace_normalized_duplicates(self):
        note_id = self.memory.add_note("  Project   architecture uses SQLite  ")
        with self.assertRaisesRegex(ValueError, "already exists as #" + str(note_id)):
            self.memory.add_note("project architecture uses sqlite")
        self.assertEqual(len(self.memory.saved_notes()), 1)

    def test_history_search_collapses_exact_duplicate_excerpts(self):
        repeated = "The assistant should preserve local project settings across sessions."
        self.memory.add("user", repeated)
        self.memory.add("assistant", repeated)
        self.memory.add("user", "Current question about unrelated school subjects.")
        found = self.memory.search_history("assistant preserve local project settings", limit=8)
        matches = [row for row in found if row["content"] == repeated]
        self.assertEqual(len(matches), 1)
        self.assertIn("id", matches[0])

    def test_history_search_collapses_near_duplicates_but_keeps_distinct_results(self):
        self.memory.add(
            "user",
            "The assistant should preserve local project settings across separate sessions reliably."
        )
        self.memory.add(
            "assistant",
            "The assistant should preserve local project settings across separate sessions reliably!"
        )
        self.memory.add(
            "user",
            "The assistant should preserve local project settings and verify encrypted backups independently."
        )
        self.memory.add("user", "Current unrelated question.")
        found = self.memory.search_history("assistant preserve local project settings", limit=8)
        self.assertLessEqual(len(found), 2)
        self.assertTrue(any("encrypted backups" in row["content"] for row in found))


if __name__ == "__main__":
    unittest.main()
