import unittest

from nexus.scheduler import (
    MIN_INTERVAL_MINUTES,
    MAX_INTERVAL_MINUTES,
    schedule_diagnostics,
)


class SchedulerValidationTests(unittest.TestCase):
    def test_rejects_interval_below_android_minimum(self):
        result = schedule_diagnostics(MIN_INTERVAL_MINUTES - 1)
        self.assertFalse(result["ok"])
        self.assertIn("15", result["error"])

    def test_rejects_interval_above_limit(self):
        result = schedule_diagnostics(MAX_INTERVAL_MINUTES + 1)
        self.assertFalse(result["ok"])

    def test_rejects_non_boolean_persisted_flag(self):
        result = schedule_diagnostics(60, persisted="yes")
        self.assertFalse(result["ok"])
        self.assertIn("persisted", result["error"])


if __name__ == "__main__":
    unittest.main()
