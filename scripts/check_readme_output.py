"""Fail if any chapter (or design) README shows demo output that differs from a real run.

Every README shows the output of its chapter's demo. If someone changes the code and forgets to
update the README, the two drift apart. CI runs this script so that can't happen silently.

Usage (from the repo root):   python scripts/check_readme_output.py

Each chapter README marks its demo output like this:

    <!-- demo-output:start -->
    ```text
    ...exact output of `python demo.py`...
    ```
    <!-- demo-output:end -->
"""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CHAPTER_PATTERN = re.compile(r"^\d{2}-[a-z0-9-]+$")
BLOCK_PATTERN = re.compile(
    r"<!-- demo-output:start -->\s*```[a-z]*\n(.*?)```\s*<!-- demo-output:end -->", re.DOTALL
)


def normalise(text: str) -> list[str]:
    # Ignore trailing spaces and blank lines at the end. They are invisible in a README and
    # differ between editors, so they would cause false failures.
    return [line.rstrip() for line in text.strip("\n").splitlines()]


def run_demo(chapter: Path) -> str:
    # sys.executable: use the same Python that runs this script ("python" vs "python3" differs
    # between operating systems). UTF-8 so Windows consoles don't change how text is decoded.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "demo.py"], cwd=chapter, capture_output=True, text=True,
        encoding="utf-8", env=env, timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"demo.py exited with code {result.returncode}:\n{result.stderr}")
    return result.stdout


def check_chapter(chapter: Path) -> list[str]:
    """Return a list of problems for one chapter (empty list = OK)."""
    readme = chapter / "README.md"
    if not (chapter / "demo.py").exists() or not readme.exists():
        return [f"{chapter.name}: missing demo.py or README.md"]
    blocks = BLOCK_PATTERN.findall(readme.read_text(encoding="utf-8"))
    if len(blocks) != 1:
        return [f"{chapter.name}: expected 1 demo-output block in README, found {len(blocks)}"]
    try:
        actual = normalise(run_demo(chapter))
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return [f"{chapter.name}: demo failed: {exc}"]

    expected = normalise(blocks[0])
    if expected == actual:
        return []
    diff = difflib.unified_diff(expected, actual, "README.md", "python demo.py", lineterm="")
    return [f"{chapter.name}: README output differs from a real run:\n" + "\n".join(diff)]


def main() -> int:
    # The chapters, then the end-to-end designs in designs/, which follow the same rule.
    chapters = [
        path for base in (REPO_ROOT, REPO_ROOT / "designs") if base.is_dir()
        for path in sorted(base.iterdir()) if path.is_dir() and CHAPTER_PATTERN.match(path.name)
    ]
    problems: list[str] = []
    # Leave room for other work so the demos don't compete for their 60-second timeout.
    workers = min(4, max(1, (os.cpu_count() or 1) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # map yields results in chapter order even if a later demo finishes first.
        for chapter, chapter_problems in zip(chapters, pool.map(check_chapter, chapters)):
            name = chapter.relative_to(REPO_ROOT).as_posix()
            print(f"{'FAIL' if chapter_problems else 'ok  '}  {name}")
            problems.extend(chapter_problems)
    for problem in problems:
        print("\n" + problem)
    print(f"\n{len(chapters)} chapter(s) and design(s) checked, {len(problems)} problem(s).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
