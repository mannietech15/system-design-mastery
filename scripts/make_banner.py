"""Generate assets/banner.svg: a live, animated system built from this repo's chapters.

Usage (from the repo root):   python scripts/make_banner.py [assets/banner.svg]

CSS keyframes only: GitHub shows README images through <img>, which runs CSS animations but
never JavaScript. Every animation loops on one 10-second cycle so the story lines up:
steady traffic, a burst the rate limiter rejects, a server failing its health check while
traffic routes around it, and recovery. Each component is labelled with its chapter number.
Viewers who ask their OS for reduced motion get a still picture.
"""

import base64
import random
import sys
from pathlib import Path

INK, PANEL, CARD, LINE, GRID = "#0B0D10", "#0F1216", "#151A21", "#2A313B", "#1A1F27"
TEXT, MUTED = "#ECE8E1", "#8B919B"
AMBER, CORAL, TEAL = "#FFB224", "#FF5A4E", "#3DD6B5"
MONO = ("ui-monospace, 'SF Mono', SFMono-Regular, Menlo, Consolas, 'DejaVu Sans Mono', "
        "'Liberation Mono', monospace")
CYCLE = 10.0
W, H = 1280, 620

CLIENT_YS = [300, 345, 390, 435, 480]
SERVER_YS = [315, 390, 465]
LB = (400, 390)
CACHE_X0, CACHE_X1 = 690, 800
RING_C, RING_R = (965, 390), 92
SHARDS = [(RING_C[0] + 65, RING_C[1] - 65), (RING_C[0] + 65, RING_C[1] + 65),
          (RING_C[0] - 65, RING_C[1] + 65), (RING_C[0] - 65, RING_C[1] - 65)]
QUEUE = (1100, 290, 110, 80)  # x, y, w, h
WORKER = (1100, 430, 110, 56)
BURST_AT, FAIL_FROM, FAIL_TO = 3.0, 5.3, 8.0
SLOTS = 5

css: list[str] = []
body: list[str] = []
counter = [0]


def pct(t: float) -> str:
    return f"{max(0.0, min(100.0, t / CYCLE * 100)):.3f}%"


def keyframes(frames: list[tuple[float, str]]) -> str:
    counter[0] += 1
    name = f"k{counter[0]}"
    css.append(f"@keyframes {name}{{" + "".join(f"{pct(t)}{{{d}}}" for t, d in frames) + "}")
    return name


def animate(element: str, frames: list[tuple[float, str]], delay: float = 0.0) -> None:
    """Attach looping keyframes to an element. `delay` shifts the loop's start, in seconds."""
    name = keyframes(frames)
    css.append(f".{name}e{{animation:{name} {CYCLE}s linear {delay - CYCLE:.3f}s infinite}}")
    body.append(element.replace("CLASS", f"{name}e"))


def tr(x: float, y: float) -> str:
    return f"transform:translate({x:.1f}px,{y:.1f}px)"


def travel(points: list[tuple[float, float, float]], fill: str,
           end_fill: str | None = None, fade: float = 0.06) -> list[tuple[float, str]]:
    """(time, x, y) waypoints -> keyframes that move, fade in/out, optionally change colour."""
    t0, x0, y0 = points[0]
    frames = [(0, f"{tr(x0, y0)};opacity:0;fill:{fill}"),
              (t0 + fade, f"{tr(x0, y0)};opacity:1;fill:{fill}")]
    for t, x, y in points[1:]:
        colour = end_fill if (end_fill and t == points[-1][0]) else fill
        frames.append((t, f"{tr(x, y)};opacity:1;fill:{colour}"))
    t_end, x_end, y_end = points[-1]
    final = end_fill or fill
    frames += [(t_end + fade, f"{tr(x_end, y_end)};opacity:0;fill:{final}"),
               (CYCLE, f"{tr(x_end, y_end)};opacity:0;fill:{final}")]
    return frames


def packet(points: list[tuple[float, float, float]], fill: str = AMBER,
           end_fill: str | None = None) -> None:
    """A request dot, plus a fainter tail that follows a few hundredths of a second behind."""
    start = points[0][0]
    local = [(t - start, x, y) for t, x, y in points]
    tail = [(t, d.replace("opacity:1", "opacity:.35")) for t, d in travel(local, fill, end_fill)]
    animate('<circle class="CLASS pk" r="4" opacity="0"/>', tail, delay=start + 0.05)
    animate('<circle class="CLASS pk" r="6.5" opacity="0"/>', travel(local, fill, end_fill),
            delay=start)


def flashes(times: list[float], prop: str, off: str, on: str, length: float = 0.35) -> list:
    # Merge overlapping flash windows so CSS @keyframes percentages stay monotonically ordered.
    intervals: list[list[float]] = []
    for t in sorted(times):
        start, end = max(0.0, min(CYCLE, t)), max(0.0, min(CYCLE, t + length))
        if intervals and start <= intervals[-1][1]:
            intervals[-1][1] = max(intervals[-1][1], end)
        else:
            intervals.append([start, end])
    frames = [(0.0, f"{prop}:{off}")]
    for start, end in intervals:
        frames += [(start, f"{prop}:{off}"), (min(start + 0.02, end), f"{prop}:{on}"),
                   (end, f"{prop}:{off}")]
    return frames + [(CYCLE, f"{prop}:{off}")]


# ---------------------------------------------------------------- the traffic schedule
rng = random.Random(7)
slot_hits: dict[int, list[float]] = {i: [] for i in range(SLOTS)}
shard_hits: dict[int, list[float]] = {i: [] for i in range(4)}
queued: list[float] = []
rejected_at: list[float] = []
turn = 0
requests = [(round(0.25 * k, 2), k % 5, False) for k in range(40)]
requests += [(BURST_AT + 0.09 * i, 4, i >= 2) for i in range(5)]  # client 5 bursts; 3 refused
for start, client, refused in sorted(requests):
    y = CLIENT_YS[client]
    at_limiter = start + 0.35
    if refused:
        rejected_at.append(at_limiter)
        packet([(start, 132, y), (at_limiter, 212, y), (at_limiter + 0.45, 170, y + 14)],
               end_fill=CORAL)
        continue
    at_lb = at_limiter + 0.3
    down = FAIL_FROM <= (at_lb % CYCLE) <= FAIL_TO
    healthy = [0, 2] if down else [0, 1, 2]
    server = healthy[turn % len(healthy)]
    turn += 1
    sy = SERVER_YS[server]
    at_server, leave_server = at_lb + 0.35, at_lb + 0.5
    at_cache = leave_server + 0.3
    route = [(start, 132, y), (at_limiter, 215, y), (at_limiter + 0.08, 285, y),
             (at_lb, LB[0] - 30, LB[1]), (at_lb + 0.05, LB[0] + 30, LB[1]),
             (at_server, 500, sy), (leave_server, 620, sy)]
    if rng.random() < 0.55:  # cache hit: the read stops here
        slot = rng.randrange(SLOTS)
        slot_hits[slot].append(at_cache % CYCLE)
        packet(route + [(at_cache, CACHE_X0 + 40, 330 + slot * 30)], end_fill=TEAL)
    else:  # miss: continue to the shard that owns the key
        shard = rng.randrange(4)
        sx, sy2 = SHARDS[shard]
        at_shard = at_cache + 0.55
        shard_hits[shard].append(at_shard % CYCLE)
        packet(route + [(at_cache, CACHE_X0, sy), (at_cache + 0.1, CACHE_X1, sy),
                        (at_shard, sx, sy2)])
    if turn % 3 == 0:  # some requests also enqueue background work
        top = 238
        at_queue = leave_server + 0.9
        queued.append(at_queue % CYCLE)
        packet([(leave_server, 620, sy - 10), (leave_server + 0.15, 660, top),
                (leave_server + 0.75, 1060, top), (at_queue, QUEUE[0] + 55, QUEUE[1] + 40)])
        done = at_queue + 0.9
        packet([(at_queue + 0.5, QUEUE[0] + 55, QUEUE[1] + QUEUE[3]),
                (done, WORKER[0] + 55, WORKER[1] + 28)], end_fill=TEAL)

# ---------------------------------------------------------------- static scene
FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "SchibstedGrotesk.ttf"
font_b64 = base64.b64encode(FONT.read_bytes()).decode("ascii")
base_css = (
    "@font-face{font-family:'Schibsted Grotesk';font-weight:400 900;"
    f"src:url(data:font/ttf;base64,{font_b64}) format('truetype')}}"
    ".title{font-family:'Schibsted Grotesk',system-ui,sans-serif;font-weight:800}"
    f"text{{font-family:{MONO}}}"
    ".pk{opacity:0}"
    f".edge{{stroke:{LINE};stroke-width:2.5;fill:none}}"
    f".flow{{stroke:{AMBER};stroke-width:2;fill:none;stroke-dasharray:3 13;opacity:.45;"
    "animation:flow 1.2s linear infinite}"
    "@keyframes flow{to{stroke-dashoffset:-32}}"
    f".led{{fill:{TEAL};animation:blink 1.3s steps(1) infinite}}"
    ".l1{animation-delay:-.45s}.l2{animation-delay:-.9s}"
    "@keyframes blink{0%{opacity:1}50%{opacity:.3}}"
    ".ring{transform-box:view-box;"
    f"transform-origin:{RING_C[0]}px {RING_C[1]}px;animation:spin 30s linear infinite}}"
    "@keyframes spin{to{transform:rotate(360deg)}}"
    "@media (prefers-reduced-motion:reduce){*{animation:none!important}.pk{display:none}}"
)
scene: list[str] = []
scene.append(f'<rect width="{W}" height="{H}" rx="18" fill="{INK}"/>')
scene.append(f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="17" fill="none" '
             f'stroke="{LINE}" stroke-width="2"/>')
scene.append(f'<text class="title" x="54" y="104" font-size="60" letter-spacing="-1" '
             f'fill="{TEXT}">system-design-mastery</text>')
scene.append(f'<rect x="58" y="124" width="96" height="5" fill="{AMBER}"/>')
scene.append(f'<text x="58" y="166" font-size="23" fill="{TEXT}">'
             'Learn system design by running it.</text>')
# Count the chapter folders rather than typing the number, so a new chapter updates it.
CHAPTERS = sum(1 for p in Path(__file__).resolve().parent.parent.glob("[0-9][0-9]-*") if p.is_dir())
scene.append(f'<text x="58" y="198" font-size="16" fill="{MUTED}">{CHAPTERS} runnable chapters / '
             'standard library only / every number comes from a real run</text>')
scene.append(f'<defs><pattern id="g" width="22" height="22" patternUnits="userSpaceOnUse">'
             f'<circle cx="11" cy="11" r="1.1" fill="{GRID}"/></pattern></defs>')
scene.append(f'<rect x="40" y="222" width="1200" height="372" rx="14" fill="{PANEL}" '
             f'stroke="{LINE}" stroke-width="1.5"/>')
scene.append('<rect x="40" y="222" width="1200" height="372" rx="14" fill="url(#g)"/>')


def title(x: float, number: str, label: str) -> None:
    scene.append(f'<text x="{x}" y="262" font-size="13" letter-spacing="1.5" '
                 f'text-anchor="middle"><tspan fill="{AMBER}">{number}</tspan>'
                 f'<tspan fill="{MUTED}"> {label}</tspan></text>')


title(110, "", "CLIENTS")
title(250, "01", "LIMITER")
title(LB[0], "04", "BALANCER")
title(560, "", "API SERVERS")
title(745, "02", "LRU CACHE")
title(RING_C[0], "03/12", "SHARDS")
title(1155, "06", "QUEUE")

# connectors: a solid base line plus moving dashes on top, so the system looks alive
paths = []
for y in CLIENT_YS:
    paths += [f"M132,{y} L215,{y}", f"M285,{y} L{LB[0] - 32},{LB[1]}"]
for sy in SERVER_YS:
    paths += [f"M{LB[0] + 32},{LB[1]} L500,{sy}", f"M620,{sy} L{CACHE_X0},{sy}"]
for sx, sy in SHARDS:
    paths.append(f"M{CACHE_X1},{RING_C[1]} L{sx},{sy}")
paths += ["M620,305 L660,238 L1060,238 L1155,290", f"M1155,{QUEUE[1] + QUEUE[3]} L1155,430"]
for d in paths:
    scene.append(f'<path class="edge" d="{d}"/>')
for d in paths:
    scene.append(f'<path class="flow" d="{d}"/>')

for y in CLIENT_YS:
    scene.append(f'<rect x="88" y="{y - 15}" width="44" height="30" rx="7" fill="{CARD}" '
                 f'stroke="{TEXT}" stroke-width="2"/>')
    scene.append(f'<rect x="98" y="{y - 6}" width="24" height="3" rx="1.5" fill="{MUTED}"/>')
    scene.append(f'<rect x="98" y="{y + 1}" width="16" height="3" rx="1.5" fill="{MUTED}"/>')

# the rate limiter and its token bucket: tokens drain in the burst and refill after
scene.append(f'<rect x="215" y="282" width="70" height="216" rx="12" fill="{CARD}" '
             f'stroke="{TEXT}" stroke-width="2"/>')
for i in range(6):
    drain = BURST_AT + 0.35 + 0.07 * i
    refill = BURST_AT + 0.8 + 0.25 * (5 - i)
    frames = [(0, f"fill:{AMBER}"), (drain, f"fill:{AMBER}"), (drain + 0.03, f"fill:{LINE}"),
              (refill, f"fill:{LINE}"), (refill + 0.05, f"fill:{AMBER}"),
              (CYCLE, f"fill:{AMBER}")]
    animate(f'<rect class="CLASS" x="232" y="{300 + i * 30}" width="36" height="18" rx="4"/>',
            frames)
animate('<rect class="CLASS" x="215" y="282" width="70" height="216" rx="12" fill="none" '
        'stroke-width="3"/>', flashes(rejected_at, "stroke", "rgba(0,0,0,0)", CORAL, 0.4))

scene.append(f'<polygon points="{LB[0]},{LB[1] - 36} {LB[0] + 36},{LB[1]} {LB[0]},{LB[1] + 36} '
             f'{LB[0] - 36},{LB[1]}" fill="{CARD}" stroke="{TEXT}" stroke-width="2.5"/>')
scene.append(f'<circle cx="{LB[0]}" cy="{LB[1]}" r="6" fill="{AMBER}"/>')

for i, sy in enumerate(SERVER_YS):
    # api-2's parts go in `body` so they're drawn after its animated border, not under it.
    layer = body if i == 1 else scene
    if i == 1:
        animate(f'<rect class="CLASS" x="500" y="{sy - 28}" width="120" height="56" rx="9" '
                f'fill="{CARD}" stroke-width="2.5"/>',
                [(0, f"stroke:{TEXT}"), (FAIL_FROM, f"stroke:{TEXT}"),
                 (FAIL_FROM + 0.1, f"stroke:{CORAL}"), (FAIL_TO, f"stroke:{CORAL}"),
                 (FAIL_TO + 0.1, f"stroke:{TEXT}"), (CYCLE, f"stroke:{TEXT}")])
    else:
        scene.append(f'<rect x="500" y="{sy - 28}" width="120" height="56" rx="9" '
                     f'fill="{CARD}" stroke="{TEXT}" stroke-width="2.5"/>')
    layer.append(f'<text x="516" y="{sy - 4}" font-size="14" fill="{TEXT}">api-{i + 1}</text>')
    for j in range(3):
        layer.append(f'<circle class="led l{j}" cx="{520 + j * 13}" cy="{sy + 12}" r="3.6"/>')
    for k in range(3):
        layer.append(f'<rect x="586" y="{sy - 14 + k * 10}" width="20" height="5" rx="2" '
                     f'fill="{LINE}"/>')
down_frames = [(0, "opacity:0"), (FAIL_FROM, "opacity:0"), (FAIL_FROM + 0.1, "opacity:1"),
               (FAIL_TO, "opacity:1"), (FAIL_TO + 0.1, "opacity:0"), (CYCLE, "opacity:0")]
mid = SERVER_YS[1]
animate(f'<g class="CLASS" opacity="0"><rect x="494" y="{mid - 34}" width="132" height="68" '
        f'rx="12" fill="none" stroke="{CORAL}" stroke-width="2" stroke-dasharray="6 5"/>'
        f'<rect x="512" y="{mid + 5}" width="50" height="14" fill="{CARD}"/>'
        + "".join(f'<circle cx="{520 + j * 13}" cy="{mid + 12}" r="3.6" fill="{CORAL}"/>'
                  for j in range(3))
        + f'<rect x="580" y="{mid - 18}" width="34" height="34" fill="{CARD}"/>'
        f'<text x="597" y="{mid + 5}" font-size="13" fill="{CORAL}" text-anchor="middle">down'
        '</text></g>', down_frames)
animate(f'<path class="CLASS" d="M{LB[0] + 32},{LB[1]} L500,{mid}" '
        f'stroke="{CORAL}" stroke-width="3" stroke-dasharray="6 5" opacity="0"/>', down_frames)

scene.append(f'<rect x="{CACHE_X0}" y="300" width="{CACHE_X1 - CACHE_X0}" height="180" rx="12" '
             f'fill="{CARD}" stroke="{TEXT}" stroke-width="2"/>')
for i in range(SLOTS):
    animate(f'<rect class="CLASS" x="{CACHE_X0 + 16}" y="{320 + i * 30}" '
            f'width="{CACHE_X1 - CACHE_X0 - 32}" height="20" rx="5"/>',
            flashes(slot_hits[i], "fill", LINE, TEAL, 0.4))

scene.append(f'<circle cx="{RING_C[0]}" cy="{RING_C[1]}" r="{RING_R}" fill="none" '
             f'stroke="{LINE}" stroke-width="2.5"/>')
ticks = "".join(f'<circle cx="{RING_C[0]}" cy="{RING_C[1] - RING_R - 12}" r="2.2" '
                f'fill="{MUTED}" transform="rotate({a} {RING_C[0]} {RING_C[1]})"/>'
                for a in range(0, 360, 20))
scene.append(f'<g class="ring">{ticks}</g>')
for i, (sx, sy) in enumerate(SHARDS):
    animate(f'<circle class="CLASS" cx="{sx}" cy="{sy}" r="17" fill="{CARD}" '
            'stroke-width="3"/>', flashes(shard_hits[i], "stroke", TEXT, AMBER, 0.45))
    body.append(f'<text x="{sx}" y="{sy + 5}" font-size="13" fill="{TEXT}" '
                f'text-anchor="middle">s{i + 1}</text>')

qx, qy, qw, qh = QUEUE
scene.append(f'<rect x="{qx}" y="{qy}" width="{qw}" height="{qh}" rx="10" fill="{CARD}" '
             f'stroke="{TEXT}" stroke-width="2"/>')
for i in range(4):
    animate(f'<rect class="CLASS" x="{qx + 14 + i * 22}" y="{qy + 26}" width="16" height="28" '
            'rx="3"/>', flashes([t + 0.05 * i for t in queued], "fill", LINE, AMBER, 0.6))
wx, wy, ww, wh = WORKER
scene.append(f'<rect x="{wx}" y="{wy}" width="{ww}" height="{wh}" rx="10" fill="{CARD}" '
             f'stroke="{TEXT}" stroke-width="2"/>')
scene.append(f'<text x="{wx + ww / 2}" y="{wy + 33}" font-size="14" fill="{TEXT}" '
             'text-anchor="middle">worker</text>')

# the event log narrates what is on screen right now
events = [(0.0, BURST_AT, "steady traffic: tokens to spare, round robin, cache absorbs reads"),
          (BURST_AT, FAIL_FROM, "burst from one client: token bucket empty, 3 requests get 429"),
          (FAIL_FROM, FAIL_TO, "api-2 failed its health check: traffic routes around it"),
          (FAIL_TO, CYCLE, "api-2 healthy again; cache misses go to the shard that owns the key")]
for start, end, text in events:
    if start == 0.0:
        frames = [(0, "opacity:1"), (end - 0.15, "opacity:1"), (end, "opacity:0"),
                  (CYCLE - 0.15, "opacity:0"), (CYCLE, "opacity:1")]
    else:
        frames = [(0, "opacity:0"), (start, "opacity:0"), (start + 0.15, "opacity:1"),
                  (end - 0.15, "opacity:1"), (end, "opacity:0"), (CYCLE, "opacity:0")]
    animate(f'<text class="CLASS" x="64" y="576" font-size="15" opacity="0">'
            f'<tspan fill="{AMBER}">$ </tspan><tspan fill="{TEXT}">{text}</tspan></text>',
            frames)

svg = ['<svg xmlns="http://www.w3.org/2000/svg" '
       f'viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
       'aria-label="system-design-mastery: learn system design by running it. An animated '
       'system built from the chapters: clients, a rate limiter, a load balancer, API servers, '
       'an LRU cache, a sharded hash ring, and a queue with a worker.">',
       "<title>system-design-mastery</title>",
       "<style>" + base_css + "".join(css) + "</style>"]
svg += scene + body + ["</svg>"]
OUT = Path(__file__).resolve().parent.parent / "assets" / "banner.svg"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["-h"], ["--help"]):
        print((__doc__ or "").strip())
        return 0
    if len(args) > 1 or (len(args) == 1 and args[0].startswith("-")):
        print("usage: python scripts/make_banner.py [assets/banner.svg]", file=sys.stderr)
        return 2
    dest = Path(args[0]) if args else OUT
    dest.write_text("\n".join(svg) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {dest}: {len(requests)} requests, {len(rejected_at)} rejected, "
          f"{len(queued)} queued")
    return 0


if __name__ == "__main__":
    sys.exit(main())
