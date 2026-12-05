"""Regression tests for the documentation integrity validator."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tools.check_docs_integrity import extract_link_targets, validate_docs

BANNER = (
    "> **Status:** AKTUALNY\n"
    "> **Ostatnia merytoryczna zmiana:** 2026-12-06\n"
)


class ExtractLinkTargetsTests(unittest.TestCase):
    def test_extracts_markdown_reference_and_html_links(self) -> None:
        fence = chr(96) * 3
        tick = chr(96)
        text = (
            "[inline](guide.md#start)\n"
            "[reference][guide]\n"
            "[guide]: <other%20guide.md> \"title\"\n"
            '<a href="page.html">page</a>\n'
            + tick + "[ignored](missing-inline.md)" + tick + "\n"
            + fence + "markdown\n[ignored](missing-block.md)\n" + fence + "\n"
            + "[external](https://example.com/doc.md)\n"
        )
        self.assertCountEqual(
            extract_link_targets(text),
            ["guide.md#start", "other%20guide.md", "page.html", "https://example.com/doc.md"],
        )


class ValidateDocsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "docs" / "nested").mkdir(parents=True)
        (self.root / "README.md").write_text("root", encoding="utf-8")
        (self.root / "docs" / "guide.md").write_text(
            BANNER + "\n# Guide\n\n[Root](../README.md)\n", encoding="utf-8"
        )
        (self.root / "docs" / "nested" / "detail page.md").write_text(
            BANNER + "\n# Detail\n", encoding="utf-8"
        )
        (self.root / "docs" / "INDEX.md").write_text(
            "# Index\n\n" + BANNER + "\n"
            "[Guide](guide.md)\n[nested](nested/detail%20page.md)\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_valid_docs_pass(self) -> None:
        errors, document_count, link_count = validate_docs(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(document_count, 3)
        self.assertEqual(link_count, 3)

    def test_missing_index_entry_fails(self) -> None:
        index = self.root / "docs" / "INDEX.md"
        index.write_text(
            index.read_text(encoding="utf-8").replace(
                "[nested](nested/detail%20page.md)\n", ""
            ),
            encoding="utf-8",
        )
        errors, _, _ = validate_docs(self.root)
        self.assertTrue(any("missing index entry" in error for error in errors))

    def test_missing_banner_fails(self) -> None:
        path = self.root / "docs" / "guide.md"
        path.write_text("# Guide\n", encoding="utf-8")
        errors, _, _ = validate_docs(self.root)
        self.assertTrue(any("guide.md: missing or invalid Status" in error for error in errors))
        self.assertTrue(any("guide.md: missing Ostatnia" in error for error in errors))

    def test_broken_relative_link_fails(self) -> None:
        path = self.root / "docs" / "guide.md"
        path.write_text(BANNER + "\n[Missing](missing.md)\n", encoding="utf-8")
        errors, _, _ = validate_docs(self.root)
        self.assertTrue(any("broken relative link 'missing.md'" in error for error in errors))

    def test_relative_links_are_checked_outside_docs(self) -> None:
        (self.root / "README.md").write_text(
            "[Missing](docs/not-here.md)\n", encoding="utf-8"
        )
        errors, _, _ = validate_docs(self.root)
        self.assertTrue(any("README.md: broken relative link" in error for error in errors))

    def test_repository_docs_integrity_passes(self) -> None:
        repository_root = Path(__file__).resolve().parents[1]
        if not (repository_root / "docs").is_dir():
            self.skipTest("repository documentation is not available in this test fixture")
        errors, document_count, link_count = validate_docs(repository_root)
        self.assertEqual(errors, [], "\n".join(errors))
        self.assertGreater(document_count, 0)
        self.assertGreater(link_count, 0)

    def test_external_and_anchor_links_are_ignored(self) -> None:
        path = self.root / "docs" / "guide.md"
        path.write_text(
            BANNER + "\n[External](https://example.com/a.md) [Anchor](#section)\n",
            encoding="utf-8",
        )
        errors, _, link_count = validate_docs(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(link_count, 2)


if __name__ == "__main__":
    unittest.main()
