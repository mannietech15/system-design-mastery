"""Tests for scripts/check_code_links.py."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_code_links  # noqa: E402


class CodeLinksTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_valid_name_and_line_links_pass(self) -> None:
        self.write(
            "ch/mod.py",
            "class Service:\n"
            "    def handle(self) -> None:\n"
            "        pass\n",
        )
        self.write(
            "ch/README.md",
            "- [`Service(debug=True)`](mod.py#L1-L3)\n"
            "- [`Service.handle`](mod.py#L2-L3) and [`handle`](mod.py#L2)\n"
            "- see [line 3](mod.py#L3)\n",
        )
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_matching_line_and_range_labels_pass(self) -> None:
        self.write("ch/mod.py", "pass\n" * 5)
        self.write(
            "ch/README.md",
            "[Line 2](mod.py#L2), [lines 2-4](mod.py#L2-L4), [Lines 3 to 5](mod.py#L3-L5)\n",
        )
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_reports_the_link_and_location_for_stale_line_labels(self) -> None:
        self.write("ch/mod.py", "pass\n" * 100)
        for link in (
            "[line 80](mod.py#L85)",
            "[lines 72-76](mod.py#L72-L77)",
            "[Lines 36 to 40](mod.py#L35-L40)",
            "[line 2](mod.py#L2-L4)",
            "[lines 2-4](mod.py#L2)",
        ):
            with self.subTest(link=link):
                self.write("ch/README.md", f"# Intro\nSee {link}.\n")
                problems = check_code_links.broken_links(self.root)
                self.assertEqual(len(problems), 1)
                self.assertIn("ch/README.md:2", problems[0])
                self.assertIn(link, problems[0])

    def test_matching_numbers_still_need_an_in_bounds_target(self) -> None:
        self.write("ch/mod.py", "pass\n")
        self.write("ch/README.md", "[lines 1-2](mod.py#L1-L2)\n[line 3](missing.py#L3)\n")
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 2)
        self.assertIn("out of range", problems[0])
        self.assertIn("file not found", problems[1])

    def test_ignores_examples_remote_urls_and_free_form_labels(self) -> None:
        self.write(
            "ch/README.md",
            "~~~md\n[line 3](missing.py#L5)\n~~~\n"
            "[line 3](https://example.org/mod.py#L5) and [see line 3](mod.py#L5)\n",
        )
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_catches_link_moved_by_one_line(self) -> None:
        self.write(
            "ch/mod.py",
            "# inserted comment\n"
            "def handle() -> None:\n"
            "    pass\n",
        )
        self.write("ch/README.md", "See [`handle`](mod.py#L1-L2).\n")
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("ch/README.md:1", problems[0])
        self.assertIn("[`handle`](mod.py#L1-L2)", problems[0])
        self.assertIn("# inserted comment", problems[0])

    def test_accepts_range_starting_at_decorator(self) -> None:
        self.write(
            "ch/mod.py",
            "class Box:\n"
            "    @property\n"
            "    def state(self) -> int:\n"
            "        return 1\n"
            "\n"
            "    @classmethod\n"
            "    def load(cls) -> 'Box':\n"
            "        return cls()\n",
        )
        self.write(
            "ch/README.md",
            "- [`state`](mod.py#L2-L4)\n"
            "- [`Box.load`](mod.py#L6-L8)\n",
        )
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_catches_function_range_that_is_too_short(self) -> None:
        self.write("ch/mod.py", "def handle() -> None:\n    value = 1\n    return value\n")
        self.write("ch/README.md", "See [`handle`](mod.py#L1-L2).\n")
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("[`handle`](mod.py#L1-L2)", problems[0])
        self.assertIn("ends on line 3, not line 2", problems[0])

    def test_catches_function_range_that_is_too_long(self) -> None:
        self.write(
            "ch/mod.py",
            "def handle() -> None:\n"
            "    pass\n"
            "\n"
            "\n"
            "def other() -> None:\n"
            "    pass\n",
        )
        self.write("ch/README.md", "See [`handle`](mod.py#L1-L6).\n")
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("ends on line 2, not line 6", problems[0])

    def test_decorated_function_range_must_reach_its_last_line(self) -> None:
        self.write(
            "ch/mod.py",
            "class Box:\n"
            "    @property\n"
            "    def state(self) -> int:\n"
            "        value = 1\n"
            "        return value\n",
        )
        self.write(
            "ch/README.md",
            "- [`state`](mod.py#L2-L5)\n"
            "- [`state`](mod.py#L2-L4)\n",
        )
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("[`state`](mod.py#L2-L4)", problems[0])
        self.assertIn("ends on line 5, not line 4", problems[0])

    def test_catches_class_range_that_is_too_short(self) -> None:
        self.write(
            "ch/mod.py",
            "class Box:\n"
            "    def state(self) -> int:\n"
            "        return 1\n",
        )
        self.write("ch/README.md", "See [`Box`](mod.py#L1-L2).\n")
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("ends on line 3, not line 2", problems[0])

    def test_links_to_constants_still_check_only_the_start_line(self) -> None:
        self.write("ch/mod.py", "MAX_RETRIES = (\n    3\n)\n")
        self.write(
            "ch/README.md",
            "See [`MAX_RETRIES`](mod.py#L1-L2) and [`MAX_RETRIES`](mod.py#L1-L3).\n",
        )
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_rejects_decorator_above_different_definition(self) -> None:
        self.write(
            "ch/mod.py",
            "class Box:\n"
            "    @property\n"
            "    def other(self) -> int:\n"
            "        return 1\n",
        )
        self.write("ch/README.md", "- [`state`](mod.py#L2-L4)\n")
        self.assertEqual(len(check_code_links.broken_links(self.root)), 1)

    def test_catches_missing_file_and_out_of_range_line(self) -> None:
        self.write("ch/mod.py", "def ok() -> None:\n    pass\n")
        self.write(
            "ch/README.md",
            "- [`ok`](missing.py#L1)\n"
            "- [`ok`](mod.py#L10)\n"
            "- [`ok`](mod.py#L1-L99)\n",
        )
        self.assertEqual(len(check_code_links.broken_links(self.root)), 3)

    def test_skips_fenced_code_blocks_and_hidden_folders(self) -> None:
        self.write("ch/README.md", "```markdown\n[`nope`](missing.py#L1)\n```\n")
        self.write(".venv/README.md", "[`nope`](missing.py#L1)\n")
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_nested_fences_do_not_hide_broken_links_after_block(self) -> None:
        self.write("ch/mod.py", "def real() -> None:\n    pass\n")
        self.write(
            "ch/README.md",
            "````markdown\n"
            "```python\n"
            "[`ignored`](missing.py#L1)\n"
            "````\n"
            "After block: [`real`](mod.py#L2)\n",
        )
        problems = check_code_links.broken_links(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("ch/README.md:5", problems[0])
        self.assertIn("[`real`](mod.py#L2)", problems[0])

    def test_exact_file_lengths_count_blank_lines_and_the_last_line(self) -> None:
        self.write("ch/mod.py", "x = 1\n\ny = 2")
        self.write(
            "ch/README.md",
            "All in [mod.py](mod.py), 3 lines:\n"
            "All in [mod.py](mod.py). It's longer than most chapters (3 lines).\n"
            "See [mod.py](mod.py) or [another.py](another.py).\n"
            "All in [mod.py](mod.py), ~20 lines.\n"
            "See [remote](https://example.org/mod.py), 12 lines.\n"
            "~~~md\n[missing.py](missing.py), 12 lines.\n~~~\n"
            "See [mod.py](mod.py). The example below is short (12 lines).\n"
            "In [mod.py](mod.py), 12 lines changed in this release.\n"
            "See [mod.py](mod.py) for the example below (12 lines).\n"
            "See [mod.py](mod.py) and [their guide](guide.md) (12 lines).\n",
        )
        self.assertEqual(check_code_links.broken_links(self.root), [])

    def test_reports_stale_file_lengths(self) -> None:
        self.write("ch/mod.py", "pass\n" * 10)
        for description in (
            ", 12 lines:",
            " (12 lines)",
            ". It's longer than most chapters (12 lines).",
        ):
            with self.subTest(description=description):
                self.write("ch/README.md", f"# Code\nAll in [mod.py](mod.py){description}\n")
                problems = check_code_links.broken_links(self.root)
                self.assertEqual(len(problems), 1)
                self.assertIn("ch/README.md:2", problems[0])
                self.assertIn("mod.py", problems[0])
                self.assertIn("12", problems[0])
                self.assertIn("10", problems[0])

    def test_the_repo_itself_passes(self) -> None:
        self.assertEqual(check_code_links.broken_links(ROOT), [])


if __name__ == "__main__":
    unittest.main()
