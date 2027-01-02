import subprocess
import unittest
from unittest.mock import Mock, patch

from nexus import voice


class VoiceSessionTests(unittest.TestCase):
    def test_session_processes_multiple_turns_and_speaks(self):
        captures = iter([
            {"ok": True, "transcript": "What time is it?"},
            {"ok": True, "transcript": "Summarise that."},
        ])
        ask = Mock(side_effect=["It is noon.", "Here is the summary."])
        speak = Mock(return_value={"ok": True})
        result = voice.run_session(2, listen=lambda: next(captures), ask=ask, speak=speak)
        self.assertEqual(result, {"ok": True, "turns": 2, "stopped": "turn_limit_reached"})
        self.assertEqual(ask.call_count, 2)
        self.assertEqual(speak.call_count, 2)

    def test_stop_phrase_ends_without_sending_to_ai(self):
        ask = Mock()
        result = voice.run_session(
            5, listen=lambda: {"ok": True, "transcript": "stop listening"},
            ask=ask, speak=Mock()
        )
        self.assertEqual(result["stopped"], "user_requested")
        self.assertEqual(result["turns"], 0)
        ask.assert_not_called()

    def test_listen_error_stops_session(self):
        result = voice.run_session(
            5, listen=lambda: {"error": "permission denied"},
            ask=Mock(), speak=Mock()
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["stopped"], "no_speech_or_listen_error")

    def test_turn_count_is_bounded(self):
        result = voice.run_session(21, ask=Mock(), speak=Mock())
        self.assertFalse(result["ok"])
        self.assertIn("1 to 20", result["error"])

    def test_speech_helper_uses_process_group_and_timeout_cleanup(self):
        process = Mock()
        process.pid = 4444
        process.poll.return_value = None
        process.communicate.side_effect = [subprocess.TimeoutExpired(["speech"], 1), ("", "")]
        with patch("nexus.voice.os.killpg") as killpg:
            voice._stop_process(process)
        self.assertEqual(killpg.call_count, 2)
        self.assertEqual(killpg.call_args_list[0].args, (4444, voice.signal.SIGTERM))
        self.assertEqual(killpg.call_args_list[1].args, (4444, voice.signal.SIGKILL))


if __name__ == "__main__":
    unittest.main()
