"""Generate assets/banner.svg: an animated request pipeline.

Usage (from the repo root):   python scripts/make_banner.py assets/banner.svg

The animation uses CSS keyframes only. GitHub shows README images through <img>, which runs CSS
animations but never JavaScript. Every animation loops on the same 8-second cycle, so the story
lines up: steady traffic, the middle server failing its health check, then a burst that the rate
limiter rejects. Viewers who ask their OS for reduced motion get a still diagram.
"""
import math
import sys

INK, PANEL, LINE, GRID = "#0B0D10", "#12151A", "#262B33", "#1A1E25"
TEXT, MUTED = "#ECE8E1", "#8B919B"
AMBER, CORAL, TEAL = "#FFB224", "#FF5A4E", "#3DD6B5"
MONO = ("ui-monospace, 'SF Mono', SFMono-Regular, Menlo, Consolas, 'DejaVu Sans Mono', "
        "'Liberation Mono', monospace")
CYCLE = 8.0
W, H = 1280, 440

CLIENT_X, LIMIT_X, LB_X, SERVER_X = 690, 784, 878, 1000
ROWS = [130, 220, 310]
RING_C, RING_R = (1168, 220), 72
ring_targets = []
for deg in (-35, 0, 35):
    a = math.radians(deg)
    ring_targets.append((round(RING_C[0] - RING_R * math.cos(a), 1),
                         round(RING_C[1] + RING_R * math.sin(a), 1)))
FAIL_START, FAIL_END = 3.4, 5.6  # middle server is down in this part of the cycle

css: list[str] = []
body: list[str] = []


def pct(t: float) -> str:
    return f"{max(0.0, min(100.0, t / CYCLE * 100)):.3f}%"


def keyframes(name: str, frames: list[tuple[float, str]]) -> None:
    lines = [f"@keyframes {name}{{"]
    for t, decl in frames:
        lines.append(f"{pct(t)}{{{decl}}}")
    lines.append("}")
    css.append("".join(lines))


def tr(x: float, y: float, scale: float | None = None) -> str:
    s = f" scale({scale})" if scale is not None else ""
    return f"transform:translate({x}px,{y}px){s}"


# ---- schedule: steady traffic every 0.5 s, plus a burst from the bottom client ----
packets = [(k * 0.5, k % 3, False) for k in range(16)]
burst_start = 6.05
packets += [(burst_start + i * 0.12, 2, i > 0) for i in range(4)]  # first passes, rest rejected
packets.sort()

rr = 0
reject_times: list[float] = []
for idx, (start, client, rejected) in enumerate(packets):
    y = ROWS[client]
    name = f"p{idx}"
    if rejected:
        hit = start + 0.4
        reject_times.append(hit % CYCLE)
        keyframes(name, [
            (0, f"{tr(705, y)};opacity:0;fill:{AMBER}"),
            (0.08, f"{tr(712, y)};opacity:1;fill:{AMBER}"),
            (0.4, f"{tr(772, y)};opacity:1;fill:{CORAL}"),
            (0.85, f"{tr(742, y + 10)};opacity:0;fill:{CORAL}"),
            (CYCLE, f"{tr(742, y + 10)};opacity:0;fill:{CORAL}"),
        ])
    else:
        arrive_server = (start + 1.35) % CYCLE
        down = FAIL_START - 0.1 <= arrive_server <= FAIL_END + 0.1
        healthy = [0, 2] if down else [0, 1, 2]
        server = healthy[rr % len(healthy)]
        rr += 1
        sy = ROWS[server]
        tx, ty = ring_targets[server]
        keyframes(name, [
            (0, f"{tr(705, y)};opacity:0"),
            (0.08, f"{tr(712, y)};opacity:1"),
            (0.45, f"{tr(LIMIT_X, y)};opacity:1"),
            (0.9, f"{tr(LB_X, 220)};opacity:1"),
            (1.35, f"{tr(970, sy)};opacity:1"),
            (1.6, f"{tr(1030, sy)};opacity:1"),
            (2.0, f"{tr(tx, ty)};opacity:1"),
            (2.06, f"{tr(tx, ty)};opacity:0"),
            (CYCLE, f"{tr(tx, ty)};opacity:0"),
        ])
        keyframes(f"r{idx}", [
            (0, f"{tr(tx, ty, 0.2)};opacity:0"),
            (2.0, f"{tr(tx, ty, 0.2)};opacity:0"),
            (2.02, f"{tr(tx, ty, 0.3)};opacity:.9"),
            (2.7, f"{tr(tx, ty, 1.5)};opacity:0"),
            (CYCLE, f"{tr(tx, ty, 1.5)};opacity:0"),
        ])
        delay = start - CYCLE
        css.append(f".r{idx}{{animation:r{idx} {CYCLE}s linear {delay:.3f}s infinite}}")
        body.append(f'<circle class="ripple r{idx}" r="14"/>')
    delay = start - CYCLE
    css.append(f".{name}{{animation:{name} {CYCLE}s linear {delay:.3f}s infinite}}")
    body.append(f'<circle class="pkt {name}" r="5"/>')

# ---- limiter flashes coral on each rejection ----
frames = [(0, f"stroke:{LINE}")]
for r in sorted(reject_times):
    frames += [(r - 0.01, f"stroke:{LINE}"), (r, f"stroke:{CORAL}"), (r + 0.25, f"stroke:{LINE}")]
frames.append((CYCLE, f"stroke:{LINE}"))
keyframes("limit", frames)

# ---- middle server health ----
def health(prop: str, ok: str, bad: str) -> list[tuple[float, str]]:
    return [(0, f"{prop}:{ok}"), (FAIL_START, f"{prop}:{ok}"), (FAIL_START + 0.15, f"{prop}:{bad}"),
            (FAIL_END, f"{prop}:{bad}"), (FAIL_END + 0.15, f"{prop}:{ok}"), (CYCLE, f"{prop}:{ok}")]

keyframes("srvstroke", health("stroke", LINE, CORAL))
keyframes("ledfill", health("fill", TEAL, CORAL))
keyframes("downshow", health("opacity", "0", "1"))
keyframes("edgefail", health("stroke", LINE, CORAL))

# ---- ticker ----
chapters = ["rate limiter", "lru cache", "consistent hashing", "load balancer", "url shortener",
            "message queue", "circuit breaker", "bloom filter", "distributed lock",
            "leader election", "write-ahead log", "sharding", "idempotency", "event sourcing",
            "gossip", "geohashing", "merkle trees", "raft"]
ticker = "".join(f"{c}   /   " for c in chapters)
CH = 9.0  # px per char at 15px mono, enforced with textLength
tick_w = len(ticker) * CH
speed = 45.0
css.append("@keyframes tick{from{transform:translateX(0)}"
           f"to{{transform:translateX(-{tick_w}px)}}}}")
css.append(f".ticker{{animation:tick {tick_w / speed:.2f}s linear infinite}}")

base_css = f"""
text{{font-family:{MONO}}}
.pkt{{fill:{AMBER};opacity:0}}
.ripple{{fill:none;stroke:{AMBER};stroke-width:2;opacity:0}}
.edge{{stroke:{LINE};stroke-width:2;fill:none}}
.box{{fill:{PANEL};stroke:{LINE};stroke-width:2}}
.limiter{{animation:limit {CYCLE}s linear infinite}}
.srv1{{animation:srvstroke {CYCLE}s linear infinite}}
.led{{fill:{TEAL};animation:blink 1.3s steps(1) infinite}}
.led.l1{{animation-delay:-.4s}} .led.l2{{animation-delay:-.9s}}
.srv1led{{animation:blink 1.3s steps(1) infinite,ledfill {CYCLE}s linear infinite}}
.down{{opacity:0;animation:downshow {CYCLE}s linear infinite}}
.edge1{{animation:edgefail {CYCLE}s linear infinite}}
@keyframes blink{{0%{{opacity:1}}50%{{opacity:.35}}}}
.cursor{{animation:cur 1.1s steps(1) infinite}}
@keyframes cur{{0%{{opacity:1}}50%{{opacity:0}}}}
.ring{{transform-box:view-box;transform-origin:{RING_C[0]}px {RING_C[1]}px;
animation:spin 24s linear infinite}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}.pkt,.ripple{{display:none}}}}
"""

out = []
out.append('<svg xmlns="http://www.w3.org/2000/svg" '
           f'viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           'role="img" aria-label="system-design-mastery: learn system design by running it. '
           'Animated diagram of requests flowing from clients through a rate limiter and load '
           'balancer to servers and a consistent-hash ring.">')
out.append("<title>system-design-mastery</title>")
out.append("<style>" + base_css + "\n".join(css) + "</style>")
out.append(f'<defs><pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">'
           f'<circle cx="12" cy="12" r="1.2" fill="{GRID}"/></pattern>'
           '<clipPath id="tickclip"><rect x="56" y="338" width="548" height="32"/>'
           '</clipPath></defs>')
out.append(f'<rect width="{W}" height="{H}" rx="16" fill="{INK}"/>')
out.append(f'<rect x="632" y="24" width="624" height="392" rx="12" fill="url(#grid)"/>')
out.append(f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="15" fill="none" '
           f'stroke="{LINE}" stroke-width="2"/>')

# left column
out.append(f'<rect x="56" y="56" width="210" height="36" rx="18" fill="{PANEL}" '
           f'stroke="{LINE}" stroke-width="1.5"/>')
out.append(f'<text x="76" y="80" font-size="16" fill="{AMBER}">$ python demo.py</text>')
out.append(f'<rect class="cursor" x="236" y="66" width="9" height="17" fill="{AMBER}"/>')
out.append(f'<text x="56" y="170" font-size="42" font-weight="700" fill="{TEXT}" textLength="530" '
           'lengthAdjust="spacingAndGlyphs">system-design-mastery</text>')
out.append(f'<rect x="56" y="190" width="72" height="4" fill="{AMBER}"/>')
out.append(f'<text x="56" y="240" font-size="21" fill="{TEXT}">'
           'Learn system design by running it.</text>')
out.append(f'<text x="56" y="272" font-size="17" fill="{MUTED}">'
           'Python standard library. ~150 lines a chapter.</text>')
out.append(f'<text x="56" y="326" font-size="13" fill="{AMBER}" letter-spacing="2">CHAPTERS</text>')
out.append('<g clip-path="url(#tickclip)"><g class="ticker">')
for copy in range(2):
    out.append(f'<text x="{56 + copy * tick_w}" y="360" font-size="15" fill="{MUTED}" '
               f'textLength="{tick_w}" lengthAdjust="spacing" xml:space="preserve">{ticker}</text>')
out.append("</g></g>")

# edges
for i, y in enumerate(ROWS):
    out.append(f'<line class="edge" x1="705" y1="{y}" x2="{LIMIT_X - 8}" y2="{y}"/>')
    out.append(f'<line class="edge" x1="{LIMIT_X + 8}" y1="{y}" x2="{LB_X - 12}" y2="220"/>')
    cls = "edge edge1" if i == 1 else "edge"
    out.append(f'<line class="{cls}" x1="{LB_X + 12}" y1="220" x2="970" y2="{y}"/>')
    tx, ty = ring_targets[i]
    out.append(f'<line class="edge" x1="1030" y1="{y}" x2="{tx}" y2="{ty}"/>')

# ring
out.append(f'<circle cx="{RING_C[0]}" cy="{RING_C[1]}" r="{RING_R}" fill="none" stroke="{LINE}" '
           'stroke-width="2" stroke-dasharray="3 7"/>')
out.append('<g class="ring">')
for k in range(12):
    a = math.radians(k * 30)
    x = RING_C[0] + RING_R * math.cos(a)
    y = RING_C[1] + RING_R * math.sin(a)
    if k % 3 == 0:
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8" fill="{PANEL}" '
                   f'stroke="{TEXT}" stroke-width="2"/>')
    else:
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{MUTED}"/>')
out.append("</g>")

# packets and ripples go under the boxes so they "enter" components
out.extend(body)

# clients
for y in ROWS:
    out.append(f'<rect x="{CLIENT_X - 15}" y="{y - 15}" width="30" height="30" rx="7" '
               f'fill="{PANEL}" '
               f'stroke="{MUTED}" stroke-width="2"/>')
# limiter
out.append(f'<rect class="box limiter" x="{LIMIT_X - 8}" y="104" width="16" height="232" rx="8"/>')
for y in ROWS:
    out.append(f'<rect x="{LIMIT_X - 3}" y="{y - 6}" width="6" height="12" rx="2" fill="{INK}"/>')
# load balancer
out.append(f'<polygon class="box" points="{LB_X},196 {LB_X + 24},220 {LB_X},244 {LB_X - 24},220" '
           f'style="stroke:{TEXT}"/>')
# servers
for i, y in enumerate(ROWS):
    cls = "box srv1" if i == 1 else "box"
    out.append(f'<rect class="{cls}" x="970" y="{y - 20}" width="60" height="40" rx="7"/>')
    for j in range(3):
        led_cls = "led srv1led" if i == 1 else "led"
        out.append(f'<circle class="{led_cls} l{j}" cx="{984 + j * 11}" cy="{y}" r="3.2"/>')
    out.append(f'<rect x="1018" y="{y - 8}" width="4" height="16" rx="1" fill="{LINE}"/>')
out.append(f'<g class="down" stroke="{CORAL}" stroke-width="2.5" stroke-linecap="round">'
           '<line x1="1036" y1="196" x2="1048" y2="208"/>'
           '<line x1="1048" y1="196" x2="1036" y2="208"/></g>')
out.append(f'<text class="down" x="1000" y="189" font-size="13" fill="{CORAL}" '
           'text-anchor="middle">health check failed</text>')

# labels
for x, label in [(CLIENT_X, "clients"), (LIMIT_X, "limiter"), (LB_X, "balancer"),
                 (SERVER_X, "servers"), (RING_C[0], "hash ring")]:
    out.append(f'<text x="{x}" y="384" font-size="14" fill="{MUTED}" '
               f'text-anchor="middle">{label}</text>')
out.append("</svg>")

open(sys.argv[1], "w", encoding="utf-8").write("\n".join(out) + "\n")
print(f"wrote {sys.argv[1]}: {len(packets)} packets, {len(reject_times)} rejections")
