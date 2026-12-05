"""Demo: geohash cell sizes, the edge problem, and nearby search vs scanning everything.

SIMULATION: the points are random locations around London from a seeded generator, standing in
for shops or drivers. Distances are real great-circle distances. Output is the same on every run.
"""

from __future__ import annotations

import os
import random

from geohash import GeoIndex, bounds, encode, haversine_km

LONDON = (51.5074, -0.1278)
POINTS = 50_000
QUERIES = 20
RADIUS_KM = 0.5
PRECISION = 6


def cell_size_km(geohash: str) -> tuple[float, float]:
    lat_min, lat_max, lon_min, lon_max = bounds(geohash)
    width = haversine_km(lat_min, lon_min, lat_min, lon_max)
    height = haversine_km(lat_min, lon_min, lat_max, lon_min)
    return width, height


def main() -> None:
    print("SIMULATION: random points around London stand in for shops; distances are real")
    print()

    print(f"[1/3] Cell size at London's latitude ({LONDON[0]}, {LONDON[1]}):")
    print(f"      {'length':>8}{'geohash':>10}{'cell width x height':>24}")
    for length in range(4, 8):
        code = encode(*LONDON, length)
        width, height = cell_size_km(code)
        print(f"      {length:>8}{code:>10}{f'{width:.2f} km x {height:.2f} km':>24}")
    print()

    west, east = (51.4779, -0.0005), (51.4779, 0.0005)
    hash_w, hash_e = encode(*west, PRECISION), encode(*east, PRECISION)
    shared = len(os.path.commonprefix([hash_w, hash_e]))
    print("[2/3] The edge problem: two points either side of the Greenwich meridian")
    print(f"      {hash_w} and {hash_e}: {haversine_km(*west, *east) * 1000:.0f} m apart, "
          f"shared prefix: {shared} characters")
    print()

    rng = random.Random(42)
    index = GeoIndex(PRECISION)
    points = []
    for n in range(POINTS):
        lat = LONDON[0] + rng.uniform(-0.1, 0.1)
        lon = LONDON[1] + rng.uniform(-0.15, 0.15)
        points.append((f"shop-{n}", lat, lon))
        index.add(f"shop-{n}", lat, lon)
    examined_nine, mismatches, missed_one_cell, total_found = 0, 0, 0, 0
    for _ in range(QUERIES):
        lat = LONDON[0] + rng.uniform(-0.08, 0.08)
        lon = LONDON[1] + rng.uniform(-0.12, 0.12)
        exact = {name for name, p_lat, p_lon in points
                 if haversine_km(lat, lon, p_lat, p_lon) <= RADIUS_KM}
        found = index.nearby(lat, lon, RADIUS_KM)
        examined_nine += index.examined
        mismatches += found != exact
        one_cell = index.nearby(lat, lon, RADIUS_KM, include_neighbours=False)
        missed_one_cell += len(exact - one_cell)
        total_found += len(exact)
    print(f"[3/3] {POINTS:,} shops. {QUERIES} searches for shops within {RADIUS_KM} km "
          f"(geohash length {PRECISION})")
    print(f"      {'method':<30}{'distance checks per search':>28}{'results':>10}")
    print(f"      {'check every shop':<30}{POINTS:>28,}{'exact':>10}")
    print(f"      {'geohash cell + 8 neighbours':<30}{examined_nine // QUERIES:>28,}"
          f"{'exact' if mismatches == 0 else f'{mismatches} wrong':>10}")
    print(f"      only the shops in my own cell, the shortcut, missed {missed_one_cell:,} of "
          f"{total_found:,} real results")
    print()
    checked = f"searching 9 cells checked {examined_nine // QUERIES:,} shops instead of {POINTS:,}"
    if mismatches:
        width, height = cell_size_km(encode(*LONDON, PRECISION))
        print(f"RESULT: {checked}, but {mismatches} of {QUERIES} searches")
        print(f"        came back wrong: a {width:.2f} km x {height:.2f} km cell is too small "
              f"for a {RADIUS_KM} km radius,")
        print("        so the circle reaches past the 8 neighbours. Cells must be at least "
              "radius_km across.")
        return
    print(f"RESULT: {checked} and returned exactly the")
    missed_share = missed_one_cell / total_found
    print(f"        same results. Skipping the neighbours missed {missed_share:.0%} of them, "
          "because nearby")
    print("        points can sit in different cells, even cells with no shared prefix.")

if __name__ == "__main__":
    main()
