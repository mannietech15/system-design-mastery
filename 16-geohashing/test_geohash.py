"""Tests for geohash.py."""

from __future__ import annotations

import random
import unittest

from geohash import GeoIndex, bounds, encode, haversine_km, neighbours


class EncodeTest(unittest.TestCase):
    def test_matches_the_reference_example(self) -> None:
        # The widely used reference value for (57.64911, 10.40744).
        self.assertEqual(encode(57.64911, 10.40744, 11), "u4pruydqqvj")

    def test_a_longer_hash_extends_the_shorter_one(self) -> None:
        self.assertTrue(encode(51.5, -0.12, 8).startswith(encode(51.5, -0.12, 4)))

    def test_the_point_lies_inside_its_cell(self) -> None:
        rng = random.Random(1)
        for _ in range(500):
            lat, lon = rng.uniform(-89, 89), rng.uniform(-179, 179)
            lat_min, lat_max, lon_min, lon_max = bounds(encode(lat, lon, 7))
            self.assertTrue(lat_min <= lat <= lat_max and lon_min <= lon <= lon_max)

    def test_invalid_input_raises(self) -> None:
        for args in ((91, 0, 5), (0, 181, 5), (0, 0, 0)):
            with self.assertRaises(ValueError):
                encode(*args)

    def test_precision_requires_a_positive_integer(self) -> None:
        for precision in (2.5, 3.0, True, False, 0, -1):
            with self.subTest(precision=precision):
                with self.assertRaises(ValueError) as ctx:
                    encode(51.5, -0.1, precision)
                self.assertIn(repr(precision), str(ctx.exception))

    def test_bounds_rejects_empty_and_names_bad_character(self) -> None:
        with self.assertRaises(ValueError):
            bounds("")
        with self.assertRaises(ValueError) as ctx:
            bounds("u1a")
        self.assertIn("'a'", str(ctx.exception))


class NeighboursTest(unittest.TestCase):
    def test_eight_distinct_neighbours_of_the_same_length(self) -> None:
        cells = neighbours("gcpvj0")
        self.assertEqual(len(set(cells)), 8)
        self.assertTrue(all(len(c) == 6 and c != "gcpvj0" for c in cells))

    def test_neighbours_cross_the_greenwich_meridian(self) -> None:
        west = encode(51.4779, -0.0005, 6)
        east = encode(51.4779, 0.0005, 6)
        self.assertIn(east, neighbours(west))

    def test_neighbours_wrap_at_the_date_line(self) -> None:
        east_edge = encode(0.0, 179.99, 4)
        self.assertIn(encode(0.0, -179.99, 4), neighbours(east_edge))


class DistanceTest(unittest.TestCase):
    def test_one_degree_of_latitude_is_about_111_km(self) -> None:
        self.assertAlmostEqual(haversine_km(0, 0, 1, 0), 111.19, delta=0.05)

    def test_distance_to_self_is_zero(self) -> None:
        self.assertEqual(haversine_km(51.5, -0.1, 51.5, -0.1), 0.0)


class GeoIndexTest(unittest.TestCase):
    def test_move_within_one_cell_replaces_the_old_point(self) -> None:
        index = GeoIndex(5)
        old, new = (51.50, -0.12), (51.501, -0.12)
        self.assertEqual(encode(*old, 5), encode(*new, 5))
        index.add("driver", *old)
        index.add("driver", *new)
        self.assertEqual(index.nearby(*old, 0), set())
        self.assertEqual(index.nearby(*new, 0), {"driver"})
        self.assertEqual(index.examined, 1)

    def test_move_to_another_cell_drops_the_empty_cell(self) -> None:
        index = GeoIndex(5)
        london, paris = (51.50, -0.12), (48.85, 2.35)
        index.add("driver", *london)
        index.add("driver", *paris)
        self.assertEqual(index.nearby(*london, 1), set())
        self.assertNotIn(encode(*london, 5), index._cells)
        self.assertEqual(index.nearby(*paris, 1), {"driver"})
        index.remove("driver")
        self.assertEqual(index.nearby(*paris, 1), set())
        self.assertFalse(index._cells)

    def test_remove_keeps_other_places_in_the_same_cell(self) -> None:
        index = GeoIndex(5)
        index.add("one", 0, 0)
        index.add("two", 0, 0)
        index.remove("one")
        with self.assertRaises(KeyError):
            index.remove("one")
        self.assertEqual(index.nearby(0, 0, 0), {"two"})

    def test_invalid_move_keeps_the_previous_location(self) -> None:
        index = GeoIndex(5)
        index.add("driver", 0, 0)
        with self.assertRaises(ValueError):
            index.add("driver", 91, 0)
        self.assertEqual(index.nearby(0, 0, 0), {"driver"})

    def test_nine_cell_search_matches_brute_force(self) -> None:
        rng = random.Random(2)
        index, points = GeoIndex(6), []
        for n in range(3000):
            lat, lon = 48.85 + rng.uniform(-0.05, 0.05), 2.35 + rng.uniform(-0.07, 0.07)
            points.append((str(n), lat, lon))
            index.add(str(n), lat, lon)
        for _ in range(30):
            lat, lon = 48.85 + rng.uniform(-0.04, 0.04), 2.35 + rng.uniform(-0.06, 0.06)
            exact = {n for n, p_lat, p_lon in points if haversine_km(lat, lon, p_lat, p_lon) <= 0.5}
            self.assertEqual(index.nearby(lat, lon, 0.5), exact)
            self.assertLess(index.examined, len(points))

    def test_own_cell_only_misses_a_point_just_across_the_edge(self) -> None:
        index = GeoIndex(6)
        index.add("east", 51.4779, 0.0005)
        self.assertEqual(index.nearby(51.4779, -0.0005, 0.2), {"east"})
        self.assertEqual(index.nearby(51.4779, -0.0005, 0.2, include_neighbours=False), set())

    def test_invalid_precision_is_rejected_at_creation(self) -> None:
        for bad_precision in (0, -2, 2.5, 3.0, True, False):
            with self.subTest(precision=bad_precision):
                with self.assertRaises(ValueError) as ctx:
                    GeoIndex(bad_precision)
                self.assertIn(repr(bad_precision), str(ctx.exception))

    def test_randomized_nearby_is_exact_within_cell_limit(self) -> None:
        rng = random.Random(16)
        index, points = GeoIndex(5), []
        for n in range(2500):
            lat = 40.70 + rng.uniform(-0.15, 0.15)
            lon = -74.00 + rng.uniform(-0.15, 0.15)
            points.append((str(n), lat, lon))
            index.add(str(n), lat, lon)
        # Precision 5 cells around 40.7N are about 4.89 km tall and 3.70 km wide.
        for _ in range(40):
            lat = 40.70 + rng.uniform(-0.12, 0.12)
            lon = -74.00 + rng.uniform(-0.12, 0.12)
            lat_min, lat_max, lon_min, lon_max = bounds(encode(lat, lon, 5))
            cell_h = haversine_km(lat_min, lon, lat_max, lon)
            cell_w = haversine_km(lat_max, lon_min, lat_max, lon_max)
            radius = rng.uniform(0.2, min(cell_h, cell_w))
            exact = {n for n, p_lat, p_lon in points
                     if haversine_km(lat, lon, p_lat, p_lon) <= radius}
            self.assertEqual(index.nearby(lat, lon, radius), exact)

    def test_radius_beyond_cell_limit_raises_instead_of_missing_points(self) -> None:
        index = GeoIndex(6)  # cells about 0.61 km tall
        with self.assertRaises(ValueError):
            index.nearby(48.85, 2.35, 2.0)
        # Precision 5 at latitude 70: cells are 4.89 km tall but only 1.67 km wide,
        # so a 4 km search used to silently miss points (issue #75).
        north = GeoIndex(5)
        with self.assertRaises(ValueError):
            north.nearby(70.0, 0.0, 4.0)
        # A radius that fits inside the cell still works.
        north.add("near", 70.0, 0.01)
        self.assertEqual(north.nearby(70.0, 0.0, 1.0), {"near"})

    def test_nearby_handles_date_line_and_poles(self) -> None:
        # Across the 180-degree meridian at precision 4 (cells about 20 km x 39 km).
        dl_index = GeoIndex(4)
        dl_index.add("west-side", 0.0, -179.99)
        dl_index.add("east-side", 0.0, 179.99)
        self.assertEqual(dl_index.nearby(0.0, 179.99, 5.0), {"west-side", "east-side"})
        self.assertEqual(dl_index.nearby(0.0, -179.99, 5.0), {"west-side", "east-side"})

        # Near the poles neighbours() must skip latitudes past +/-90. Precision 1,
        # because finer cells are centimetres wide there and nearby() refuses them.
        pole_index = GeoIndex(1)
        pole_index.add("north", 89.95, 10.0)
        pole_index.add("south", -89.95, -20.0)
        self.assertEqual(pole_index.nearby(89.96, 10.0, 2.0), {"north"})
        self.assertEqual(pole_index.nearby(-89.96, -20.0, 2.0), {"south"})

    def test_invalid_radius_raises_value_error(self) -> None:
        index = GeoIndex(5)
        index.add("a", 0.0, 0.0)
        for bad_radius in (-5.0, float("nan"), float("inf"), float("-inf"), True, False):
            with self.subTest(radius_km=bad_radius):
                with self.assertRaises(ValueError):
                    index.nearby(0.0, 0.0, bad_radius)
        self.assertEqual(index.examined, 0)
        self.assertEqual(index.nearby(0.0, 0.0, 0.0), {"a"})


if __name__ == "__main__":
    unittest.main()
