from __future__ import annotations

import random
import unittest

from url_service import CacheCluster, RandomCodes, RateLimited, URLService


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_service(routing: str = "ring", burst: int = 5, rate: float = 1.0,
                 servers: int = 3) -> tuple[URLService, FakeClock]:
    clock = FakeClock()
    cluster = CacheCluster([f"cache-{n}" for n in range(servers)], 100, routing)
    return URLService(cluster, RandomCodes(7, random.Random(1)), burst, rate, clock), clock


class ShortenAndRedirectTest(unittest.TestCase):
    def test_a_short_link_redirects_to_its_url(self) -> None:
        service, _ = make_service()
        code = service.shorten("alice", "https://example.com/a")
        self.assertEqual(len(code), 7)
        self.assertEqual(service.redirect("bob", code), "https://example.com/a")

    def test_only_http_links_can_be_shortened(self) -> None:
        service, _ = make_service()
        for url in ("javascript:alert(1)", "data:text/html,hi", "https://"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    service.shorten("alice", url)
        self.assertEqual(len(service), 0)
        code = service.shorten("alice", "HTTPS://example.com/a")
        self.assertEqual(service.redirect("bob", code), "HTTPS://example.com/a")

    def test_links_with_whitespace_or_control_characters_are_refused(self) -> None:
        service, _ = make_service()
        for url in ("https://a.com/\r\nSet-Cookie: x=1", "https://a.com/a\tb", "https://a.com/a b",
                    "https://a.com/a\x00b"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    service.shorten("alice", url)
        self.assertEqual(len(service), 0)
        code = service.shorten("alice", "https://a.com/a%20b")
        self.assertEqual(service.redirect("bob", code), "https://a.com/a%20b")

    def test_the_second_redirect_comes_from_the_cache(self) -> None:
        service, _ = make_service()
        code = service.shorten("alice", "https://example.com/a")
        service.redirect("bob", code)
        service.redirect("bob", code)
        self.assertEqual(service.database_reads, 1)

    def test_an_unknown_code_is_a_404_and_costs_a_database_read_every_time(self) -> None:
        service, _ = make_service()
        for _ in range(2):
            with self.assertRaises(KeyError):
                service.redirect("bob", "nothere")
        self.assertEqual(service.database_reads, 2)


class RateLimitTest(unittest.TestCase):
    def test_a_burst_past_the_limit_is_refused_with_a_retry_delay(self) -> None:
        service, _ = make_service(burst=3, rate=2.0)
        code = service.shorten("alice", "https://example.com/a")  # alice's first token
        service.redirect("alice", code)
        service.redirect("alice", code)
        with self.assertRaises(RateLimited) as refused:
            service.redirect("alice", code)
        self.assertAlmostEqual(refused.exception.retry_after, 0.5)
        self.assertEqual(service.rejected, 1)

    def test_a_refused_request_never_reaches_the_database(self) -> None:
        service, _ = make_service(burst=1)
        with self.assertRaises(KeyError):
            service.redirect("scraper", "guess01")
        with self.assertRaises(RateLimited):
            service.redirect("scraper", "guess02")
        self.assertEqual(service.database_reads, 1)

    def test_one_client_s_flood_does_not_limit_another_client(self) -> None:
        service, _ = make_service(burst=1)
        code = service.shorten("alice", "https://example.com/a")
        with self.assertRaises(RateLimited):
            service.redirect("alice", code)
        self.assertEqual(service.redirect("bob", code), "https://example.com/a")

    def test_tokens_come_back_with_time(self) -> None:
        service, clock = make_service(burst=1, rate=1.0)
        code = service.shorten("alice", "https://example.com/a")
        clock.now += 1.0
        self.assertEqual(service.redirect("alice", code), "https://example.com/a")

    def test_invalid_burst_is_rejected_at_creation(self) -> None:
        for bad_burst in (0, -3, float("nan"), float("inf"), float("-inf"), 1.5, True, False):
            with self.subTest(burst=bad_burst):
                with self.assertRaises(ValueError) as ctx:
                    make_service(burst=bad_burst)
                self.assertIn(repr(bad_burst), str(ctx.exception))

    def test_invalid_rate_is_rejected_at_creation(self) -> None:
        for bad_rate in (0, -1.5, float("nan"), float("inf"), float("-inf"), True, False):
            with self.subTest(rate=bad_rate):
                with self.assertRaises(ValueError) as ctx:
                    make_service(rate=bad_rate)
                self.assertIn(repr(bad_rate), str(ctx.exception))

    def test_invalid_sweep_every_is_rejected_at_creation(self) -> None:
        clock = FakeClock()
        cluster = CacheCluster(["cache-0"], 100, "ring")
        codes = RandomCodes(7, random.Random(1))
        for bad_sweep in (0, -5, float("nan"), float("inf"), float("-inf"), 1.5, True, False):
            with self.subTest(sweep_every=bad_sweep):
                with self.assertRaises(ValueError) as ctx:
                    URLService(cluster, codes, burst=1, rate_per_second=1.0,
                               clock=clock, sweep_every=bad_sweep)
                self.assertIn(repr(bad_sweep), str(ctx.exception))

    def test_valid_boundary_limiter_settings_are_accepted(self) -> None:
        clock = FakeClock()
        cluster = CacheCluster(["cache-0"], 100, "ring")
        service = URLService(cluster, RandomCodes(7, random.Random(1)),
                             burst=1, rate_per_second=0.5, clock=clock, sweep_every=1)
        code = service.shorten("alice", "https://example.com/a")
        self.assertEqual(len(code), 7)

    def test_idle_clients_buckets_are_forgotten(self) -> None:
        # Regression for #32: a bucket for a client that never comes back must not live
        # forever. sweep_every=1 sweeps on every call, so one idle client past its own
        # refill time is forgotten as soon as a different client makes the next request.
        clock = FakeClock()
        cluster = CacheCluster(["cache-0"], 100, "ring")
        service = URLService(cluster, RandomCodes(7, random.Random(1)), burst=3,
                             rate_per_second=1.0, clock=clock, sweep_every=1)
        with self.assertRaises(KeyError):  # an unknown code is a 404, but alice is counted
            service.redirect("alice", "nope")
        self.assertEqual(service.tracked_clients, 1)
        clock.now += 3.0  # alice's bucket is now fully refilled: safe to forget
        with self.assertRaises(KeyError):
            service.redirect("bob", "nope")  # a different client triggers the sweep
        self.assertEqual(service.tracked_clients, 1)  # alice gone, bob's bucket remains

    def test_a_client_returning_after_a_long_gap_gets_the_same_answers(self) -> None:
        # Forgetting an idle bucket must change no decision: a client swept away, then
        # returning, must see exactly what a never-swept bucket would have given it.
        with_sweep, clock_a = make_service(burst=3, rate=1.0)
        with_sweep._sweep_every = 1
        without_sweep, clock_b = make_service(burst=3, rate=1.0)
        without_sweep._sweep_every = 10 ** 9  # effectively never sweeps

        for service, clock in ((with_sweep, clock_a), (without_sweep, clock_b)):
            service.shorten("alice", "https://example.com/a")
            service.shorten("alice", "https://example.com/a")
            service.shorten("alice", "https://example.com/a")  # alice's burst of 3 used up
            clock.now += 10.0  # long gap: far past alice's burst / rate = 3 seconds
            service.shorten("bob", "https://example.com/b")  # unrelated request, may sweep

        self.assertEqual(with_sweep.tracked_clients, 1)  # alice was swept, bob remains
        self.assertEqual(without_sweep.tracked_clients, 2)  # nothing ever swept

        # Same outcome for alice either way: the 10-second gap fully refilled her bucket,
        # swept or not, so she gets a fresh burst of 3 again, then the 4th is refused.
        for service in (with_sweep, without_sweep):
            service.shorten("alice", "https://example.com/c")
            service.shorten("alice", "https://example.com/c")
            service.shorten("alice", "https://example.com/c")
            with self.assertRaises(RateLimited):
                service.shorten("alice", "https://example.com/c")


    def test_a_client_back_before_a_full_refill_is_still_limited(self) -> None:
        # The other side of the boundary: a bucket that is not yet full must NOT be swept,
        # or the client would get a fresh burst early and the limiter would let too much in.
        service, clock = make_service(burst=3, rate=1.0)
        service._sweep_every = 1
        for _ in range(3):
            service.shorten("alice", "https://example.com/a")  # alice's burst of 3 used up
        clock.now += 1.5  # half of burst / rate = 3 s: 1.5 tokens back, not 3
        service.shorten("bob", "https://example.com/b")  # sweeps, but must keep alice
        self.assertEqual(service.tracked_clients, 2)
        service.shorten("alice", "https://example.com/c")  # her 1 whole token
        with self.assertRaises(RateLimited):
            service.shorten("alice", "https://example.com/c")


class CacheClusterTest(unittest.TestCase):
    def test_settings_are_checked(self) -> None:
        with self.assertRaises(ValueError):
            CacheCluster(["a"], 10, routing="random")
        with self.assertRaises(ValueError):
            CacheCluster([], 10)

    def test_a_new_server_on_the_ring_only_takes_codes_for_itself(self) -> None:
        # The property the design relies on (chapter 03): no code moves between old servers.
        cluster = CacheCluster(["a", "b", "c", "d"], 10, "ring")
        codes = [f"code{n}" for n in range(2_000)]
        before = {code: cluster.server_for(code) for code in codes}
        cluster.add_server("e")
        moved = [code for code in codes if cluster.server_for(code) != before[code]]
        self.assertTrue(moved)
        self.assertTrue(all(cluster.server_for(code) == "e" for code in moved))

    def test_hash_mod_n_moves_codes_between_old_servers_too(self) -> None:
        cluster = CacheCluster(["a", "b", "c", "d"], 10, "modulo")
        codes = [f"code{n}" for n in range(2_000)]
        before = {code: cluster.server_for(code) for code in codes}
        cluster.add_server("e")
        between_old = [c for c in codes if cluster.server_for(c) not in (before[c], "e")]
        self.assertGreater(len(between_old), len(codes) // 2)

    def test_adding_a_server_twice_fails_and_keeps_its_cache(self) -> None:
        # Regression test for #28: the duplicate used to empty the server's cache first.
        cluster = CacheCluster(["a", "b"], 100, "ring")  # room for every code: no evictions
        codes = [f"code{n}" for n in range(20)]
        for code in codes:
            cluster.put(code, "url")
        with self.assertRaises(ValueError):
            cluster.add_server("a")
        self.assertTrue(all(cluster.get(code) == "url" for code in codes))

    def test_every_lookup_goes_to_exactly_one_server(self) -> None:
        cluster = CacheCluster(["a", "b", "c"], 10, "ring")
        for n in range(30):
            cluster.get(f"code{n}")
        self.assertEqual(sum(cluster.lookups_per_server().values()), 30)


if __name__ == "__main__":
    unittest.main()
