"""Tests for scripts/make_terminal_svg.py's command line.

Run from the repo root:  python -m unittest discover tests
"""

from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_terminal_svg  # noqa: E402


class TerminalSvgCliTest(unittest.TestCase):
    """Only no arguments or --check: a typo must not regenerate every recording."""

    def run_main(self, *args: str) -> tuple[int, str, Path, mock.Mock]:
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch)
        out = scratch / "demos"
        stdout, stderr = io.StringIO(), io.StringIO()
        # demo_output runs every chapter's demo: it must not even start.
        with mock.patch.object(make_terminal_svg, "OUT", out), \
                mock.patch.object(make_terminal_svg, "demo_output") as demo_output, \
                mock.patch.object(sys, "argv", ["make_terminal_svg.py", *args]), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), \
                self.assertRaises(SystemExit) as ctx:
            make_terminal_svg.main()
        return ctx.exception.code, stdout.getvalue() + stderr.getvalue(), out, demo_output

    def test_an_unknown_argument_exits_2_and_writes_nothing(self) -> None:
        for args in (["--chek"], ["--check", "extra"], ["01-rate-limiter"]):
            with self.subTest(args=args):
                code, output, out, demo_output = self.run_main(*args)
                self.assertEqual(code, 2)
                self.assertIn("usage:", output)
                self.assertFalse(out.exists())
                demo_output.assert_not_called()

    def test_help_prints_the_usage_exits_0_and_writes_nothing(self) -> None:
        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                code, output, out, demo_output = self.run_main(flag)
                self.assertEqual(code, 0)
                self.assertIn("python scripts/make_terminal_svg.py --check", output)
                self.assertFalse(out.exists())
                demo_output.assert_not_called()

    def test_no_arguments_and_check_are_accepted(self) -> None:
        self.assertFalse(make_terminal_svg.wants_check([]))
        self.assertTrue(make_terminal_svg.wants_check(["--check"]))


if __name__ == "__main__":
    unittest.main()
