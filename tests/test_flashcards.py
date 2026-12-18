"""Tests for scripts/make_flashcards.py and the committed Anki deck.

Run from the repo root:  python -m unittest discover tests
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import make_flashcards  # noqa: E402

CHAPTERS = sorted(p.name[:2] for p in ROOT.glob("[0-9][0-9]-*") if p.is_dir())


def cards(deck: str) -> list[list[str]]:
    return [line.split("\t") for line in deck.splitlines() if not line.startswith("#")]


class FlashcardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.deck = make_flashcards.build()

    def test_the_committed_deck_matches_the_readmes(self) -> None:
        # Edited a README's interview questions? Run: python scripts/make_flashcards.py
        committed = make_flashcards.OUT.read_text(encoding="utf-8")
        self.assertEqual(committed, self.deck)

    def test_every_interview_question_becomes_one_card(self) -> None:
        # 8 per chapter: if a README item stops matching the pattern, its card would vanish.
        per_chapter = Counter(card[2][2:4] for card in cards(self.deck))
        self.assertEqual(sorted(per_chapter), CHAPTERS)
        self.assertTrue(all(n == 8 for n in per_chapter.values()), per_chapter)

    def test_every_card_has_three_clean_fields(self) -> None:
        for front, back, *rest in cards(self.deck):
            with self.subTest(front=front[:60]):
                self.assertEqual(len(rest), 1)  # front, back, tags: a stray tab would add one
                self.assertTrue(front and back)
                # Raw quotes would make Anki read a field as quoted text; markdown left over
                # means a conversion was missed.
                for leftover in ('"', "`", "**"):
                    self.assertNotIn(leftover, front + back)

    def write_readme(self, interview_angle: str) -> Path:
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch)
        folder = scratch / "99-example"
        folder.mkdir()
        readme = folder / "README.md"
        readme.write_text(f"# 99 · Example\n\n## Interview angle\n\n{interview_angle}\n"
                          "## Red flags\n", encoding="utf-8")
        return readme

    def test_a_wrapped_answer_keeps_its_second_line_and_follow_up(self) -> None:
        # Regression test for #30: lines after the first used to be dropped silently.
        readme = self.write_readme('1. "Why?" First line\n   second line. '
                                   "*Likely follow-up:* what then?\n")
        [(_, back, _)] = make_flashcards.chapter_cards(readme)
        self.assertEqual(back, "First line second line.<br><br><b>Likely follow-up:</b> "
                               "what then?")

    def test_an_item_it_cannot_read_is_an_error_not_a_missing_card(self) -> None:
        readme = self.write_readme("1. Why is there no quote around this question?\n")
        with self.assertRaises(ValueError):
            make_flashcards.chapter_cards(readme)

    def test_a_follow_up_moves_to_its_own_line(self) -> None:
        back = make_flashcards.chapter_cards(ROOT / "01-rate-limiter" / "README.md")[0][1]
        self.assertIn("<br><br><b>Likely follow-up:</b> where does the limiter live", back)

    def test_stars_inside_code_spans_are_not_turned_into_emphasis(self) -> None:
        self.assertEqual(
            make_flashcards.to_html("`a * b` and `c * d`"),
            "<code>a * b</code> and <code>c * d</code>",
        )
        self.assertEqual(
            make_flashcards.to_html("`a ** b` and `c ** d`"),
            "<code>a ** b</code> and <code>c ** d</code>",
        )
        self.assertEqual(
            make_flashcards.to_html("*see `a * b` here* and **bold `x ** y`**"),
            "<i>see <code>a * b</code> here</i> and <b>bold <code>x ** y</code></b>",
        )


if __name__ == "__main__":
    unittest.main()
