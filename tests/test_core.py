from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from markdown_local_check.core import check_paths


class LocalLinkTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def check(self, source, **kwargs):
        return check_paths([source], root=self.root, **kwargs)

    def test_relative_files_images_and_parent_paths(self):
        source = self.write("docs/start.md", "[guide](guide.md)\n![logo](../logo.png)\n")
        self.write("docs/guide.md", "# Guide\n")
        self.write("logo.png", b"synthetic image bytes")
        result = self.check(source)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["files_checked"], 1)
        self.assertEqual(result["links_checked"], 2)
        self.assertEqual(result["issue_count"], 0)

    def test_percent_encoded_path_and_query(self):
        source = self.write("start.md", "[report](reports/quarter%20one.txt?download=1#ignored)\n")
        self.write("reports/quarter one.txt", "report")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_root_relative_path_is_resolved_under_explicit_root(self):
        source = self.write("docs/deep/start.md", "[guide](/guide.md#overview)\n")
        self.write("guide.md", "# Overview\n")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_current_document_and_markdown_target_anchors(self):
        source = self.write("start.md", "# Quick Start!\n[here](#quick-start)\n[other](guide.MARKDOWN#details)\n")
        self.write("guide.MARKDOWN", "# Details\n")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_duplicate_and_setext_heading_anchors(self):
        source = self.write("start.md", "# Repeat\n# Repeat\n# Repeat\nAnother Title\n-------------\n[a](#repeat) [b](#repeat-1) [c](#repeat-2) [d](#another-title)\n")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_percent_encoded_unicode_fragment(self):
        source = self.write("start.md", "# Café\n[here](#caf%C3%A9)\n")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_missing_target_and_missing_heading_are_broken(self):
        source = self.write("start.md", "[file](missing.md)\n[anchor](guide.md#missing)\n")
        self.write("guide.md", "# Present\n")
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issue_count"], 2)
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 2])
        self.assertEqual([issue["target"] for issue in result["issues"]], ["missing.md", "guide.md#missing"])

    def test_non_markdown_anchor_and_image_fragment_do_not_require_heading(self):
        source = self.write("start.md", "[report](report.txt#section)\n![preview](preview.md#no-heading)\n")
        self.write("report.txt", "plain text")
        self.write("preview.md", "plain Markdown")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_linked_image_checks_both_destinations(self):
        source = self.write("start.md", "[![preview](missing.png)](guide.md)\n")
        self.write("guide.md", "# Guide\n")
        result = self.check(source)
        self.assertEqual(result["links_checked"], 2)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issues"][0]["target"], "missing.png")

    def test_reference_image_inside_link_uses_document_definitions(self):
        source = self.write("start.md", "[![preview][picture]](guide.md)\n[picture]: image.png\n")
        self.write("guide.md", "# Guide\n")
        self.write("image.png", b"image")
        result = self.check(source)
        self.assertEqual(result["links_checked"], 2)
        self.assertEqual(result["status"], "ok")

    def test_external_schemes_and_protocol_relative_urls_are_skipped(self):
        source = self.write("start.md", "[web](https://invalid.example/path)\n[mail](mailto:nobody@example.invalid)\n[custom](custom:document)\n[cdn](//invalid.example/logo.png)\n")
        result = self.check(source)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["links_skipped"], 4)
        self.assertEqual(result["links_checked"], 0)

    def test_fences_inline_code_and_comments_are_ignored(self):
        source = self.write("start.md", "```markdown\n[not a link](missing-one.md)\n```\n~~~\n[not a link](missing-two.md)\n~~~\n`[literal](missing-three.md)`\n<!--\n[comment](missing-four.md)\n-->\n[real](present.txt)\n")
        self.write("present.txt", "present")
        result = self.check(source)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["links_checked"], 1)

    def test_headings_inside_code_are_not_anchors(self):
        source = self.write("start.md", "```\n# Fake Heading\n```\n[bad](#fake-heading)\n")
        self.assertEqual(self.check(source)["status"], "broken")

    def test_fence_inside_comment_does_not_hide_following_links_or_headings(self):
        source = self.write(
            "start.md",
            "<!--\n```\n[ignored](hidden.md)\n# Hidden\n-->\n"
            "# Visible\n[good](#visible)\n[bad](missing.md)\n[hidden](#hidden)\n",
        )
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 3)
        self.assertEqual(result["issue_count"], 2)
        self.assertEqual(
            [(issue["line"], issue["code"]) for issue in result["issues"]],
            [(8, "missing_target"), (9, "missing_anchor")],
        )

    def test_comment_opener_inside_inline_code_does_not_hide_real_link(self):
        source = self.write("start.md", "`<!--`\n[bad](missing.md)\n")
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 2)
        self.assertEqual(result["issues"][0]["code"], "missing_target")

    def test_comment_opener_inside_fenced_code_does_not_hide_real_link(self):
        source = self.write(
            "start.md", "```html\n<!-- [ignored](hidden.md)\n```\n[bad](missing.md)\n"
        )
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 4)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_multiline_comment_masks_code_and_links_but_preserves_source_lines(self):
        source = self.write(
            "start.md", "<!-- `literal\n[ignored](hidden.md)\n-->\n[bad](missing.md)\n"
        )
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 4)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_multiline_inline_code_masks_comments_and_links_but_preserves_lines(self):
        source = self.write(
            "start.md", "`literal\n<!-- [ignored](hidden.md)\n`\n[bad](missing.md)\n"
        )
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 4)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_unmatched_inline_code_does_not_close_inside_fenced_block(self):
        source = self.write(
            "start.md",
            "`literal\n```python\n`\n[ignored](hidden.md)\n```\n[bad](missing.md)\n",
        )
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 6)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_inline_code_does_not_cross_blank_line(self):
        source = self.write("start.md", "`literal\n\n[bad](missing.md)\n`\n")
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 3)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_inline_code_does_not_cross_atx_heading(self):
        source = self.write("start.md", "`literal\n# [bad](missing.md)\n`\n")
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 2)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_comment_closing_before_link_on_same_line_keeps_real_link(self):
        source = self.write("start.md", "<!-- ` [ignored](hidden.md) --> [bad](missing.md)\n")
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["links_checked"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 1)
        self.assertEqual(result["issues"][0]["target"], "missing.md")

    def test_full_and_collapsed_reference_links(self):
        source = self.write("start.md", "[guide][User GUIDE]\n[manual][]\n![preview][picture]\n\n[user guide]: guide.md#overview \"Guide title\"\n[manual]: <manual with spaces.txt>\n[picture]: image.png\n")
        self.write("guide.md", "# Overview\n")
        self.write("manual with spaces.txt", "manual")
        self.write("image.png", b"image")
        result = self.check(source)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["links_checked"], 3)

    def test_reference_label_whitespace_is_normalized(self):
        source = self.write("start.md", "[guide][user   guide]\n[user guide]: guide.txt\n")
        self.write("guide.txt", "guide")
        self.assertEqual(self.check(source)["status"], "ok")

    def test_undefined_explicit_reference_is_reported_at_usage(self):
        source = self.write("start.md", "Introduction\n\n[guide][undefined]\n")
        result = self.check(source)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"][0]["line"], 3)

    def test_balanced_parentheses_angle_destinations_and_titles(self):
        source = self.write("start.md", "[report](report(final).txt \"Quarterly report\")\n[notes](<notes with spaces.txt> 'Notes')\n")
        self.write("report(final).txt", "report")
        self.write("notes with spaces.txt", "notes")
        result = self.check(source)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["links_checked"], 2)

    def test_retained_issue_cap_preserves_total_count(self):
        source = self.write("start.md", "[a](a.txt)\n[b](b.txt)\n[c](c.txt)\n")
        result = self.check(source, max_issues=1)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issue_count"], 3)
        self.assertEqual(len(result["issues"]), 1)
        self.assertTrue(result["truncated"])

    def test_zero_issue_cap_still_fails_broken_links(self):
        source = self.write("start.md", "[a](missing.txt)\n")
        result = self.check(source, max_issues=0)
        self.assertEqual(result["status"], "broken")
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"], [])
        self.assertTrue(result["truncated"])

    def test_negative_issue_cap_is_invalid(self):
        source = self.write("start.md", "text\n")
        with self.assertRaises(ValueError):
            self.check(source, max_issues=-1)

    def test_missing_source_is_operational_error(self):
        result = self.check(self.root / "missing.md")
        self.assertEqual(result["status"], "error")
        self.assertGreater(result["issue_count"], 0)

    def test_invalid_utf8_source_is_operational_error(self):
        source = self.write("start.md", b"\xff\xfe\n")
        self.assertEqual(self.check(source)["status"], "error")

    def test_invalid_utf8_anchor_target_is_operational_error(self):
        source = self.write("start.md", "[guide](guide.md#overview)\n")
        self.write("guide.md", b"\xff\n")
        self.assertEqual(self.check(source)["status"], "error")

    def test_oversized_markdown_is_operational_error(self):
        source = self.write("start.md", b"x" * (2 * 1024 * 1024 + 1))
        self.assertEqual(self.check(source)["status"], "error")

    def test_parent_path_escape_is_broken_even_when_file_exists(self):
        with tempfile.TemporaryDirectory() as outside:
            target = Path(outside).resolve() / "outside.txt"
            target.write_text("outside", encoding="utf-8")
            import os

            relative = Path(os.path.relpath(target, self.root)).as_posix()
            source = self.write("start.md", f"[outside]({relative})\n")
            self.assertEqual(self.check(source)["status"], "broken")

    def test_symlink_escape_is_broken(self):
        with tempfile.TemporaryDirectory() as outside:
            target = Path(outside).resolve() / "outside.txt"
            target.write_text("outside", encoding="utf-8")
            try:
                (self.root / "shortcut.txt").symlink_to(target)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            source = self.write("start.md", "[outside](shortcut.txt)\n")
            self.assertEqual(self.check(source)["status"], "broken")

    def test_operational_error_takes_precedence_over_broken_link(self):
        source = self.write("start.md", "[missing](missing.txt)\n")
        result = check_paths([source, self.root / "absent.md"], root=self.root)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["issue_count"], 2)

    def test_multiple_sources_and_inputs_are_unchanged(self):
        first = self.write("first.md", "# First\n[second](second.md#second)\n")
        second = self.write("second.md", "# Second\n[first](first.md#first)\n")
        paths = [first, second]
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        result = check_paths(paths, root=self.root)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["files_checked"], 2)
        self.assertEqual(result["links_checked"], 2)
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths})


if __name__ == "__main__":
    unittest.main()
