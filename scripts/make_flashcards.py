"""Turn every chapter's "Interview angle" questions into one Anki flashcard deck.

Usage (from the repo root):
    python scripts/make_flashcards.py           # write flashcards/system-design-mastery.tsv
    python scripts/make_flashcards.py --check   # fail if the committed deck is out of date

The chapter READMEs are the single source of truth: each numbered item in "## Interview
angle" starts with the question in quotes, then the answer hint, then sometimes a
"*Likely follow-up:*". This script splits each item into the front and back of a card, so
editing a README and re-running it keeps the deck in step. A test runs --check's logic.

The file is tab-separated text with Anki's file headers (Anki 2.1.54 or later reads them,
see https://docs.ankiweb.net/importing/text-files.html#file-headers), so File > Import
picks the separator, the deck name and the tags column by itself.
"""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "flashcards" / "system-design-mastery.tsv"
HEADERS = [
    "#separator:Tab",
    "#html:true",
    "#deck:System Design Mastery",
    "#columns:Front\tBack\tTags",
    "#tags column:3",
]

# '1. "Question?" Answer...' The question ends at the first quote followed by a space,
# which every README writes as ?" or ." (checked by the test, which expects 8 cards per chapter).
ITEM = re.compile(r'^\d+\. "(?P<question>.+?[?.!])" (?P<answer>.+)$')
FOLLOW_UP = re.compile(r"\*(?:Likely )?[Ff]ollow-up:\*")


def to_html(markdown: str) -> str:
    """The little markdown the answers use, as Anki HTML. Escaping first matters twice:
    a stray < must not become a tag, and a raw " would make Anki's reader treat the field
    as quoted text."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown)  # links: keep only the words
    text = html.escape(text, quote=True)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\*([^*]+)\*", r"<i>\1</i>", text)


def numbered_items(section: str) -> list[str]:
    """Each '1. ...' item as one line. An indented line continues the item above it, so an
    answer wrapped in the README keeps its second line (and its follow-up) on the card."""
    items: list[str] = []
    in_item = False
    for line in section.splitlines():
        if re.match(r"^\d+\. ", line):
            items.append(line.strip())
            in_item = True
        elif in_item and line[:1].isspace() and line.strip():
            items[-1] += " " + line.strip()
        else:
            in_item = False  # a blank or unindented line ends the item
    return items


def chapter_cards(readme: Path) -> list[tuple[str, str, str]]:
    folder = readme.parent.name  # for example "03-consistent-hashing"
    number, slug = folder.split("-", 1)
    title = readme.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
    section = readme.read_text(encoding="utf-8").split("## Interview angle", 1)[1]
    section = section.split("\n## ", 1)[0]
    cards = []
    for item in numbered_items(section):
        match = ITEM.match(item)
        if not match:
            # Never skip a question quietly: a missing card is a bug nobody would notice.
            raise ValueError(f"{readme}: can't read interview item {item[:60]!r}; "
                             'expected: N. "Question?" Answer...')
        answer, *follow_up = FOLLOW_UP.split(match["answer"], maxsplit=1)
        front = f"<small>{to_html(title)}</small><br>{to_html(match['question'])}"
        back = to_html(answer.strip())
        if follow_up:
            back += f"<br><br><b>Likely follow-up:</b> {to_html(follow_up[0].strip())}"
        cards.append((front, back, f"ch{number} {slug}"))
    return cards


def build() -> str:
    rows = list(HEADERS)
    for readme in sorted(ROOT.glob("[0-9][0-9]-*/README.md")):
        rows += ["\t".join(card) for card in chapter_cards(readme)]
    return "\n".join(rows) + "\n"


def card_count(deck: str) -> int:
    return sum(1 for line in deck.splitlines() if line and not line.startswith("#"))


def wants_check(args: list[str]) -> bool:
    """True for --check, False for no arguments. Anything else stops here, before a file is
    written: a typo such as --chek must not quietly regenerate everything (and pass in CI).
    --help prints the module docstring (the usage) and exits 0; any other argument exits 2."""
    if args in ([], ["--check"]):
        return bool(args)
    if args in (["-h"], ["--help"]):
        print(__doc__.strip())
        sys.exit(0)
    usage = "usage: python scripts/make_flashcards.py [--check]  (--help for details)"
    print(f"unknown argument: {' '.join(args)}\n{usage}", file=sys.stderr)
    sys.exit(2)


def main() -> None:
    check = wants_check(sys.argv[1:])
    deck = build()
    if check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != deck:
            name = OUT.relative_to(ROOT)
            sys.exit(f"{name} is out of date: run python scripts/make_flashcards.py")
        print(f"{OUT.relative_to(ROOT)} is up to date ({card_count(deck)} cards)")
        return
    OUT.parent.mkdir(exist_ok=True)
    # newline="\n" so Windows writes the same bytes as Linux and the check still passes.
    OUT.write_text(deck, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)} ({card_count(deck)} cards)")


if __name__ == "__main__":
    main()
