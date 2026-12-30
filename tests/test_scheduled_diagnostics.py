import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus import scheduled_diagnostics


class ScheduledDiagnosticsTests(unittest.TestCase):
    def test_background_job_logs_health_and_security_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            with patch("pathlib.Path.home", return_value=fake_home), \
                 patch.object(scheduled_diagnostics, "run_diagnostics", return_value={
                     "healthy_core": True,
                     "missing_binaries": [],
                     "missing_modules": [],
                     "storage_and_db": {"memory_db_healthy": True},
                     "suggestions": [],
                 }), \
                 patch.object(scheduled_diagnostics, "scan_repository", return_value={
                     "ok": False,
                     "finding_count": 1,
                     "findings": [{"type": "possible_secret", "path": "config.py", "line": 4}],
                 }):
                self.assertEqual(scheduled_diagnostics.main(), 0)
            log = fake_home / ".nexus" / "scheduled_diagnostics.jsonl"
            record = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
            self.assertTrue(record["healthy_core"])
            self.assertFalse(record["security_scan"]["ok"])
            self.assertEqual(record["security_scan"]["finding_count"], 1)


if __name__ == "__main__":
    unittest.main()
