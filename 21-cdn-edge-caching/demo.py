"""Demo: a CDN in front of one origin: load, latency, ETags, stale-while-revalidate, cache keys.

SIMULATION: 5 edge caches and 1 origin in memory. Requests, pages and update times come from a
seeded generator. Latency uses two stated assumptions, not measurements: a user is 20 ms
(round trip) from the nearest edge, and an edge is 150 ms from the origin. Output is the same
on every run.
"""

from __future__ import annotations

import random
from functools import lru_cache

from cdn import Edge, Origin, normalized_key, raw_key

EDGES, PAGES, REQUESTS, MINUTES = 5, 200, 50_000, 10
USER_TO_EDGE_MS, EDGE_TO_ORIGIN_MS = 20, 150
BODY_BYTES = 50_000
MAX_AGE, SWR = 60, 30  # seconds: Cache-Control max-age and stale-while-revalidate


@lru_cache(maxsize=None)  # several runs replay the same traffic; generate it once
def traffic(tracking: bool) -> list[tuple[float, int, str]]:
    """(time, edge, url). Page k is requested with weight 1/k; some links carry tracking."""
    rng = random.Random(5)
    weights = [1 / k for k in range(1, PAGES + 1)]
    pages = rng.choices(range(1, PAGES + 1), weights=weights, k=REQUESTS)
    out = []
    for page in pages:
        query = [f"lang={rng.choice(['en', 'fr'])}", f"page={page % 3}"]
        if tracking:
            rng.shuffle(query)  # different sites link with parameters in a different order
            if rng.random() < 0.5:
                query.append(f"utm_source=site{rng.randrange(50)}")
        url = f"https://shop.example/product/{page}?{'&'.join(query)}"
        out.append((rng.uniform(0, MINUTES * 60), rng.randrange(EDGES), url))
    return sorted(out)


def page_versions(seed: int = 9) -> dict[str, float]:
    rng = random.Random(seed)  # each page changes on its own schedule: every 2 to 20 minutes
    return {f"/product/{k}": rng.uniform(120, 1200) for k in range(1, PAGES + 1)}


def run(max_age: float, swr: float = 0.0, etags: bool = True, key=normalized_key,
        tracking: bool = False) -> tuple[Origin, list[Edge]]:
    period = page_versions()
    origin = Origin(lambda path, now: int(now // period[path]), BODY_BYTES, max_age, swr)
    edges = [Edge(origin, key, etags) for _ in range(EDGES)]
    for now, edge, url in traffic(tracking):
        edges[edge].get(url, now)
    return origin, edges


def waited_on_origin(edges: list[Edge]) -> int:
    return sum(e.outcomes.get("MISS", 0) + e.outcomes.get("REVALIDATED", 0) for e in edges)


def main() -> None:
    print(f"SIMULATION: {EDGES} edge caches + 1 origin; {REQUESTS:,} requests over {MINUTES} "
          f"minutes to {PAGES} pages")
    print(f"            assumed round trips: user-edge {USER_TO_EDGE_MS} ms, edge-origin "
          f"{EDGE_TO_ORIGIN_MS} ms")
    print()

    origin, edges = run(max_age=MAX_AGE)
    waits = waited_on_origin(edges)
    cdn_ms = USER_TO_EDGE_MS + EDGE_TO_ORIGIN_MS * waits / REQUESTS
    print(f"[1/4] Pages cached for {MAX_AGE} s (Cache-Control: max-age={MAX_AGE})")
    print(f"      {'':<16}{'origin requests':>16}{'avg latency':>14}")
    print(f"      {'no CDN':<16}{REQUESTS:>16,}{USER_TO_EDGE_MS + EDGE_TO_ORIGIN_MS:>11} ms")
    print(f"      {'with CDN':<16}{origin.requests:>16,}{cdn_ms:>11.0f} ms")
    print()

    with_tags, _ = run(max_age=MAX_AGE, etags=True)
    without, _ = run(max_age=MAX_AGE, etags=False)
    revalidated = sum(e.outcomes.get("REVALIDATED", 0) for e in edges)
    print("[2/4] Expired copies are revalidated with If-None-Match")
    print(f"      {revalidated:,} came back 304 Not Modified (no body). Origin bytes sent: "
          f"{with_tags.bytes_sent / 1e6:,.0f} MB with ETags,")
    print(f"      {without.bytes_sent / 1e6:,.0f} MB without.")
    print()

    _, swr_edges = run(max_age=MAX_AGE, swr=SWR)
    first = sum(e.first_fetches for e in swr_edges)
    print(f"[3/4] Add stale-while-revalidate={SWR}: requests that waited on the origin")
    print(f"      without: {waits:,}    with: {waited_on_origin(swr_edges):,} ({first:,} of them "
          "a page's first request at that edge,")
    print(f"      the rest pages nobody asked for in over {MAX_AGE + SWR} s)")
    print()

    _, raw_edges = run(max_age=MAX_AGE, key=raw_key, tracking=True)
    _, norm_edges = run(max_age=MAX_AGE, key=normalized_key, tracking=True)
    raw_hits = sum(e.hit_rate for e in raw_edges) / EDGES
    norm_hits = sum(e.hit_rate for e in norm_edges) / EDGES
    print("[4/4] Real links carry tracking parameters (?utm_source=...) in any order")
    print(f"      cache key = full URL:        hit rate {raw_hits:.1%}")
    print(f"      tracking stripped, sorted:   hit rate {norm_hits:.1%}")
    print()
    print(f"RESULT: the CDN cut origin requests from {REQUESTS:,} to {origin.requests:,} and "
          f"average latency from {USER_TO_EDGE_MS + EDGE_TO_ORIGIN_MS} to {cdn_ms:.0f} ms.")
    print(f"        A careless cache key dropped the hit rate from {norm_hits:.0%} to "
          f"{raw_hits:.0%} for the same pages.")


if __name__ == "__main__":
    main()
