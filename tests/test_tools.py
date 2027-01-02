import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import allanva.tools as tools_module
from allanva.tools import ToolError, ToolRegistry

class ToolRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        self.registry = ToolRegistry(self.root, approval_callback=lambda _: True)

    def tearDown(self):
        self.temp.cleanup()

    def call_tool(self, name, args):
        return self.registry.execute(name, json.dumps(args))

    def test_allanva_and_nexus_tools_are_registered_without_duplicates(self):
        names = [item["function"]["name"] for item in self.registry.definitions]
        expected = {"get_local_time", "get_termux_environment", "list_workspace",
                    "read_workspace_file", "write_workspace_file", "write_workspace_files",
                    "run_workspace_check", "list_workspace_checkpoints", "restore_workspace_checkpoint",
                    "inspect_project", "search_project", "search_files", "read_pdf", "run_shell"}
        self.assertTrue(expected.issubset(set(names)))
        self.assertEqual(len(names), len(set(names)))

    def test_batch_write_creates_checkpoint_and_restore_recovers_files(self):
        existing = self.root / "src" / "existing.py"
        existing.parent.mkdir(parents=True)
        existing.write_text("original = True\\n", encoding="utf-8")
        with patch.object(tools_module, "APP_DIR", Path(self.temp.name) / "private"):
            result = self.call_tool("write_workspace_files", {"files": [
                {"path": "src/existing.py", "content": "changed = True\\n", "overwrite": True},
                {"path": "new.txt", "content": "created by batch", "overwrite": False},
            ]})
            self.assertTrue(result["approved"])
            checkpoint_id = result["checkpoint_id"]
            self.assertEqual(existing.read_text(encoding="utf-8"), "changed = True\\n")
            self.assertTrue((self.root / "new.txt").exists())
            listed = self.call_tool("list_workspace_checkpoints", {})
            self.assertIn(checkpoint_id, [item["id"] for item in listed["checkpoints"]])
            restored = self.call_tool("restore_workspace_checkpoint", {
                "checkpoint_id": checkpoint_id
            })
        self.assertTrue(restored["approved"])
        self.assertEqual(existing.read_text(encoding="utf-8"), "original = True\\n")
        self.assertFalse((self.root / "new.txt").exists())

    def test_checkpoint_restore_refuses_files_changed_after_batch(self):
        target = self.root / "config.txt"
        target.write_text("before", encoding="utf-8")
        with patch.object(tools_module, "APP_DIR", Path(self.temp.name) / "private"):
            result = self.call_tool("write_workspace_files", {"files": [
                {"path": "config.txt", "content": "after", "overwrite": True}
            ]})
            target.write_text("later manual edit", encoding="utf-8")
            with self.assertRaisesRegex(ToolError, "changed after the checkpoint"):
                self.call_tool("restore_workspace_checkpoint", {
                    "checkpoint_id": result["checkpoint_id"]
                })
        self.assertEqual(target.read_text(encoding="utf-8"), "later manual edit")

    def test_project_discovery_tools_are_read_only(self):
        descriptions = {item["name"]: item for item in self.registry.descriptions}
        for name in ("inspect_project", "search_project"):
            self.assertEqual(descriptions[name]["approval"], "not_required")
            self.assertEqual(descriptions[name]["risk"], "read_only_workspace_code")

    def test_local_time_returns_timezone_aware_value(self):
        result = self.call_tool("get_local_time", {})
        self.assertIn("T", result["local_time"])
        self.assertTrue(result["utc_offset"])

    def test_environment_diagnostics_do_not_return_secrets(self):
        result = self.call_tool("get_termux_environment", {})
        self.assertIn("python", result)
        self.assertNotIn("api_key", json.dumps(result).lower())
        self.assertNotIn("token", json.dumps(result).lower())

    def test_unknown_tool_is_rejected(self):
        with self.assertRaises(ToolError):
            self.registry.execute("tool_that_does_not_exist", "{}")

    def test_strict_arguments(self):
        with self.assertRaises(ToolError):
            self.registry.execute("get_local_time", '{"command":"id"}')

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(ToolError):
            self.registry.execute("get_local_time", "{broken")

    def test_write_requires_approval_and_then_read_works(self):
        result = self.call_tool("write_workspace_file", {
            "path":"notes/hello.txt", "content":"hello", "overwrite":False
        })
        self.assertTrue(result["approved"])
        read = self.call_tool("read_workspace_file", {"path":"notes/hello.txt"})
        self.assertEqual(read["content"], "hello")

    def test_declined_write_does_not_create_file_or_directory(self):
        registry = ToolRegistry(self.root, approval_callback=lambda _: False)
        result = registry.execute("write_workspace_file", json.dumps({
            "path":"nope/file.txt", "content":"x", "overwrite":False
        }))
        self.assertFalse(result["approved"])
        self.assertFalse((self.root / "nope").exists())

    def test_write_without_approval_handler_is_blocked(self):
        registry = ToolRegistry(self.root)
        with self.assertRaises(ToolError):
            registry.execute("write_workspace_file", json.dumps({
                "path":"x.txt", "content":"x", "overwrite":False
            }))

    def test_batch_write_creates_multiple_files_with_one_approval(self):
        approvals = []
        registry = ToolRegistry(self.root, approval_callback=lambda message: approvals.append(message) or True)
        result = registry.execute("write_workspace_files", json.dumps({"files": [
            {"path": "src/main.py", "content": "print('hello')\\n", "overwrite": False},
            {"path": "README.md", "content": "# Project\\n", "overwrite": False},
        ]}))
        self.assertTrue(result["approved"])
        self.assertEqual(len(result["files_written"]), 2)
        self.assertEqual(len(approvals), 1)
        self.assertEqual((self.root / "src/main.py").read_text(), "print('hello')\\n")
        self.assertEqual((self.root / "README.md").read_text(), "# Project\\n")

    def test_declined_batch_write_changes_nothing(self):
        registry = ToolRegistry(self.root, approval_callback=lambda _: False)
        result = registry.execute("write_workspace_files", json.dumps({"files": [
            {"path": "src/main.py", "content": "print('no')", "overwrite": False},
            {"path": "README.md", "content": "no", "overwrite": False},
        ]}))
        self.assertFalse(result["approved"])
        self.assertFalse((self.root / "src").exists())
        self.assertFalse((self.root / "README.md").exists())

    def test_batch_write_rejects_duplicate_and_unsafe_paths_before_approval(self):
        approvals = []
        registry = ToolRegistry(self.root, approval_callback=lambda message: approvals.append(message) or True)
        duplicate = {"files": [
            {"path": "same.py", "content": "a", "overwrite": False},
            {"path": "./same.py", "content": "b", "overwrite": False},
        ]}
        with self.assertRaises(ToolError):
            registry.execute("write_workspace_files", json.dumps(duplicate))
        self.assertEqual(approvals, [])
        unsafe = {"files": [
            {"path": "../outside.py", "content": "x", "overwrite": False},
        ]}
        with self.assertRaises(ToolError):
            registry.execute("write_workspace_files", json.dumps(unsafe))
        self.assertEqual(approvals, [])

    def test_batch_write_can_replace_existing_files_only_when_explicit(self):
        existing = self.root / "existing.py"
        existing.write_text("old", encoding="utf-8")
        with self.assertRaises(ToolError):
            self.call_tool("write_workspace_files", {"files": [
                {"path": "existing.py", "content": "new", "overwrite": False},
            ]})
        self.assertEqual(existing.read_text(), "old")
        result = self.call_tool("write_workspace_files", {"files": [
            {"path": "existing.py", "content": "new", "overwrite": True},
        ]})
        self.assertTrue(result["approved"])
        self.assertEqual(existing.read_text(), "new")

    def test_batch_write_rolls_back_when_a_later_replace_fails(self):
        existing = self.root / "existing.py"
        existing.write_text("original", encoding="utf-8")
        real_replace = os.replace
        calls = []

        def fail_third_replace(source, destination):
            calls.append((source, destination))
            if len(calls) == 3:
                raise OSError("simulated replacement failure")
            return real_replace(source, destination)

        with patch("allanva.tools.os.replace", side_effect=fail_third_replace):
            with self.assertRaises(ToolError):
                self.call_tool("write_workspace_files", {"files": [
                    {"path": "existing.py", "content": "changed", "overwrite": True},
                    {"path": "new.py", "content": "new file", "overwrite": False},
                ]})

        self.assertEqual(existing.read_text(), "original")
        self.assertFalse((self.root / "new.py").exists())
        leftovers = [p.name for p in self.root.iterdir()
                     if p.name.startswith(".allanva-stage-")
                     or p.name.startswith(".allanva-backup-")]
        self.assertEqual(leftovers, [])

    def test_gradle_build_uses_fixed_wrapper_and_long_timeout_after_approval(self):
        wrapper = self.root / "gradlew"
        wrapper.write_text("#!/bin/sh\\nexit 0\\n", encoding="utf-8")
        approvals = []
        registry = ToolRegistry(self.root, approval_callback=lambda message: approvals.append(message) or True)
        completed = subprocess.CompletedProcess(args=[], returncode=0,
                                                stdout="BUILD SUCCESSFUL", stderr="")
        with patch("allanva.tools.subprocess.run", return_value=completed) as run:
            result = registry.execute("run_workspace_check", json.dumps({
                "operation": "gradle_build_debug"
            }))
        self.assertEqual(result["returncode"], 0)
        self.assertIn("assembleDebug", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["timeout"], 300)
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(len(approvals), 1)

    def test_missing_gradle_wrapper_is_rejected_before_approval(self):
        approvals = []
        registry = ToolRegistry(self.root, approval_callback=lambda message: approvals.append(message) or True)
        with self.assertRaisesRegex(ToolError, "Gradle wrapper"):
            registry.execute("run_workspace_check", json.dumps({
                "operation": "gradle_build_debug"
            }))
        self.assertEqual(approvals, [])

    def test_declined_gradle_build_does_not_execute(self):
        (self.root / "gradlew").write_text("#!/bin/sh\\nexit 0\\n", encoding="utf-8")
        registry = ToolRegistry(self.root, approval_callback=lambda _: False)
        with patch("allanva.tools.subprocess.run") as run:
            result = registry.execute("run_workspace_check", json.dumps({
                "operation": "gradle_build_debug"
            }))
        self.assertFalse(result["approved"])
        run.assert_not_called()

    def test_parent_traversal_is_blocked(self):
        with self.assertRaises(ToolError):
            self.call_tool("read_workspace_file", {"path":"../outside.txt"})

    def test_absolute_paths_are_blocked(self):
        with self.assertRaises(ToolError):
            self.call_tool("read_workspace_file", {"path":str(Path(self.temp.name) / "outside")})

    def test_symlinks_are_blocked(self):
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("private", encoding="utf-8")
        (self.root / "link.txt").symlink_to(outside)
        with self.assertRaises(ToolError):
            self.call_tool("read_workspace_file", {"path":"link.txt"})

    def test_existing_file_is_not_overwritten_without_flag(self):
        (self.root / "existing.txt").write_text("original", encoding="utf-8")
        with self.assertRaises(ToolError):
            self.call_tool("write_workspace_file", {
                "path":"existing.txt", "content":"changed", "overwrite":False
            })
        self.assertEqual((self.root / "existing.txt").read_text(), "original")

if __name__ == "__main__":
    unittest.main()
