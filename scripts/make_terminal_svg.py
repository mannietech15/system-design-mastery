"""Turn each chapter's real `python demo.py` output into an animated terminal SVG.

    python scripts/make_terminal_svg.py           write assets/demos/NN-chapter.svg for all
                                                  (and assets/demos/designs/NN-design.svg)
    python scripts/make_terminal_svg.py --check   fail if any SVG is out of date (used by CI)

The SVG shows a terminal window where the command is typed, then the output appears line by
line, holds, and loops. It's built from a real run every time, so it can never show output
the code didn't produce. CSS animation only (GitHub shows README images through <img>, which
runs CSS but not JavaScript), and still for viewers who ask for reduced motion.
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "assets" / "demos"
INK, BAR, LINE = "#0B0D10", "#151A21", "#2A313B"
TEXT, MUTED, AMBER = "#ECE8E1", "#8B919B", "#FFB224"
FONT = "ui-monospace, 'SF Mono', SFMono-Regular, Menlo, Consolas, 'DejaVu Sans Mono', monospace"
SIZE, LINE_HEIGHT, CHAR_WIDTH = 13, 18, 7.9
TYPE_SECONDS, LINE_SECONDS, HOLD_SECONDS = 1.2, 0.12, 5.0


def demo_output(chapter: Path) -> list[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run([sys.executable, "demo.py"], cwd=chapter, capture_output=True,
                            text=True, encoding="utf-8", env=env, timeout=120, check=True)
    return result.stdout.rstrip("\n").split("\n")


def render(lines: list[str]) -> str:
    width = int(max(len(line) for line in lines + ["$ python demo.py"]) * CHAR_WIDTH + 48)
    height = 40 + 22 + LINE_HEIGHT * (len(lines) + 1) + 16
    cycle = TYPE_SECONDS + LINE_SECONDS * len(lines) + HOLD_SECONDS

    def pct(t: float) -> str:
        return f"{t / cycle * 100:.2f}%"

    css = [f"text{{font-family:{FONT};font-size:{SIZE}px;white-space:pre}}",
           ".l{opacity:0}",
           "@media (prefers-reduced-motion:reduce){*{animation:none!important}.l{opacity:1}"
           ".t{display:none}}"]
    body = []
    command = "$ python demo.py"
    # The command "types" itself: a block the colour of the background covers it and slides
    # right one character at a time. (transform works everywhere; animating width doesn't.)
    typed = f"{len(command) * CHAR_WIDTH:.0f}px"
    css.append(f"@keyframes type{{0%{{transform:translateX(0)}}"
               f"{pct(TYPE_SECONDS)},100%{{transform:translateX({typed})}}}}")
    css.append(f".t{{animation:type {cycle:.2f}s steps({len(command)}) infinite}}")
    body.append(f'<text x="24" y="58" fill="{AMBER}">{command}</text>')
    body.append(f'<rect class="t" x="23" y="44" width="{typed}" height="20" fill="{INK}"/>')
    in_result = False
    for index, line in enumerate(lines):
        in_result = in_result or line.startswith("RESULT")  # the conclusion, and what follows
        start = TYPE_SECONDS + LINE_SECONDS * index
        css.append(f"@keyframes a{index}{{0%,{pct(start)}{{opacity:0}}"
                   f"{pct(start + 0.05)},{pct(cycle - 0.3)}{{opacity:1}}100%{{opacity:0}}}}")
        css.append(f".a{index}{{animation:a{index} {cycle:.2f}s linear infinite}}")
        colour = AMBER if in_result else TEXT
        y = 58 + LINE_HEIGHT * (index + 1)
        body.append(f'<text class="l a{index}" x="24" y="{y}" fill="{colour}">'
                    f"{html.escape(line)}</text>")
    frame = [f'<rect width="{width}" height="{height}" rx="10" fill="{INK}" stroke="{LINE}" '
             'stroke-width="1.5"/>',
             f'<path d="M0,10 a10,10 0 0 1 10,-10 h{width - 20} a10,10 0 0 1 10,10 v18 '
             f'h-{width} z" fill="{BAR}"/>',
             f'<circle cx="18" cy="14" r="5" fill="#FF5A4E"/>'
             f'<circle cx="36" cy="14" r="5" fill="{AMBER}"/>'
             f'<circle cx="54" cy="14" r="5" fill="#3DD6B5"/>',
             f'<text x="{width / 2}" y="18" fill="{MUTED}" text-anchor="middle" '
             f'font-size="12">python demo.py</text>']
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}" role="img" aria-label="Terminal running '
            f'python demo.py">\n<style>{"".join(css)}</style>\n' + "\n".join(frame + body)
            + "\n</svg>\n")


def render_chapter(chapter: Path) -> tuple[str | None, str | None]:
    try:
        return render(demo_output(chapter)), None
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, RuntimeError) as exc:
        return None, f"{chapter.relative_to(REPO).as_posix()}: demo failed: {exc}"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["-h"], ["--help"]):
        print((__doc__ or "").strip())
        return 0
    if args not in ([], ["--check"]):
        print("usage: python scripts/make_terminal_svg.py [--check]", file=sys.stderr)
        return 2
    check = args == ["--check"]
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    failed = []
    # Chapters at the top level, then the end-to-end designs, which record the same way.
    folders = [p for base in (REPO, REPO / "designs") if base.is_dir()
               for p in sorted(base.iterdir()) if p.is_dir() and re.match(r"^\d{2}-", p.name)]
    # Leave room for other work so the demos don't compete for their 120-second timeout.
    workers = min(4, max(1, (os.cpu_count() or 1) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # map yields results in chapter order even if a later demo finishes first.
        for chapter, (svg, error) in zip(folders, pool.map(render_chapter, folders)):
            if error is not None or svg is None:
                failed.append(error or f"{chapter.relative_to(REPO).as_posix()}: demo failed")
                continue
            target = OUT / f"{chapter.relative_to(REPO).as_posix()}.svg"
            target.parent.mkdir(parents=True, exist_ok=True)
            if check:
                if not target.exists() or target.read_text(encoding="utf-8") != svg:
                    stale.append(target.relative_to(OUT).as_posix())
            else:
                target.write_text(svg, encoding="utf-8")
                print(f"wrote {target.relative_to(REPO)}")
    for message in failed:
        print(message, file=sys.stderr)
    if stale:
        print("out of date (run python scripts/make_terminal_svg.py):", ", ".join(stale))
    if failed or stale:
        return 1
    if check:
        print("all terminal SVGs match a real run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
