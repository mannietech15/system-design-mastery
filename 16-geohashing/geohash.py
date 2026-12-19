"""Geohashing: turn a location into a short string so "nearby" becomes "similar prefix".

Finding the restaurants within 1 km of you by measuring the distance to every restaurant on
Earth is far too slow. A *geohash* repeatedly halves the map: is the point in the east or west
half? North or south? Each answer is one bit, and the bits are written in a 32-letter
alphabet. Points close together usually share a long prefix, so an ordinary database index on
the string can find candidates fast.

Reading order:
    1. encode / bounds - point -> geohash, and geohash -> the rectangle (cell) it stands for.
    2. neighbours      - the 8 cells around a cell. Needed because of the edge problem below.
    3. haversine_km    - real distance on a sphere, to filter candidates exactly.
    4. GeoIndex        - points grouped by geohash prefix; search a cell and its neighbours.

Terms used below:
    precision    - number of characters. More characters = smaller cells.
    edge problem - two points can be metres apart but sit in different cells, even cells whose
                   hashes share no prefix at all. Searching one cell misses them.
"""

from __future__ import annotations

import math
from collections import defaultdict

BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"  # no a, i, l, o: they're easy to misread
EARTH_RADIUS_KM = 6371.0


def _validate_precision(precision: int) -> None:
    if not isinstance(precision, int) or isinstance(precision, bool) or precision < 1:
        raise ValueError(f"precision must be a whole number >= 1, got {precision!r}")


def encode(lat: float, lon: float, precision: int) -> str:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"invalid coordinates: {lat}, {lon}")
    _validate_precision(precision)
    lat_range, lon_range = [-90.0, 90.0], [-180.0, 180.0]
    code, bits, value, use_lon = [], 0, 0, True  # bits alternate: longitude first
    while len(code) < precision:
        span, coordinate = (lon_range, lon) if use_lon else (lat_range, lat)
        middle = (span[0] + span[1]) / 2
        value <<= 1
        if coordinate >= middle:
            value |= 1  # upper half
            span[0] = middle
        else:
            span[1] = middle
        use_lon, bits = not use_lon, bits + 1
        if bits == 5:  # every 5 bits make one base32 character
            code.append(BASE32[value])
            bits, value = 0, 0
    return "".join(code)


def bounds(geohash: str) -> tuple[float, float, float, float]:
    """(lat_min, lat_max, lon_min, lon_max) of the cell `geohash` stands for."""
    if not geohash:
        raise ValueError("geohash must not be empty")
    lat_range, lon_range, use_lon = [-90.0, 90.0], [-180.0, 180.0], True
    for char in geohash:
        try:
            value = BASE32.index(char)
        except ValueError:
            raise ValueError(f"invalid geohash character {char!r}") from None
        for shift in range(4, -1, -1):
            span = lon_range if use_lon else lat_range
            middle = (span[0] + span[1]) / 2
            if value >> shift & 1:
                span[0] = middle
            else:
                span[1] = middle
            use_lon = not use_lon
    return lat_range[0], lat_range[1], lon_range[0], lon_range[1]


def neighbours(geohash: str) -> list[str]:
    """The 8 surrounding cells, found by stepping one cell-width from the centre."""
    lat_min, lat_max, lon_min, lon_max = bounds(geohash)
    height, width = lat_max - lat_min, lon_max - lon_min
    centre_lat, centre_lon = (lat_min + lat_max) / 2, (lon_min + lon_max) / 2
    result = []
    for d_lat in (-1, 0, 1):
        for d_lon in (-1, 0, 1):
            lat = centre_lat + d_lat * height
            if (d_lat, d_lon) == (0, 0) or not -90 < lat < 90:
                continue  # skip ourselves, and stepping past a pole
            lon = (centre_lon + d_lon * width + 180) % 360 - 180  # wrap at the date line
            result.append(encode(lat, lon, len(geohash)))
    return result


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance: the shortest path along the Earth's surface."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi, d_lambda = phi2 - phi1, math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


class GeoIndex:
    def __init__(self, precision: int) -> None:
        _validate_precision(precision)
        self.precision = precision
        self._cells: dict[str, dict[str, tuple[float, float]]] = defaultdict(dict)
        self._cell_by_name: dict[str, str] = {}
        self.examined = 0  # candidates distance-checked by the last search

    def add(self, name: str, lat: float, lon: float) -> None:
        """Add a place or move it. Validate first so a bad move keeps the old point."""
        cell = encode(lat, lon, self.precision)
        if name in self._cell_by_name and self._cell_by_name[name] != cell:
            self.remove(name)
        self._cells[cell][name] = (lat, lon)
        self._cell_by_name[name] = cell

    def remove(self, name: str) -> None:
        """Remove a place, raising KeyError if the name is unknown."""
        cell = self._cell_by_name.pop(name)
        del self._cells[cell][name]
        if not self._cells[cell]:
            del self._cells[cell]

    def nearby(self, lat: float, lon: float, radius_km: float,
               include_neighbours: bool = True) -> set[str]:
        """Names within radius_km. Only correct if a cell is at least radius_km across."""
        if isinstance(radius_km, bool) or not math.isfinite(radius_km) or radius_km < 0:
            raise ValueError(f"radius_km must be a finite number >= 0, got {radius_km!r}")
        cell = encode(lat, lon, self.precision)
        lat_min, lat_max, lon_min, lon_max = bounds(cell)
       height = haversine_km(lat_min, lon, lat_max, lon)
           width = haversine_km(lat, lon_min, lat, lon_max)  # narrows towards the poles
        if include_neighbours and radius_km > min(height, width):
            raise ValueError(
                f"radius_km {radius_km} is larger than a precision-{self.precision} cell "
                f"here ({width:.2f} km wide x {height:.2f} km tall), so the search could "
                    f"miss points; use a shorter precision or a smaller radius")
        cells = [cell] + (neighbours(cell) if include_neighbours else [])
        candidates = [point for c in cells for point in self._cells.get(c, {}).items()]
        self.examined = len(candidates)
        return {name for name, (p_lat, p_lon) in candidates
                if haversine_km(lat, lon, p_lat, p_lon) <= radius_km}
