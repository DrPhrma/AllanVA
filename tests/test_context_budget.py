import json
import unittest

from allanva.agent import _fit_request_messages


class ContextBudgetTests(unittest.TestCase):
    def test_preserves_system_and_latest_user_request(self):
        messages = [
            {"role": "system", "content": "SYSTEM RULES"},
            {"role": "user", "content": "old " * 5000},
            {"role": "assistant", "content": "answer " * 5000},
            {"role": "user", "content": "latest request"},
        ]
        fitted = _fit_request_messages(messages, max_bytes=180)
        self.assertEqual(fitted[0]["content"], "SYSTEM RULES")
        self.assertEqual(fitted[-1]["content"], "latest request")
        self.assertLessEqual(len(json.dumps(fitted, ensure_ascii=False, separators=(",", ":")).encode("utf-8")), 180)

    def test_short_history_is_left_unchanged(self):
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
        self.assertEqual(_fit_request_messages(messages), messages)

    def test_long_old_turn_is_shortened_before_being_dropped(self):
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "old " * 1000},
            {"role": "user", "content": "latest"},
        ]
        fitted = _fit_request_messages(messages, max_bytes=10000)
        self.assertIn("older context shortened", fitted[1]["content"])
        self.assertEqual(fitted[-1]["content"], "latest")


if __name__ == "__main__":
    unittest.main()
