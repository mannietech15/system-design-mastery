import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Event
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_terminal_svg  # noqa: E402


class MakeTerminalSvgTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / "assets" / "demos"
        self.chapters = []
        for name in ("01-alpha", "02-beta", "03-gamma"):
            folder = self.root / name
            folder.mkdir()
            (folder / "demo.py").touch()
            self.chapters.append(folder)

    def test_parallel_write_keeps_chapter_order_and_reports_failures(self) -> None:
        first, second, third = self.chapters
        reached_third = Event()

        def fake_demo(chapter: Path) -> list[str]:
            if chapter == first:
                self.assertTrue(reached_third.wait(timeout=5))
                raise RuntimeError("boom")
            if chapter == second:
                raise subprocess.TimeoutExpired("python demo.py", 120)
            reached_third.set()
            return [f"line from {chapter.name}"]

        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(make_terminal_svg, "REPO", self.root),
            patch.object(make_terminal_svg, "OUT", self.out),
            patch.object(make_terminal_svg.os, "cpu_count", return_value=4),
            patch.object(make_terminal_svg, "demo_output", side_effect=fake_demo),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            code = make_terminal_svg.main([])

        self.assertEqual(code, 1)
        self.assertEqual(
            stdout.getvalue().splitlines(),
            ["wrote assets\\demos\\03-gamma.svg" if sys.platform == "win32"
             else "wrote assets/demos/03-gamma.svg"],
        )
        self.assertTrue((self.out / "03-gamma.svg").is_file())
        err_lines = stderr.getvalue().splitlines()
        self.assertEqual(len(err_lines), 2)
        self.assertIn("01-alpha: demo failed: boom", err_lines[0])
        self.assertIn("02-beta: demo failed:", err_lines[1])

    def test_parallel_check_reports_stale_in_chapter_order(self) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        for folder in self.chapters:
            (self.out / f"{folder.name}.svg").write_text("stale", encoding="utf-8")

        reached_third = Event()

        def fake_demo(chapter: Path) -> list[str]:
            if chapter == self.chapters[0]:
                self.assertTrue(reached_third.wait(timeout=5))
            elif chapter == self.chapters[2]:
                reached_third.set()
            return [chapter.name]

        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(make_terminal_svg, "REPO", self.root),
            patch.object(make_terminal_svg, "OUT", self.out),
            patch.object(make_terminal_svg.os, "cpu_count", return_value=8),
            patch.object(make_terminal_svg, "demo_output", side_effect=fake_demo),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            code = make_terminal_svg.main(["--check"])

        self.assertEqual(code, 1)
        self.assertEqual(stderr.getvalue(), "")
        self.assertIn(
            "out of date (run python scripts/make_terminal_svg.py): "
            "01-alpha.svg, 02-beta.svg, 03-gamma.svg",
            stdout.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()
