"""Tests for scripts/check_predictions.py."""

from __future__ import annotations

import io
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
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
            demo = patch.object(check_predictions, "run_changed_demo")
            with self.subTest(body=body), demo as run:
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

    def test_changed_demo_sees_the_same_argv_as_python_demo_py(self) -> None:
        # A demo with its own argument parser (such as --seed) must not crash under the runner.
        (self.folder / "demo.py").write_text(
            "import argparse, sys\n"
            "parser = argparse.ArgumentParser()\n"
            "parser.add_argument('--seed', type=int, default=SEED)\n"
            "print(parser.parse_args().seed, len(sys.argv), __file__.endswith('demo.py'))\n",
            encoding="utf-8")
        output = check_predictions.run_changed_demo(self.folder, "default=SEED", "default=7")
        self.assertEqual(output, "7 1 True\n")

    def test_timeout_is_reported_and_remaining_experiments_still_run(self) -> None:
        timeout = subprocess.TimeoutExpired(cmd="python demo.py", timeout=120)
        with patch.object(
            check_predictions, "run_changed_demo", side_effect=[timeout, "second ok\n"]
        ) as run:
            count, problems = self.check(
                "<!-- predict: A => B -->\n```text\nfirst\n```\n\n"
                "<!-- predict: C => D -->\n```text\nsecond ok\n```\n"
            )
        self.assertEqual(count, 2)
        self.assertEqual(len(problems), 1)
        self.assertIn("02-example: B:", problems[0])
        self.assertIn("timed out", problems[0])
        self.assertEqual(run.call_count, 2)


class CheckPredictionsParallelTests(unittest.TestCase):

    def _make_fake_root(self, names: tuple[str, ...]) -> tuple[tempfile.TemporaryDirectory, Path]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for name in names:
            (root / name).mkdir()
        return tmp, root

    def test_preserves_sorted_output_and_problem_order(self) -> None:
        _, root = self._make_fake_root(("01-slow", "02-fast", "03-none"))

        def fake_check(folder: Path) -> tuple[int, list[str]]:
            if folder.name == "01-slow":
                time.sleep(0.08)
                return 2, ["01-slow problem"]
            if folder.name == "02-fast":
                return 1, ["02-fast problem"]
            return 0, []

        buf = io.StringIO()
        with (
            patch.object(check_predictions, "REPO_ROOT", root),
            patch.object(check_predictions, "check_folder", side_effect=fake_check),
            redirect_stdout(buf),
        ):
            code = check_predictions.main()

        self.assertEqual(code, 1)
        lines = [line for line in buf.getvalue().splitlines() if line]
        self.assertEqual(lines[:3], ["FAIL  01-slow (2)", "FAIL  02-fast (1)", "none  03-none (0)"])
        self.assertEqual(lines[3:5], ["01-slow problem", "02-fast problem"])
        self.assertEqual(lines[-1], "3 experiment(s) checked, 2 problem(s).")

    def test_returns_zero_when_all_pass(self) -> None:
        _, root = self._make_fake_root(("01-alpha", "02-beta"))

        buf = io.StringIO()
        with (
            patch.object(check_predictions, "REPO_ROOT", root),
            patch.object(check_predictions, "check_folder", return_value=(1, [])),
            redirect_stdout(buf),
        ):
            code = check_predictions.main()

        self.assertEqual(code, 0)
        self.assertIn("2 experiment(s) checked, 0 problem(s).", buf.getvalue())

    def test_worker_count_matches_cap(self) -> None:
        _, root = self._make_fake_root(("01-alpha",))

        for cpus, expected in ((1, 1), (2, 1), (4, 2), (6, 3), (8, 4), (28, 4)):
            with (
                patch.object(check_predictions, "REPO_ROOT", root),
                patch.object(check_predictions, "check_folder", return_value=(0, [])),
                patch.object(check_predictions.os, "cpu_count", return_value=cpus),
                patch.object(
                    check_predictions,
                    "ThreadPoolExecutor",
                    wraps=check_predictions.ThreadPoolExecutor,
                ) as executor_cls,
                redirect_stdout(io.StringIO()),
            ):
                check_predictions.main()
            executor_cls.assert_called_once_with(max_workers=expected)


if __name__ == "__main__":
    unittest.main()
