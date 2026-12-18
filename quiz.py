"""Test yourself: a terminal quiz over every chapter.

    python quiz.py          10 random questions from all chapters
    python quiz.py 03       every question for chapter 03
    python quiz.py all      every question, shuffled

Type the letter of your answer. After each question you see whether you were right, why,
and which chapter to reread. Standard library only.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent / "quiz"))
from questions import QUESTIONS, Q  # noqa: E402

LETTERS = "abcd"


def chapter_folder(chapter: str) -> str:
    matches = sorted(p.name for p in Path(__file__).resolve().parent.glob(f"{chapter}-*"))
    return matches[0] if matches else chapter


def ask(question: Q, ask_input: Callable[[str], str], say: Callable[[str], None]) -> bool:
    chapter, prompt, options, answer, explanation = question
    say(f"\n[{chapter}] {prompt}")
    for letter, option in zip(LETTERS, options):
        say(f"   {letter}) {option}")
    valid = list(LETTERS[:len(options)])  # a list, not a string: "" is "in" every string
    choice = ""
    while choice not in valid:
        choice = ask_input("   your answer: ").strip().lower()[:1]
    correct = LETTERS.index(choice) == answer
    say(f"   {'correct' if correct else 'not quite: the answer is ' + LETTERS[answer]}. "
        f"{explanation}")
    if not correct:
        say(f"   reread: {chapter_folder(chapter)}/README.md")
    return correct


def run(selection: str, rng: random.Random, ask_input: Callable[[str], str] = input,
        say: Callable[[str], None] = print) -> tuple[int, int]:
    if selection == "random":
        chosen = rng.sample(QUESTIONS, 10)
    else:
        chosen = [q for q in QUESTIONS if selection == "all" or q[0] == selection]
        if not chosen:
            raise ValueError(f"no questions for chapter {selection!r}")
        rng.shuffle(chosen)
    score = sum(ask(question, ask_input, say) for question in chosen)
    say(f"\nScore: {score} / {len(chosen)}")
    return score, len(chosen)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0)
    selection = sys.argv[1].zfill(2) if len(sys.argv) > 1 and sys.argv[1] != "all" else (
        "all" if len(sys.argv) > 1 else "random")
    try:
        run(selection, random.Random())
    except (KeyboardInterrupt, EOFError):
        print("\nbye")
    except ValueError as error:
        print(f"{error} (run with --help for usage)")
        sys.exit(2)


if __name__ == "__main__":
    main()
