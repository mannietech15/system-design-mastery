"""Tests for quiz.py and its question bank.

Run from the repo root:  python -m unittest discover tests
"""

from __future__ import annotations

import contextlib
import io
import random
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import quiz  # noqa: E402

CHAPTERS = sorted(p.name[:2] for p in ROOT.glob("[0-9][0-9]-*") if p.is_dir())


class QuestionBankTest(unittest.TestCase):
    def test_every_chapter_has_four_questions(self) -> None:
        counts = Counter(q[0] for q in quiz.QUESTIONS)
        self.assertEqual(sorted(counts), CHAPTERS)
        self.assertTrue(all(n == 4 for n in counts.values()), counts)

    def test_every_question_is_well_formed(self) -> None:
        for chapter, prompt, options, answer, explanation in quiz.QUESTIONS:
            with self.subTest(prompt=prompt[:40]):
                self.assertEqual(len(options), 4)
                self.assertEqual(len(set(options)), 4)
                self.assertIn(answer, range(4))
                self.assertTrue(prompt.strip() and explanation.strip())

    def test_no_duplicate_prompts(self) -> None:
        prompts = [q[1] for q in quiz.QUESTIONS]
        self.assertEqual(len(prompts), len(set(prompts)))


class QuizRunTest(unittest.TestCase):
    def play(self, selection: str | list[str], right: bool) -> tuple[int, int]:
        pending: list[str] = []

        def say(text: str) -> None:
            if text.startswith("\n["):  # a new question: queue the answer for it
                prompt = text.split("] ", 1)[1]
                question = next(q for q in quiz.QUESTIONS if q[1] == prompt)
                answer = question[3] if right else (question[3] + 1) % 4
                pending.append(quiz.LETTERS[answer])

        return quiz.run(selection, random.Random(1), ask_input=lambda _: pending.pop(0), say=say)

    def test_all_right_scores_full_marks(self) -> None:
        self.assertEqual(self.play("03", right=True), (4, 4))

    def test_two_chapters_asks_both_without_duplicates(self) -> None:
        asked: list[str] = []
        pending: list[str] = []

        def say(text: str) -> None:
            if text.startswith("\n["):
                chapter, prompt = text[2:].split("] ", 1)
                asked.append(chapter)
                question = next(q for q in quiz.QUESTIONS if q[1] == prompt)
                pending.append(quiz.LETTERS[question[3]])

        score = quiz.run(
            ["03", "05"], random.Random(1), ask_input=lambda _: pending.pop(0), say=say
        )
        self.assertEqual(score, (8, 8))
        self.assertEqual(Counter(asked), {"03": 4, "05": 4})

    def test_repeated_chapter_is_asked_once(self) -> None:
        self.assertEqual(self.play(["03", "03"], right=True), (4, 4))

    def test_all_wrong_scores_zero(self) -> None:
        self.assertEqual(self.play("all", right=False), (0, len(quiz.QUESTIONS)))

    def test_random_mode_asks_ten(self) -> None:
        self.assertEqual(self.play("random", right=True), (10, 10))

    def test_unknown_chapter_raises(self) -> None:
        for selection in ("99", ["03", "99"], []):
            with self.subTest(selection=selection):
                with self.assertRaises(ValueError):
                    quiz.run(selection, random.Random(1))


class QuizCliTest(unittest.TestCase):
    def test_help_flag_prints_usage_and_exits_zero(self) -> None:
        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                buf = io.StringIO()
                with mock.patch.object(sys, "argv", ["quiz.py", flag]):
                    with contextlib.redirect_stdout(buf):
                        with self.assertRaises(SystemExit) as ctx:
                            quiz.main()
                self.assertEqual(ctx.exception.code, 0)
                self.assertIn("python quiz.py", buf.getvalue())
                self.assertIn("python quiz.py 03 05", buf.getvalue())

    def test_unknown_argument_mentions_help_and_exits_nonzero(self) -> None:
        for args in (["--unknown"], ["99"], ["03", "nonsense"], ["3", "99"]):
            with self.subTest(args=args):
                buf = io.StringIO()
                with mock.patch.object(sys, "argv", ["quiz.py", *args]):
                    with contextlib.redirect_stdout(buf):
                        with self.assertRaises(SystemExit) as ctx:
                            quiz.main()
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn("--help", buf.getvalue())

    def test_single_and_multiple_chapter_arguments(self) -> None:
        cases = [
            (["quiz.py"], "random"),
            (["quiz.py", "3"], ["03"]),
            (["quiz.py", "all"], "all"),
            (["quiz.py", "3", "5"], ["03", "05"]),
            (["quiz.py", "3", "3"], ["03", "03"]),
        ]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                with mock.patch.object(sys, "argv", argv):
                    with mock.patch.object(quiz, "run") as run_mock:
                        quiz.main()
                self.assertEqual(run_mock.call_args.args[0], expected)


if __name__ == "__main__":
    unittest.main()
