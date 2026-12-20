"""Check that code links in Markdown still point at the named definition or line range.

Chapter and design READMEs link to code by line, like [`handle`](idempotency.py#L74-L101).
When a change adds or removes lines above a definition, those links silently drift.
Some READMEs also give an exact line count next to a link to the whole file.
Run it from anywhere: python scripts/check_code_links.py
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Local Python links can name a definition or spell out the line numbers in the label.
LINE_LABEL = r"(?i:lines?\s+(\d+)(?:(?:\s*-\s*|\s+to\s+)(\d+))?)"
LINK = re.compile(
    rf"\[(?:`([^`]+)`|{LINE_LABEL})\]"
    r"\(([^)#\s]+\.py)#L(\d+)(?:-L(\d+))?\)"
)
FENCE_OPEN = re.compile(r"^\s*(`{3,}|~{3,})")
# Designs say ", 207 lines". Chapters 27 and 28 say "It's longer ... (234 lines)".
# Avoid counts for a separate example or a description of how many lines changed.
FILE_LENGTH = re.compile(
    r"\[[^\[\]]+\]\(([^)#\s]+\.py)\)"
    r"(?:, (\d+) lines?(?=[.,:]|\s*$)"
    r"|(?:\. It(?:'s| is) [^\[\]().!?]+)? \((\d+) lines?\))"
)


def _markdown_files(root: Path) -> list[Path]:
    # Prefer git's tracked files so untracked local notes are ignored; fall back to a
    # directory walk in non-git folders (such as temporary test directories).
    if (root / ".git").exists():
        result = subprocess.run(
            ["git", "ls-files", "-z", "--", "*.md"],
            cwd=root, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        if result.returncode == 0:
            return sorted(
                root / p for p in result.stdout.split("\0") if p and (root / p).is_file()
            )
    return sorted(
        p for p in root.rglob("*.md")
        if not any(part.startswith(".") for part in p.relative_to(root).parts)
    )


def _definition_line(lines: list[str], start: int) -> str | None:
    """Return the line at `start`, stepping past decorators directly above a definition."""
    idx = start - 1
    while idx < len(lines) and lines[idx].lstrip().startswith("@"):
        idx += 1
    return lines[idx] if idx < len(lines) else None


def _definition_spans(lines: list[str]) -> list[tuple[str, set[int], int]]:
    """Return (name, allowed start lines, last line) for every function and class."""
    try:
        tree = ast.parse("\n".join(lines))
    except SyntaxError:
        return []
    spans: list[tuple[str, set[int], int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if node.end_lineno is None:
            continue
        starts = {node.lineno, *(decorator.lineno for decorator in node.decorator_list)}
        spans.append((node.name, starts, node.end_lineno))
    return spans


def broken_links(root: Path) -> list[str]:
    """Return a problem message for every broken code link under `root`."""
    problems: list[str] = []
    cache: dict[Path, list[str]] = {}
    spans_cache: dict[Path, list[tuple[str, set[int], int]]] = {}
    for md in _markdown_files(root):
        rel_md = md.relative_to(root).as_posix()
        fence: tuple[str, int] | None = None
        for md_line, text in enumerate(md.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = text.strip()
            if fence is not None:
                # CommonMark: only a fence of the same char with >= opening length closes it.
                char, length = fence
                if len(stripped) >= length and set(stripped) == {char}:
                    fence = None
                continue
            if open_match := FENCE_OPEN.match(text):
                marker = open_match.group(1)
                # Backtick fence info strings cannot contain backticks (inline code spans do).
                if marker[0] != "`" or "`" not in text[open_match.end():]:
                    fence = (marker[0], len(marker))
                    continue
            for target_rel, plain, parenthesized in FILE_LENGTH.findall(text):
                if target_rel.startswith(("http://", "https://")):
                    continue
                target = (md.parent / target_rel).resolve()
                if not target.is_file():
                    problems.append(f"{rel_md}:{md_line}: {target_rel} -> file not found")
                    continue
                if target not in cache:
                    cache[target] = target.read_text(encoding="utf-8").splitlines()
                actual = len(cache[target])
                stated = int(plain or parenthesized)
                if stated != actual:
                    problems.append(
                        f"{rel_md}:{md_line}: {target_rel} has {actual} lines, not {stated}"
                    )
            for match in LINK.finditer(text):
                label, first_s, last_s, target_rel, start_s, end_s = match.groups()
                if target_rel.startswith(("http://", "https://")):
                    continue
                link = match.group(0)
                start, end = int(start_s), (int(end_s) if end_s else None)
                target = (md.parent / target_rel).resolve()
                if not target.is_file():
                    problems.append(f"{rel_md}:{md_line}: {link} -> file not found")
                    continue
                if target not in cache:
                    cache[target] = target.read_text(encoding="utf-8").splitlines()
                if target not in spans_cache:
                    spans_cache[target] = _definition_spans(cache[target])
                lines = cache[target]
                bad_end = end is not None and (end < start or end > len(lines))
                if start < 1 or start > len(lines) or bad_end:
                    problems.append(
                        f"{rel_md}:{md_line}: {link} -> line {start} out of range "
                        f"(file has {len(lines)} lines)"
                    )
                    continue
                if label is None:
                    first, last = int(first_s), (int(last_s) if last_s else None)
                    if (first, last) != (start, end):
                        problems.append(
                            f"{rel_md}:{md_line}: {link} -> label and target line numbers differ"
                        )
                    continue
                # Strip call args (e.g. `DocumentAPI(check=False)`) and class prefix (`Class.m`).
                name = label.split("(", 1)[0].rsplit(".", 1)[-1]
                defn = _definition_line(lines, start)
                if not name or defn is None or not re.search(rf"\b{re.escape(name)}\b", defn):
                    pointed = lines[start - 1].strip()
                    problems.append(f"{rel_md}:{md_line}: {link} -> line {start} is {pointed!r}")
                    continue
                if end is not None:
                    for span_name, starts, last_line in spans_cache[target]:
                        if span_name == name and start in starts and end != last_line:
                            problems.append(
                                f"{rel_md}:{md_line}: {link} -> `{name}` ends on line "
                                f"{last_line}, not line {end}"
                            )
                            break
    return problems


def main() -> int:
    problems = broken_links(ROOT)
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} broken code link(s) found.")
        return 1
    print("All README code links point at their target.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
