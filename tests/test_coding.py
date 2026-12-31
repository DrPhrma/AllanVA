import tempfile
import unittest
from pathlib import Path

from allanva.coding import CodingError, inspect_project, search_project


class ProjectInspectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir()
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text(
            "def greet():\n    return 'hello AllanVA'\n", encoding="utf-8"
        )
        (self.root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        (self.root / "README.md").write_text("# Demo\n", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "ignored.js").write_text(
            "hello AllanVA\n", encoding="utf-8"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_inspect_project_reports_files_and_markers(self):
        result = inspect_project(self.root)
        self.assertEqual(result["files_scanned"], 3)
        self.assertIn("pyproject.toml", result["project_markers"])
        self.assertEqual(result["file_types"][".py"], 1)

    def test_search_project_returns_literal_match_and_line(self):
        result = search_project(self.root, "hello allanva")
        self.assertEqual(len(result["matches"]), 1)
        self.assertEqual(result["matches"][0]["path"], "src/app.py")
        self.assertEqual(result["matches"][0]["line"], 2)

    def test_search_is_case_insensitive(self):
        self.assertEqual(len(search_project(self.root, "HELLO ALLANVA")["matches"]), 1)

    def test_search_rejects_empty_or_oversized_query(self):
        with self.assertRaises(CodingError):
            search_project(self.root, " ")
        with self.assertRaises(CodingError):
            search_project(self.root, "x" * 201)

    def test_absolute_and_parent_paths_are_rejected(self):
        with self.assertRaises(CodingError):
            inspect_project(self.root, "/etc")
        with self.assertRaises(CodingError):
            inspect_project(self.root, "../outside")

    def test_symlink_is_not_followed(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (outside / "secret.py").write_text("needle\n", encoding="utf-8")
        (self.root / "escape").symlink_to(outside, target_is_directory=True)
        result = search_project(self.root, "needle")
        self.assertEqual(result["matches"], [])

    def test_search_does_not_read_sensitive_files(self):
        (self.root / ".env").write_text("needle\n", encoding="utf-8")
        (self.root / "credentials.json").write_text("needle\n", encoding="utf-8")
        (self.root / "private.pem").write_text("needle\n", encoding="utf-8")
        result = search_project(self.root, "needle")
        self.assertEqual(result["matches"], [])

    def test_result_limit_is_bounded(self):
        for number in range(5):
            (self.root / f"match{number}.txt").write_text("needle\n", encoding="utf-8")
        result = search_project(self.root, "needle", max_results=2)
        self.assertEqual(len(result["matches"]), 2)
        self.assertTrue(result["truncated"])


if __name__ == "__main__":
    unittest.main()
