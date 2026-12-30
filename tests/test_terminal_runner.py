import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from allanva.tools import ToolError, ToolRegistry


class WorkspaceCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        self.approvals = []
        self.registry = ToolRegistry(
            self.root, approval_callback=lambda action: self.approvals.append(action) or True
        )

    def tearDown(self):
        self.temp.cleanup()

    def call_check(self, operation):
        return self.registry.execute("run_workspace_check", json.dumps({"operation": operation}))

    def test_schema_rejects_extra_command_arguments(self):
        with self.assertRaises(ToolError):
            self.registry.execute("run_workspace_check",
                                  '{"operation":"git_status","command":"id"}')

    def test_unknown_operation_is_rejected(self):
        with self.assertRaises(ToolError):
            self.call_check("arbitrary_shell")

    @patch("allanva.tools.subprocess.run")
    def test_python_version_uses_fixed_command_without_approval(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = "Python 3.11.0"
        run.return_value.stderr = ""
        result = self.call_check("python_version")
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(self.approvals, [])
        kwargs = run.call_args.kwargs
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["cwd"], self.root)
        self.assertNotIn("GROQ_API_KEY", kwargs["env"])

    @patch("allanva.tools.subprocess.run")
    def test_tests_require_approval_and_use_fixed_unittest_command(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = "OK"
        run.return_value.stderr = ""
        result = self.call_check("python_tests")
        self.assertTrue(result["approved"])
        self.assertEqual(len(self.approvals), 1)
        command = run.call_args.args[0]
        self.assertEqual(command[1:], ["-m", "unittest", "discover", "-s", "tests", "-v"])

    @patch("allanva.tools.subprocess.run")
    def test_declined_tests_are_not_executed(self, run):
        registry = ToolRegistry(self.root, approval_callback=lambda _: False)
        result = registry.execute("run_workspace_check",
                                  '{"operation":"python_tests"}')
        self.assertFalse(result["approved"])
        run.assert_not_called()

    @patch("allanva.tools.subprocess.run")
    def test_timeout_is_reported_without_crashing_agent(self, run):
        from subprocess import TimeoutExpired
        run.side_effect = TimeoutExpired(cmd=["python"], timeout=30, output="partial")
        result = self.call_check("python_version")
        self.assertTrue(result["timed_out"])
        self.assertIsNone(result["returncode"])


if __name__ == "__main__":
    unittest.main()
