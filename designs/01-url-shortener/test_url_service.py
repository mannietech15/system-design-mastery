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
        with self.assertRaises(ValueError):
            service.shorten("alice", "javascript:alert(1)")
        self.assertEqual(len(service), 0)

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
        for bad_burst in (0, -3):
            with self.assertRaises(ValueError):
                make_service(burst=bad_burst)

    def test_invalid_rate_is_rejected_at_creation(self) -> None:
        for bad_rate in (0, -1.5):
            with self.assertRaises(ValueError):
                make_service(rate=bad_rate)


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
