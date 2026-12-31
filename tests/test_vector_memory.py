import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from allanva import memory as memory_module


class PersistentVectorMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.base = root
        self.patcher = patch.multiple(memory_module, APP_DIR=root, DB=root / "memory.sqlite3")
        self.patcher.start()
        self.memory = memory_module.Memory()

    def tearDown(self):
        self.memory.close()
        self.patcher.stop()
        self.temp.cleanup()

    def test_embeddings_are_disabled_by_default(self):
        self.assertFalse(self.memory.embedding_settings()["enabled"])

    def test_opt_in_and_off_clear_vector_data(self):
        message_id = self.memory.add("user", "Historical project detail.")
        self.memory.set_embeddings(True, "text-embedding-test", "provider-a")
        self.memory.save_embedding(message_id, "provider-a", "text-embedding-test", [1.0] * 8)
        self.assertEqual(self.memory.embedding_settings()["indexed_messages"], 1)
        state = self.memory.set_embeddings(False)
        self.assertFalse(state["enabled"])
        self.assertEqual(state["indexed_messages"], 0)

    def test_vector_search_ranks_cosine_and_excludes_recent_turns(self):
        first = self.memory.add("user", "Old relevant context.")
        second = self.memory.add("assistant", "Old unrelated context.")
        for i in range(24):
            self.memory.add("user", "Recent turn %d." % i)
        self.memory.save_embedding(first, "p", "m", [1, 0, 0, 0, 0, 0, 0, 0])
        self.memory.save_embedding(second, "p", "m", [0, 1, 0, 0, 0, 0, 0, 0])
        found = self.memory.search_embeddings([0.99, 0.01, 0, 0, 0, 0, 0, 0], "p", "m")
        self.assertEqual([row["id"] for row in found], [first])
        self.assertGreater(found[0]["similarity"], 0.99)

    def test_embeddings_are_isolated_by_provider_and_model(self):
        message_id = self.memory.add("user", "Historical content.")
        self.memory.save_embedding(message_id, "p1", "m1", [1] * 8)
        self.assertEqual(self.memory.search_embeddings([1] * 8, "p2", "m1"), [])
        self.assertEqual(self.memory.search_embeddings([1] * 8, "p1", "m2"), [])

    def test_invalid_vectors_are_rejected(self):
        message_id = self.memory.add("user", "Historical content.")
        with self.assertRaisesRegex(ValueError, "non-finite"):
            self.memory.save_embedding(message_id, "p", "m", [float("nan")] * 8)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            self.memory.save_embedding(message_id, "p", "m", [1.0] * 3)

    def test_clear_removes_embeddings(self):
        message_id = self.memory.add("user", "Historical content.")
        self.memory.save_embedding(message_id, "p", "m", [1] * 8)
        self.memory.clear()
        self.assertEqual(self.memory.embedding_settings()["indexed_messages"], 0)


    def test_same_message_keeps_vectors_for_multiple_models(self):
        message_id = self.memory.add("user", "Historical provider migration detail.")
        for i in range(24):
            self.memory.add("user", "Recent turn %d." % i)
        self.memory.save_embedding(message_id, "provider-a", "model-a", [1, 0, 0, 0, 0, 0, 0, 0])
        self.memory.save_embedding(message_id, "provider-a", "model-b", [0, 1, 0, 0, 0, 0, 0, 0])
        first = self.memory.search_embeddings([1, 0, 0, 0, 0, 0, 0, 0], "provider-a", "model-a")
        second = self.memory.search_embeddings([0, 1, 0, 0, 0, 0, 0, 0], "provider-a", "model-b")
        self.assertEqual([row["id"] for row in first], [message_id])
        self.assertEqual([row["id"] for row in second], [message_id])
        self.assertEqual(self.memory.db.execute(
            "SELECT COUNT(*) FROM message_embeddings WHERE message_id=?", (message_id,)
        ).fetchone()[0], 2)

    def test_legacy_single_vector_table_migrates_without_losing_data(self):
        import sqlite3
        old_db = self.base / "legacy.sqlite3"
        connection = sqlite3.connect(old_db)
        connection.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        connection.execute("INSERT INTO messages (id,role,content) VALUES (1,'user','legacy detail')")
        for number in range(2, 10):
            connection.execute("INSERT INTO messages (id,role,content) VALUES (?,?,?)",
                               (number, "user", "recent %d" % number))
        connection.execute("CREATE TABLE message_embeddings (message_id INTEGER PRIMARY KEY, provider TEXT NOT NULL, model TEXT NOT NULL, dimensions INTEGER NOT NULL, vector_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE)")
        connection.execute("INSERT INTO message_embeddings (message_id,provider,model,dimensions,vector_json) VALUES (1,'old-provider','old-model',8,'[1,1,1,1,1,1,1,1]')")
        connection.commit()
        connection.close()
        with patch.multiple(memory_module, APP_DIR=self.base, DB=old_db):
            migrated = memory_module.Memory()
            try:
                self.assertEqual(migrated.search_embeddings([1] * 8, "old-provider", "old-model", exclude_recent=8)[0]["id"], 1)
                migrated.save_embedding(1, "new-provider", "new-model", [0, 1, 0, 0, 0, 0, 0, 0])
                self.assertEqual(migrated.db.execute(
                    "SELECT COUNT(*) FROM message_embeddings WHERE message_id=1"
                ).fetchone()[0], 2)
            finally:
                migrated.close()


if __name__ == "__main__":
    unittest.main()
