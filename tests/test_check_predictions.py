"""Tests for scripts/check_predictions.py."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_predictions  # noqa: E402


class CheckFolderTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "02-example"
        self.folder.mkdir()
        root = patch.object(check_predictions, "REPO_ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def check(self, text: str) -> tuple[int, list[str]]:
        (self.folder / "README.md").write_text(text, encoding="utf-8")
        return check_predictions.check_folder(self.folder)

    def test_marker_separated_from_answer_is_reported(self) -> None:
        count, problems = self.check(
            "<!-- predict: OLD => NEW -->\nNot a code block.\n```text\nresult\n```\n"
        )
        self.assertEqual(count, 0)
        self.assertEqual(len(problems), 1)
        self.assertIn("02-example/README.md", problems[0])
        self.assertIn("1 prediction marker", problems[0])

    def test_malformed_marker_cannot_swallow_next_experiment(self) -> None:
        with patch.object(check_predictions, "run_changed_demo", return_value="ok\n") as run:
            count, problems = self.check(
                "<!-- predict: FIRST -> SECOND -->\n```text\nignored\n```\n\n"
                "<!-- predict: OLD => NEW -->\n```text\nok\n```\n"
            )
        self.assertEqual(count, 1)
        self.assertEqual(len(problems), 1)
        self.assertIn("02-example/README.md", problems[0])
        run.assert_called_once_with(self.folder, "OLD", "NEW")

    def test_empty_and_blank_answers_are_reported_without_running_demo(self) -> None:
        for body in ("", " \t\n  \n"):
            with self.subTest(body=body), patch.object(check_predictions, "run_changed_demo") as run:
                count, problems = self.check(f"<!-- predict: OLD => NEW -->\n```text\n{body}```\n")
                self.assertEqual(count, 1)
                self.assertEqual(len(problems), 1)
                self.assertIn("02-example/README.md", problems[0])
                self.assertIn("no non-blank lines", problems[0])
                run.assert_not_called()

    def test_valid_answer_still_checks_real_output(self) -> None:
        with patch.object(check_predictions, "run_changed_demo", return_value="first\n ok \n"):
            count, problems = self.check("<!-- predict: OLD => NEW -->\n```text\nok\n```\n")
        self.assertEqual((count, problems), (1, []))


if __name__ == "__main__":
    unittest.main()
