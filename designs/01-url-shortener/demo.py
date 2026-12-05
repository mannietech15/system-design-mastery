"""Run the whole URL shortener: real traffic, a new cache server, and a scraper."""

from __future__ import annotations

import itertools
import random

from url_service import CacheCluster, RandomCodes, RateLimited, URLService
from url_shortener import ALPHABET  # importable once url_service has set up the paths

LINKS, USERS = 10_000, 1_000
CLICKS, VISITORS = 100_000, 5_000
SERVERS, CAPACITY_EACH = 4, 1_000  # 4,000 cached links in all: 40% of them
BURST, RATE = 20, 5.0  # each client: a burst of 20 requests, then 5 per second
WINDOW = 2_000  # redirects measured before and after the new server joins
GUESSES = 10_000


class SimulatedClock:
    """Time only moves when the demo says so, so every run prints the same numbers."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def build(routing: str, clock: SimulatedClock) -> tuple[URLService, list[str]]:
    servers = [f"cache-{n}" for n in range(1, SERVERS + 1)]
    service = URLService(CacheCluster(servers, CAPACITY_EACH, routing),
                         RandomCodes(7, random.Random(42)), BURST, RATE, clock)
    codes = []
    for n in range(LINKS):
        clock.now += 0.01  # 10,000 links over 100 simulated seconds
        codes.append(service.shorten(f"user-{n % USERS}", f"https://example.com/post/{n}"))
    return service, codes


def click(service: URLService, clock: SimulatedClock, clicks: list[tuple[str, str]]) -> int:
    """Send redirects 1 ms apart; return how many reached the database."""
    before = service.database_reads
    for visitor, code in clicks:
        clock.now += 0.001
        service.redirect(visitor, code)
    return service.database_reads - before


def main() -> None:
    print("SIMULATION: an in-memory URL shortener built from chapters 01, 02, 03 and 05\n")
    rng = random.Random(7)
    clocks = {"ring": SimulatedClock(), "modulo": SimulatedClock()}
    built = {routing: build(routing, clock) for routing, clock in clocks.items()}
    service, codes = built["ring"]
    print(f"[1/4] {USERS:,} users shortened {len(service):,} links (random 7-character codes)")
    print(f"      first codes: {' '.join(codes[:4])}; collisions retried: "
          f"{service.codes.collisions}\n")

    # Popularity is skewed, like real links: the link ranked r gets clicks in proportion to 1/r.
    weights = list(itertools.accumulate(1 / rank for rank in range(1, LINKS + 1)))
    targets = rng.choices(codes, cum_weights=weights, k=CLICKS + 2 * WINDOW)
    clicks = [(f"visitor-{rng.randrange(VISITORS)}", code) for code in targets]
    steady, after = clicks[:CLICKS], clicks[CLICKS:]

    for routing, (svc, _) in built.items():
        click(svc, clocks[routing], steady[:-WINDOW])
    before = {r: click(svc, clocks[r], steady[-WINDOW:]) for r, (svc, _) in built.items()}
    loads, steady_reads = service.cache.lookups_per_server(), service.database_reads
    print(f"[2/4] {CLICKS:,} redirects from {VISITORS:,} visitors; {SERVERS} cache servers "
          f"x {CAPACITY_EACH:,} links")
    print(f"      reached the database: {steady_reads:,} "
          f"({steady_reads / CLICKS:.1%}); rate limited: {service.rejected}")
    print(f"      lookups per cache server: {', '.join(f'{n:,}' for n in loads.values())}\n")

    new = SERVERS + 1
    suffix = "nd" if new == 2 else "rd" if new == 3 else "th"  # 2nd, 3rd, 4th ... 20th
    print(f"[3/4] A {new}{suffix} cache server joins. Database reads in the {WINDOW:,} redirects")
    print("      just before it and just after it:")
    print("      router       codes that moved    before    after")
    growth = {}
    for routing, (svc, _) in built.items():
        old = {code: svc.cache.server_for(code) for code in codes}
        svc.cache.add_server(f"cache-{new}")
        moved = sum(old[code] != svc.cache.server_for(code) for code in codes) / len(codes)
        reads = click(svc, clocks[routing], after[:WINDOW])
        growth[routing] = reads / before[routing] - 1
        print(f"      {'hash ring' if routing == 'ring' else 'hash % N':<12} {moved:>16.0%}"
              f" {before[routing]:>10,} {reads:>9,}")
    print()

    guesses = ["".join(rng.choices(ALPHABET, k=7))
               for _ in range(GUESSES)]
    allowed = found = 0
    reads_before, clock = service.database_reads, clocks["ring"]
    for guess in guesses:
        clock.now += 0.001  # 1,000 guesses a second
        try:
            service.redirect("scraper", guess)
            found += 1
        except RateLimited:
            continue
        except KeyError:
            pass
        allowed += 1
    print(f"[4/4] A scraper guesses {GUESSES:,} codes in {GUESSES / 1000:.0f} seconds")
    print(f"      allowed: {allowed}; refused with 429: {GUESSES - allowed:,}; "
          f"links found: {found}; database reads caused: {service.database_reads - reads_before}")
    print()
    print(f"RESULT: the cache cluster kept {1 - steady_reads / CLICKS:.0%} of redirects away from "
          "the database.")
    print(f"        A new cache server raised database reads by {growth['ring']:.0%} with a hash "
          f"ring, {growth['modulo']:.0%} with hash % N.")
    print(f"        The scraper's {GUESSES:,} guesses found {found} links; the rate limiter let "
          f"only {allowed} reach the database.")


if __name__ == "__main__":
    main()
