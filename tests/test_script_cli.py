"""Tests for CLI argument handling in scripts/make_terminal_svg.py and scripts/make_flashcards.py.

Run from the repo root:  python -m unittest discover tests
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_flashcards  # noqa: E402
import make_terminal_svg  # noqa: E402


class ScriptCliTest(unittest.TestCase):
    def run_script(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / script), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )

    def test_help_flags_print_usage_and_exit_zero_without_writing(self) -> None:
        for script, module in (
            ("make_terminal_svg.py", make_terminal_svg),
            ("make_flashcards.py", make_flashcards),
        ):
            for flag in ("-h", "--help"):
                with self.subTest(script=script, flag=flag):
                    with tempfile.TemporaryDirectory() as tmp:
                        fake_out = Path(tmp) / "out"
                        with mock.patch.object(module, "OUT", fake_out):
                            stdout = io.StringIO()
                            with contextlib.redirect_stdout(stdout):
                                rc = module.main([flag])
                            self.assertEqual(rc, 0)
                            self.assertIn("--check", stdout.getvalue())
                            self.assertFalse(fake_out.exists())

    def test_unknown_arguments_exit_two_and_write_nothing(self) -> None:
        cases = (
            ("--chek",),
            ("--unknown",),
            ("extra",),
            ("--check", "--extra"),
            ("--help", "--extra"),
        )
        for script, module in (
            ("make_terminal_svg.py", make_terminal_svg),
            ("make_flashcards.py", make_flashcards),
        ):
            for args in cases:
                with self.subTest(script=script, args=args):
                    with tempfile.TemporaryDirectory() as tmp:
                        fake_out = Path(tmp) / "out"
                        with mock.patch.object(module, "OUT", fake_out):
                            stderr = io.StringIO()
                            with contextlib.redirect_stderr(stderr):
                                rc = module.main(list(args))
                            self.assertEqual(rc, 2)
                            self.assertIn("usage:", stderr.getvalue().lower())
                            self.assertFalse(fake_out.exists())

    def test_subprocess_unknown_argument_exits_two_with_usage(self) -> None:
        for script, target in (
            ("make_terminal_svg.py", make_terminal_svg.OUT),
            ("make_flashcards.py", make_flashcards.OUT),
        ):
            with self.subTest(script=script):
                before_mtime = target.stat().st_mtime_ns
                result = self.run_script(script, "--chek")
                self.assertEqual(result.returncode, 2)
                self.assertIn("usage:", result.stderr.lower())
                self.assertEqual(target.stat().st_mtime_ns, before_mtime)


if __name__ == "__main__":
    unittest.main()
