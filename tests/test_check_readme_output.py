"""Tests for scripts/check_readme_output.py."""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_readme_output  # noqa: E402


class CheckChapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.chapter = Path(self.temp.name) / "02-example"
        self.chapter.mkdir()
        (self.chapter / "demo.py").touch()
        (self.chapter / "README.md").write_text(
            "<!-- demo-output:start -->\n"
            "```text\nexpected\n```\n"
            "<!-- demo-output:end -->\n",
            encoding="utf-8",
        )

    def test_runtime_error_is_reported(self) -> None:
        with patch.object(
            check_readme_output, "run_demo", side_effect=RuntimeError("boom")
        ):
            problems = check_readme_output.check_chapter(self.chapter)

        self.assertEqual(len(problems), 1)
        self.assertIn("demo failed", problems[0])
        self.assertIn("boom", problems[0])

    def test_timeout_is_reported(self) -> None:
        error = check_readme_output.subprocess.TimeoutExpired(
            cmd="python demo.py", timeout=60
        )
        with patch.object(check_readme_output, "run_demo", side_effect=error):
            problems = check_readme_output.check_chapter(self.chapter)

        self.assertEqual(len(problems), 1)
        self.assertIn("demo failed", problems[0])

    def test_main_reports_parallel_checks_in_order_even_after_failures(self) -> None:
        second = Path(self.temp.name) / "03-example"
        third = Path(self.temp.name) / "04-example"
        for chapter in (second, third):
            chapter.mkdir()
            (chapter / "demo.py").touch()
            (chapter / "README.md").write_bytes((self.chapter / "README.md").read_bytes())

        # Keep the first demo waiting until the other worker has reached the third.
        reached_third = Event()

        def demo(chapter: Path) -> str:
            if chapter == self.chapter:
                self.assertTrue(reached_third.wait(timeout=5))
                raise RuntimeError("boom")
            if chapter == second:
                raise check_readme_output.subprocess.TimeoutExpired("python demo.py", 60)
            reached_third.set()
            return "expected\n"

        output = io.StringIO()
        with (
            patch.object(check_readme_output, "REPO_ROOT", Path(self.temp.name)),
            patch.object(check_readme_output.os, "cpu_count", return_value=4),
            patch.object(check_readme_output, "run_demo", side_effect=demo),
            redirect_stdout(output),
        ):
            result = check_readme_output.main()

        self.assertEqual(result, 1)
        self.assertEqual(output.getvalue().splitlines()[:3], [
            "FAIL  02-example", "FAIL  03-example", "ok    04-example",
        ])
        self.assertIn("02-example: demo failed: boom", output.getvalue())
        self.assertIn("03-example: demo failed:", output.getvalue())
        self.assertIn("3 chapter(s) and design(s) checked, 2 problem(s)", output.getvalue())


if __name__ == "__main__":
    unittest.main()
