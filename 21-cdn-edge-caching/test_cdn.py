"""Tests for cdn.py."""

from __future__ import annotations

import unittest

from cdn import Edge, Origin, normalized_key, raw_key


def origin(max_age: float = 60, swr: float = 0, change_every: float = 1000) -> Origin:
    return Origin(lambda path, now: int(now // change_every), 1000, max_age, swr)


URL = "https://shop.example/p/1?lang=en"


class CacheKeyTest(unittest.TestCase):
    def test_tracking_parameters_and_order_do_not_split_the_key(self) -> None:
        a = normalized_key("https://s.example/p?b=2&a=1&utm_source=x")
        b = normalized_key("https://s.example/p?a=1&b=2")
        self.assertEqual(a, b)

    def test_every_documented_utm_parameter_is_dropped(self) -> None:
        # Regression for #213: only utm_source, utm_medium and utm_campaign were stripped,
        # so links tagged with any other utm_* name cached the same page twice.
        plain = normalized_key("https://s.example/p")
        for name in ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                     "utm_id", "utm_source_platform", "utm_creative_format",
                     "utm_marketing_tactic"):
            with self.subTest(name=name):
                tagged = normalized_key(f"https://s.example/p?{name}=x")
                self.assertEqual(tagged, plain)

    def test_a_parameter_that_only_starts_like_utm_still_matters(self) -> None:
        self.assertNotEqual(normalized_key("https://s.example/p?utm_region=eu"),
                            normalized_key("https://s.example/p"))

    def test_real_parameters_still_matter(self) -> None:
        self.assertNotEqual(normalized_key("https://s.example/p?lang=en"),
                            normalized_key("https://s.example/p?lang=fr"))

    def test_non_utf8_query_bytes_keep_distinct_keys(self) -> None:
        self.assertNotEqual(normalized_key("https://a.com/s?q=caf%E9"),
                            normalized_key("https://a.com/s?q=caf%E8"))

    def test_valid_utf8_query_keeps_its_key(self) -> None:
        url = "https://a.com/s?q=caf%C3%A9"
        self.assertEqual(normalized_key(url), url)

    def test_the_order_of_a_repeated_parameter_still_matters(self) -> None:
        # Regression for #41: sorting by (name, value) gave these two the same key, so the edge
        # could serve the "price, then date" page to someone who asked for "date, then price".
        self.assertNotEqual(normalized_key("https://s.example/list?sort=price&sort=date"),
                            normalized_key("https://s.example/list?sort=date&sort=price"))
        # Different parameters are still sorted, with each one's values kept in order.
        self.assertEqual(normalized_key("https://s.example/p?b=2&a=1&a=3"),
                         normalized_key("https://s.example/p?a=1&b=2&a=3"))

    def test_a_parameter_without_a_value_still_matters(self) -> None:
        # Regression test: blank values were dropped, so ?download and the plain URL shared a key.
        self.assertNotEqual(normalized_key("https://s.example/file?download"),
                            normalized_key("https://s.example/file"))

    def test_percent_encoding_spelling_in_the_path_does_not_split_the_key(self) -> None:
        for first, second in (("/caf%C3%A9", "/caf%c3%a9"), ("/~ann", "/%7Eann"),
                              ("/a-b_c.d", "/a%2Db%5Fc%2Ed"), ("/Ab1", "/%41%621")):
            with self.subTest(first=first, second=second):
                self.assertEqual(normalized_key("https://s.example" + first),
                                 normalized_key("https://s.example" + second))

    def test_an_encoded_slash_is_not_a_slash(self) -> None:
        self.assertNotEqual(normalized_key("https://s.example/a%2Fb"),
                            normalized_key("https://s.example/a/b"))
        self.assertEqual(normalized_key("https://s.example/a%2fb"),
                         normalized_key("https://s.example/a%2Fb"))

    def test_non_utf8_path_bytes_keep_distinct_keys(self) -> None:
        self.assertNotEqual(normalized_key("https://a.com/caf%E9"),
                            normalized_key("https://a.com/caf%E8"))

    def test_raw_key_keeps_every_spelling(self) -> None:
        self.assertNotEqual(raw_key("https://s.example/p?a=1&b=2"),
                            raw_key("https://s.example/p?b=2&a=1"))

    def test_scheme_host_and_default_port_do_not_split_the_key(self) -> None:
        # Regression for #44: these are the same URL, so they must share a cache entry.
        plain = normalized_key("https://shop.example/a")
        mixed_case = normalized_key("https://Shop.Example/a")
        default_port = normalized_key("https://shop.example:443/a")
        self.assertEqual(plain, mixed_case)
        self.assertEqual(plain, default_port)

    def test_an_empty_path_is_the_same_as_slash(self) -> None:
        # Regression for #92: RFC 3986 6.2.3 lists these four as the same URI.
        keys = {normalized_key(url) for url in ("http://example.com", "http://example.com/",
                                                "http://example.com:/", "http://example.com:80/")}
        self.assertEqual(len(keys), 1)

    def test_a_trailing_slash_on_a_longer_path_still_matters(self) -> None:
        self.assertNotEqual(normalized_key("http://example.com/a"),
                            normalized_key("http://example.com/a/"))

    def test_the_path_still_keeps_its_case(self) -> None:
        self.assertNotEqual(normalized_key("https://shop.example/A"),
                            normalized_key("https://shop.example/a"))

    def test_a_non_default_port_still_matters(self) -> None:
        self.assertNotEqual(normalized_key("https://shop.example/a"),
                            normalized_key("https://shop.example:8443/a"))

    def test_ipv6_hosts_keep_their_brackets(self) -> None:
        # [::1]:8080 is host ::1 on port 8080; [::1:8080] is a different host on port 80.
        self.assertNotEqual(normalized_key("http://[::1]:8080/p"),
                            normalized_key("http://[::1:8080]/p"))
        self.assertEqual(normalized_key("http://[::1]:80/p"), normalized_key("http://[::1]/p"))


class EdgeTest(unittest.TestCase):
    def test_first_request_misses_then_hits_while_fresh(self) -> None:
        edge = Edge(origin())
        self.assertEqual([edge.get(URL, 0), edge.get(URL, 59)], ["MISS", "HIT"])
        self.assertEqual(edge.origin.requests, 1)

    def test_unchanged_content_is_revalidated_without_a_body(self) -> None:
        edge = Edge(origin())
        edge.get(URL, 0)
        self.assertEqual(edge.get(URL, 61), "REVALIDATED")
        self.assertEqual(edge.origin.bytes_sent, 1000)  # only the first, full response

    def test_changed_content_is_fetched_in_full(self) -> None:
        edge = Edge(origin(change_every=50))
        edge.get(URL, 0)
        self.assertEqual(edge.get(URL, 61), "MISS")
        self.assertEqual(edge.origin.bytes_sent, 2000)

    def test_without_etags_every_refresh_sends_the_body(self) -> None:
        edge = Edge(origin(), use_etags=False)
        edge.get(URL, 0)
        edge.get(URL, 61)
        self.assertEqual(edge.origin.bytes_sent, 2000)

    def test_stale_while_revalidate_serves_immediately(self) -> None:
        edge = Edge(origin(swr=30))
        edge.get(URL, 0)
        self.assertEqual(edge.get(URL, 70), "STALE")
        self.assertEqual(edge.get(URL, 75), "HIT")  # the background refresh landed
        self.assertEqual(edge.get(URL, 70 + 60 + 31), "REVALIDATED")  # beyond the window

    def test_hit_rate_counts_hits_and_stale(self) -> None:
        edge = Edge(origin(swr=30))
        for now in (0, 10, 70):
            edge.get(URL, now)
        self.assertAlmostEqual(edge.hit_rate, 2 / 3)
        self.assertEqual(Edge(origin()).hit_rate, 0.0)

    def test_each_edge_has_its_own_cache(self) -> None:
        shared = origin()
        left, right = Edge(shared), Edge(shared)
        left.get(URL, 0)
        self.assertEqual(right.get(URL, 1), "MISS")
        self.assertEqual(shared.requests, 2)


if __name__ == "__main__":
    unittest.main()
