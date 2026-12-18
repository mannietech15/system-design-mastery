"""Tests for scripts/make_banner.py and assets/banner.svg."""

from __future__ import annotations

import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import make_banner  # noqa: E402


def keyframe_percentages(svg: str) -> dict[str, list[float]]:
    blocks: dict[str, list[float]] = {}
    for chunk in svg.split("@keyframes ")[1:]:
        name, rest = chunk.split("{", 1)
        depth, end = 1, 0
        for i, ch in enumerate(rest):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        blocks[name.strip()] = [float(p) for p in re.findall(r"(\d+(?:\.\d+)?)%", rest[:end])]
    return blocks


class MakeBannerTest(unittest.TestCase):
    def test_overlapping_flashes_stay_monotonically_ordered(self) -> None:
        frames = make_banner.flashes([3.53, 3.62, 3.71, 4.45, 4.45, 9.95], "fill", "#000", "#fff",
                                     length=0.4)
        times = [t for t, _ in frames]
        self.assertEqual(times, sorted(times))
        self.assertGreaterEqual(times[0], 0.0)
        self.assertLessEqual(times[-1], make_banner.CYCLE)

    def test_committed_banner_keyframes_are_monotonically_ordered(self) -> None:
        svg = make_banner.OUT.read_text(encoding="utf-8")
        blocks = keyframe_percentages(svg)
        self.assertGreater(len(blocks), 0)
        for name, pcts in blocks.items():
            with self.subTest(keyframe=name):
                self.assertEqual(pcts, sorted(pcts))

    def test_cli_defaults_output_path_and_handles_help_and_bad_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_out = Path(tmp) / "banner.svg"
            with mock.patch.object(make_banner, "OUT", fake_out):
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(make_banner.main(["--help"]), 0)
                self.assertFalse(fake_out.exists())

                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(make_banner.main(["--unknown"]), 2)
                self.assertIn("usage:", stderr.getvalue().lower())
                self.assertFalse(fake_out.exists())

                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(make_banner.main([]), 0)
                self.assertTrue(fake_out.is_file())


if __name__ == "__main__":
    unittest.main()
