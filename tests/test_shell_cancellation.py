import subprocess
import unittest
from unittest.mock import patch

from nexus import shell


class ShellCancellationTests(unittest.TestCase):
    def test_timeout_terminates_process_group(self):
        proc = unittest.mock.Mock()
        proc.pid = 1234
        proc.communicate.side_effect = [
            subprocess.TimeoutExpired(["bash", "-c", "sleep 30"], 5),
            ("partial output", "partial error"),
        ]
        with patch("nexus.shell.subprocess.Popen", return_value=proc) as popen, \
             patch("nexus.shell.os.killpg") as killpg:
            result = shell._run_cancellable(["bash", "-c", "sleep 30"], "/tmp", 5)
        self.assertTrue(result["timed_out"])
        self.assertFalse(result["cancelled"])
        self.assertEqual(result["stdout"], "partial output")
        popen.assert_called_once()
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        killpg.assert_called_once_with(1234, shell.signal.SIGTERM)

    def test_keyboard_interrupt_terminates_process_group_and_returns_cancelled(self):
        proc = unittest.mock.Mock()
        proc.pid = 5678
        proc.communicate.side_effect = [
            KeyboardInterrupt(),
            ("stopped", ""),
        ]
        with patch("nexus.shell.subprocess.Popen", return_value=proc), \
             patch("nexus.shell.os.killpg") as killpg:
            result = shell._run_cancellable(["python", "-c", "while True: pass"], "/tmp", 20)
        self.assertFalse(result["timed_out"])
        self.assertTrue(result["cancelled"])
        self.assertEqual(result["returncode"], 130)
        self.assertEqual(result["stdout"], "stopped")
        killpg.assert_called_once_with(5678, shell.signal.SIGTERM)

    def test_shell_result_marks_user_cancellation(self):
        with patch("nexus.shell._resolve_cwd", return_value=("/tmp", None)), \
             patch("nexus.shell._run_cancellable", return_value={
                 "returncode": 130, "stdout": "", "stderr": "",
                 "timed_out": False, "cancelled": True,
             }):
            result = shell.run_shell("echo test")
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["success"] if "success" in result else False)
        self.assertEqual(result["returncode"], 130)


if __name__ == "__main__":
    unittest.main()
