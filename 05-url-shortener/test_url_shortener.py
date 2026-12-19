"""Tests for url_shortener.py."""

from __future__ import annotations

import random
import unittest

from url_shortener import (RandomCodes, SequentialCodes, URLShortener, decode_base62,
                           encode_base62)


class Base62Test(unittest.TestCase):
    def test_known_values(self) -> None:
        self.assertEqual(encode_base62(0), "0")
        self.assertEqual(encode_base62(61), "Z")
        self.assertEqual(encode_base62(62), "10")

    def test_round_trip_for_many_numbers(self) -> None:
        rng = random.Random(1)
        for number in [0, 1, 61, 62, 3843, 3844] + [rng.randrange(10**15) for _ in range(500)]:
            self.assertEqual(decode_base62(encode_base62(number)), number)

    def test_invalid_input_raises(self) -> None:
        with self.assertRaises(ValueError):
            encode_base62(-1)
        with self.assertRaises(ValueError):
            decode_base62("ab-c")

    def test_encode_rejects_non_integers(self) -> None:
        for number in (2.5, 0.0, float("nan"), float("inf"), True, False, "2"):
            with self.subTest(number=number):
                with self.assertRaises(ValueError) as caught:
                    encode_base62(number)
                self.assertIn(repr(number), str(caught.exception))

    def test_empty_base62_code_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "cannot be empty"):
            decode_base62("")


class ShortenerTest(unittest.TestCase):
    def test_a_short_code_resolves_to_its_url(self) -> None:
        shortener = URLShortener(SequentialCodes())
        code = shortener.shorten("https://example.com/page")
        self.assertEqual(shortener.resolve(code), "https://example.com/page")

    def test_unknown_code_raises_key_error(self) -> None:
        with self.assertRaises(KeyError):
            URLShortener(SequentialCodes()).resolve("nope")

    def test_non_http_urls_are_refused(self) -> None:
        shortener = URLShortener(SequentialCodes())
        for url in ("javascript:alert(1)", "data:text/html,hi", "ftp://x", ""):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    shortener.shorten(url)

    def test_a_uppercase_scheme_is_still_a_web_link(self) -> None:
        # Regression for #208: the scheme is case-insensitive (RFC 3986 6.2.2.1).
        shortener = URLShortener(SequentialCodes())
        for url in ("HTTPS://example.com/a", "Http://example.com/b"):
            with self.subTest(url=url):
                code = shortener.shorten(url)
                self.assertEqual(shortener.resolve(code), url)

    def test_a_url_without_a_host_is_refused(self) -> None:
        shortener = URLShortener(SequentialCodes())
        for url in ("https://", "http://", "https:///path"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    shortener.shorten(url)


    def test_sequential_codes_count_up_and_never_repeat(self) -> None:
        shortener = URLShortener(SequentialCodes())
        codes = [shortener.shorten(f"https://e.com/{n}") for n in range(200)]
        self.assertEqual(codes[:3], ["1", "2", "3"])
        self.assertEqual(len(set(codes)), 200)

    def test_random_codes_reject_invalid_length_at_construction(self) -> None:
        for length in (2.5, 2.0, float("nan"), float("inf"), True, False, "2", 0, -1):
            with self.subTest(length=length):
                with self.assertRaises(ValueError) as caught:
                    RandomCodes(length, random.Random(1))
                self.assertIn(repr(length), str(caught.exception))

    def test_random_codes_have_fixed_length_and_never_repeat(self) -> None:
        shortener = URLShortener(RandomCodes(7, random.Random(3)))
        codes = [shortener.shorten(f"https://e.com/{n}") for n in range(2000)]
        self.assertTrue(all(len(code) == 7 for code in codes))
        self.assertEqual(len(set(codes)), 2000)

    def test_random_codes_retry_on_collision_instead_of_overwriting(self) -> None:
        # A 1-character code space has 62 slots: filling all of them forces collisions.
        codes = RandomCodes(1, random.Random(5))
        shortener = URLShortener(codes)
        urls = {shortener.shorten(f"https://e.com/{n}"): f"https://e.com/{n}" for n in range(62)}
        self.assertEqual(len(urls), 62)
        self.assertGreater(codes.collisions, 0)
        for code, url in urls.items():
            self.assertEqual(shortener.resolve(code), url)

    def test_random_codes_raise_when_code_space_is_full(self) -> None:
        shortener = URLShortener(RandomCodes(1, random.Random(1)))
        for i in range(62):
            shortener.shorten(f"https://example.com/{i}")
        with self.assertRaisesRegex(LookupError, "all 62 codes of length 1 are taken"):
            shortener.shorten("https://example.com/62")

    def test_random_codes_ignore_unrelated_keys_when_checking_capacity(self) -> None:
        codes = RandomCodes(1, random.Random(1))
        taken = {f"extra-{i}": f"https://example.com/{i}" for i in range(100)}
        code = codes.next_code(taken)
        self.assertEqual(len(code), 1)
        self.assertNotIn(code, taken)

    def test_repeat_lookups_are_served_by_the_cache(self) -> None:
        shortener = URLShortener(SequentialCodes(), cache_capacity=10)
        code = shortener.shorten("https://example.com")
        for _ in range(5):
            shortener.resolve(code)
        self.assertEqual(shortener.store_reads, 1)
        self.assertAlmostEqual(shortener.cache_hit_rate, 4 / 5)


if __name__ == "__main__":
    unittest.main()
