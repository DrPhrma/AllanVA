import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from nexus.ocr import _run_process


class OCRProcessCancellationTests(unittest.TestCase):
    def test_helper_returns_completed_process(self):
        result = _run_process([sys.executable, "-c", "print('ok')"], timeout=5)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_timeout_raises_after_stopping_helper(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            _run_process(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                timeout=0.1,
            )

    @patch("nexus.ocr.os.killpg")
    @patch("nexus.ocr.subprocess.Popen")
    def test_keyboard_interrupt_terminates_process_group(self, popen, killpg):
        process = Mock()
        process.pid = 4567
        process.poll.return_value = None
        process.communicate.side_effect = [KeyboardInterrupt(), (b"", b"")]
        popen.return_value = process
        with self.assertRaises(KeyboardInterrupt):
            _run_process(["fake-ocr"], timeout=10)
        killpg.assert_called_once()
        self.assertEqual(killpg.call_args.args[0], 4567)


if __name__ == "__main__":
    unittest.main()
