"""geo/cities.py - the city loader (05_M10 12.3, M10.A.9).

`load_cities(iso2, min_population)` reads `data/geo/cities_<ISO2>.csv`
- the file `buyerintel geo-sync --country <ISO3>` builds from the free
GeoNames dump (M10.8.1; the download itself is NOT this module - the
loader reads the KEPT columns only: name, ascii name, latitude,
longitude, population, admin1).

A MISSING file is an empty list with a log line - the plan reports
the country as pending geo-sync, never invented data (A4/R13).
"""
from __future__ import annotations

import csv
import logging
from dataclasses import dataclass
from pathlib import Path

from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

GEO_DIR = PROJECT_ROOT / "data" / "geo"


@dataclass(frozen=True)
class City:
    name: str
    ascii_name: str
    lat: float
    lng: float
    population: int
    admin1: str


def cities_path(iso2: str, *, data_dir: Path | None = None) -> Path:
    base = data_dir or GEO_DIR
    return base / f"cities_{iso2.upper()}.csv"


def load_cities(iso2: str, *, min_population: int = 100_000,
                data_dir: Path | None = None) -> list[City]:
    """The cities of one ISO-2 country above the population floor,
    largest first. A missing or corrupt file is an empty list (the
    plan's honest 'pending geo-sync')."""
    path = cities_path(iso2, data_dir=data_dir)
    if not path.is_file():
        log.info("cities file missing: %s (pending geo-sync, M10.8.1)",
                 path)
        return []
    out: list[City] = []
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                try:
                    city = City(
                        name=row["name"], ascii_name=row["ascii_name"],
                        lat=float(row["lat"]), lng=float(row["lng"]),
                        population=int(float(row["population"])),
                        admin1=row.get("admin1") or "")
                except (KeyError, TypeError, ValueError):
                    continue          # a broken row is skipped, never fatal
                if city.population >= min_population:
                    out.append(city)
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("cities file unreadable (%s): %s", path, exc)
        return []
    out.sort(key=lambda c: -c.population)
    return out
