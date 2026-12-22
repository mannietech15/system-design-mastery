"""Fail if a "Predict, then run" answer in any README differs from a real run.

Every chapter and design README has experiments like "change LIMIT to 20: what happens?",
with the answer hidden in a <details> block. Each answer quotes output lines from a real run of
the changed demo. This script makes that change in memory (no file is written), runs the demo
and checks that every quoted line appears in its output, so the answers can never drift.

Usage (from the repo root):   python scripts/check_predictions.py

The marker, inside the answer, followed by a ```text block of lines to find:

    <!-- predict: LIMIT_PER_SECOND = 10 => LIMIT_PER_SECOND = 20 -->
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FOLDER = re.compile(r"^\d{2}-[a-z0-9-]+$")
PREDICT_MARKER = "<!-- predict:"
# Keep the marker on one line so a malformed marker cannot consume the next one.
EXPERIMENT = re.compile(r"<!-- predict: ([^\n]+?) => ([^\n]+?) -->\s*```text\n(.*?)```", re.DOTALL)
# Run the changed source as if it were demo.py itself, so its imports and paths still work.
# sys.argv becomes [path to demo.py], exactly as with `python demo.py`, so a demo that parses
# its own arguments (such as --seed) doesn't mistake that path for an unknown argument.
RUNNER = ("import sys; sys.argv = sys.argv[1:]; sys.path.insert(0, '.'); "
          "source = sys.stdin.read(); "
          "exec(compile(source, 'demo.py', 'exec'), "
          "{'__name__': '__main__', '__file__': sys.argv[0]})")


def run_changed_demo(folder: Path, old: str, new: str) -> str:
    source = (folder / "demo.py").read_text(encoding="utf-8")
    if source.count(old) != 1:
        raise ValueError(f"expected {old!r} exactly once in demo.py, found {source.count(old)}")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-c", RUNNER, str(folder / "demo.py")], cwd=folder,
        input=source.replace(old, new), capture_output=True, text=True, encoding="utf-8",
        env=env, timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"the changed demo exited with code {result.returncode}:\n"
                           f"{result.stderr}")
    return result.stdout


def check_folder(folder: Path) -> tuple[int, list[str]]:
    """(experiments found, problems) for one chapter or design."""
    readme = folder / "README.md"
    text = readme.read_text(encoding="utf-8")
    experiments = EXPERIMENT.findall(text)
    markers = text.count(PREDICT_MARKER)
    problems = []
    name = folder.relative_to(REPO_ROOT).as_posix()
    readme_name = f"{name}/README.md"
    if markers != len(experiments):
        problems.append(f"{readme_name}: found {markers} prediction marker(s), but only "
                        f"{len(experiments)} matched a marker followed by a text block")
    for old, new, expected in experiments:
        if not expected.strip():
            problems.append(f"{readme_name}: {new}: the prediction answer has no non-blank lines")
            continue
        try:
            output = {line.strip() for line in run_changed_demo(folder, old, new).splitlines()}
        except (ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            problems.append(f"{name}: {new}: {error}")
            continue
        for line in expected.strip("\n").splitlines():
            # Answers may quote lines from anywhere in the output, so compare stripped lines.
            if line.strip() and line.strip() not in output:
                problems.append(f"{name}: {new}: this line is not in the real output:\n"
                                f"    {line.strip()}")
    return len(experiments), problems


def main() -> int:
    folders = [
        path for base in (REPO_ROOT, REPO_ROOT / "designs") if base.is_dir()
        for path in sorted(base.iterdir()) if path.is_dir() and FOLDER.match(path.name)
    ]
    workers = min(4, max(1, (os.cpu_count() or 1) // 2))
    total, problems = 0, []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(check_folder, folders))
    for folder, (count, folder_problems) in zip(folders, results):
        total += count
        status = "FAIL" if folder_problems else ("ok  " if count else "none")
        print(f"{status}  {folder.relative_to(REPO_ROOT).as_posix()} ({count})")
        problems.extend(folder_problems)
    for problem in problems:
        print("\n" + problem)
    print(f"\n{total} experiment(s) checked, {len(problems)} problem(s).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
