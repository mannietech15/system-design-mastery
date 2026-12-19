"""Tests for bloom_filter.py."""

from __future__ import annotations

import unittest

from bloom_filter import BloomFilter, optimal_size


class OptimalSizeTest(unittest.TestCase):
    def test_one_percent_needs_about_ten_bits_per_item(self) -> None:
        bits, hashes = optimal_size(1000, 0.01)
        self.assertAlmostEqual(bits / 1000, 9.59, delta=0.02)
        self.assertEqual(hashes, 7)

    def test_a_lower_error_rate_costs_more_bits(self) -> None:
        self.assertLess(optimal_size(1000, 0.1)[0], optimal_size(1000, 0.001)[0])

    def test_invalid_arguments_raise(self) -> None:
        for args in ((0, 0.01), (100, 0), (100, 1), (100, -0.5)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    optimal_size(*args)
        with self.assertRaises(ValueError):
            BloomFilter(0, 3)

    def test_expected_items_must_be_a_whole_number(self) -> None:
        for items in (float("inf"), float("nan"), 2.5, True):
            message = f"expected_items must be an integer >= 1, got {items!r}"
            with self.subTest(items=items):
                with self.assertRaises(ValueError) as error:
                    optimal_size(items, 0.01)
                self.assertEqual(str(error.exception), message)
                with self.assertRaises(ValueError):
                    BloomFilter.for_capacity(items, 0.01)


class BloomFilterTest(unittest.TestCase):
    def test_constructor_rejects_non_integer_or_non_positive_sizes(self) -> None:
        cases = (
            (100, 2.5, "hash_count", 2.5),
            (2.5, 3, "bits", 2.5),
            (100, True, "hash_count", True),
            (True, 3, "bits", True),
            (100, 0, "hash_count", 0),
        )
        for bits, hash_count, name, value in cases:
            with self.subTest(bits=bits, hash_count=hash_count):
                with self.assertRaises(ValueError) as error:
                    BloomFilter(bits, hash_count)
                message = f"{name} must be an integer >= 1, got {value!r}"
                self.assertEqual(str(error.exception), message)

    def test_an_empty_filter_contains_nothing(self) -> None:
        bloom = BloomFilter.for_capacity(100, 0.01)
        self.assertNotIn("anything", bloom)
        self.assertEqual(bloom.predicted_false_positive_rate(), 0.0)

    def test_never_a_false_negative(self) -> None:
        # The property everything relies on: "no" is always correct.
        bloom = BloomFilter.for_capacity(5000, 0.01)
        keys = [f"k{n}" for n in range(5000)]
        for key in keys:
            bloom.add(key)
        self.assertTrue(all(key in bloom for key in keys))

    def test_false_positive_rate_is_close_to_the_target(self) -> None:
        bloom = BloomFilter.for_capacity(5000, 0.01)
        for n in range(5000):
            bloom.add(f"in{n}")
        rate = sum(f"out{n}" in bloom for n in range(20000)) / 20000
        self.assertLess(rate, 0.02)
        self.assertAlmostEqual(bloom.predicted_false_positive_rate(), 0.01, delta=0.002)

    def test_overfilling_raises_the_error_rate(self) -> None:
        bloom = BloomFilter.for_capacity(500, 0.01)
        for n in range(5000):
            bloom.add(f"in{n}")
        rate = sum(f"out{n}" in bloom for n in range(5000)) / 5000
        self.assertGreater(rate, 0.3)

    def test_adding_the_same_item_twice_counts_it_once(self) -> None:
        # Re-adding sets no new bits, so the predicted rate must not climb.
        once = BloomFilter.for_capacity(100, 0.01)
        once.add("same item")
        many = BloomFilter.for_capacity(100, 0.01)
        for _ in range(1000):
            many.add("same item")
        self.assertEqual(many.items_added, 1)
        self.assertEqual(
            many.predicted_false_positive_rate(), once.predicted_false_positive_rate()
        )

    def test_non_strings_are_never_members(self) -> None:
        bloom = BloomFilter(64, 3)
        bloom.add("1")
        self.assertNotIn(1, bloom)

    def test_size_is_bits_rounded_up_to_bytes(self) -> None:
        self.assertEqual(BloomFilter(9, 1).size_bytes, 2)

    def test_every_item_gets_k_distinct_bits(self) -> None:
        # Odd and even sizes, including optimal_size's odd 68 and 9,586, and sizes smaller than k
        # (then every bit is used once). Collapsed positions make false positives likelier.
        sizes = [(9, 4), (68, 7), (64, 7), (9586, 7), (3, 5), (1, 3)]
        for bits, hash_count in sizes:
            bloom = BloomFilter(bits, hash_count)
            with self.subTest(bits=bits, hash_count=hash_count):
                for n in range(3000):
                    positions = bloom._positions(f"x{n}")
                    self.assertEqual(len(set(positions)), min(hash_count, bits), positions)


if __name__ == "__main__":
    unittest.main()
