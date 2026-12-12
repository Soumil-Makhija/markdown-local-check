from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from markdown_local_check.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def run_json(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(["--root", str(self.root), "--format", "json", *map(str, args)])
        return status, json.loads(output.getvalue())

    def test_recursive_discovery_skips_dependency_directories(self):
        (self.root / "guide.md").write_text("# Guide\n", encoding="utf-8")
        vendor = self.root / "node_modules"
        vendor.mkdir()
        (vendor / "broken.md").write_text("[bad](missing.md)", encoding="utf-8")
        status, report = self.run_json(self.root)
        self.assertEqual(status, 0)
        self.assertEqual(report["files_checked"], 1)

    def test_json_failure_remains_failure_when_diagnostics_hidden(self):
        source = self.root / "broken.md"
        source.write_text("[bad](missing.md)\n", encoding="utf-8")
        status, report = self.run_json("--max-issues", "0", source)
        self.assertEqual(status, 1)
        self.assertEqual(report["issue_count"], 1)
        self.assertEqual(report["issues"], [])
        self.assertTrue(report["truncated"])

    def test_missing_source_is_exit_two(self):
        status, report = self.run_json(self.root / "absent.md")
        self.assertEqual(status, 2)
        self.assertEqual(report["status"], "error")

    def test_empty_directory_is_exit_two(self):
        status, report = self.run_json(self.root)
        self.assertEqual(status, 2)
        self.assertEqual(report["issues"][0]["code"], "no_sources")

    def test_duplicate_sources_count_once(self):
        source = self.root / "guide.md"
        source.write_text("# Guide\n", encoding="utf-8")
        status, report = self.run_json(source, source)
        self.assertEqual(status, 0)
        self.assertEqual(report["files_checked"], 1)


if __name__ == "__main__":
    unittest.main()
