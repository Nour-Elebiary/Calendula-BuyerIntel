"""Country normalization tests (04_M9 s5.2 item 5, task M9.1.4).

`normalize_country` maps free-text country values to the stored format found
by the M9.1.2 inspection (full English country names). Unknown values return
None (the caller stores them raw and flags `country_unrecognized` in needs).
The task requires a table of at least 60 positive aliases and 25 negative
cases.
"""
from __future__ import annotations

import pytest

from buyerintel.resolve.countries import normalize_country

# (input, expected canonical full English name) - 60+ aliases required.
POSITIVE = [
    # the aliases the spec names explicitly (s5.2 item 5)
    ("UK", "United Kingdom"),
    ("usa", "United States"),
    ("U.S.A.", "United States"),
    ("Holland", "Netherlands"),
    ("Deutschland", "Germany"),
    ("Turkiye", "Turkiye"),
    ("Turkey", "Turkiye"),
    ("Czechia", "Czechia"),
    ("South Korea", "South Korea"),
    ("Korea Republic", "South Korea"),
    ("Republic of Korea", "South Korea"),
    ("Russian Federation", "Russia"),
    ("UAE", "United Arab Emirates"),
    ("Viet Nam", "Vietnam"),
    ("Cote d'Ivoire", "Cote d'Ivoire"),
    # accent / case / whitespace robustness
    ("Côte d'Ivoire", "Cote d'Ivoire"),
    ("Ivory Coast", "Cote d'Ivoire"),
    ("TÜRKIYE", "Turkiye"),
    ("  GERMANY  ", "Germany"),
    ("España", "Spain"),
    ("the netherlands", "Netherlands"),
    # full names normalize to themselves
    ("Germany", "Germany"), ("France", "France"), ("Italy", "Italy"),
    ("Spain", "Spain"), ("Poland", "Poland"), ("Greece", "Greece"),
    ("India", "India"), ("China", "China"), ("Japan", "Japan"),
    ("Austria", "Austria"), ("Belgium", "Belgium"), ("Denmark", "Denmark"),
    ("Sweden", "Sweden"), ("Finland", "Finland"), ("Norway", "Norway"),
    ("Switzerland", "Switzerland"), ("Ireland", "Ireland"),
    ("Portugal", "Portugal"), ("Romania", "Romania"), ("Bulgaria", "Bulgaria"),
    ("Hungary", "Hungary"), ("Slovakia", "Slovakia"), ("Croatia", "Croatia"),
    ("Serbia", "Serbia"), ("Ukraine", "Ukraine"), ("Russia", "Russia"),
    ("Canada", "Canada"), ("Mexico", "Mexico"), ("Brazil", "Brazil"),
    ("Argentina", "Argentina"), ("Chile", "Chile"), ("Peru", "Peru"),
    ("Colombia", "Colombia"), ("Egypt", "Egypt"), ("Morocco", "Morocco"),
    ("Tunisia", "Tunisia"), ("South Africa", "South Africa"),
    ("Nigeria", "Nigeria"), ("Ghana", "Ghana"), ("Kenya", "Kenya"),
    ("Ethiopia", "Ethiopia"), ("Saudi Arabia", "Saudi Arabia"),
    ("Qatar", "Qatar"), ("Kuwait", "Kuwait"), ("Oman", "Oman"),
    ("Jordan", "Jordan"), ("Lebanon", "Lebanon"), ("Israel", "Israel"),
    ("Pakistan", "Pakistan"), ("Bangladesh", "Bangladesh"),
    ("Sri Lanka", "Sri Lanka"), ("Thailand", "Thailand"),
    ("Indonesia", "Indonesia"), ("Malaysia", "Malaysia"),
    ("Singapore", "Singapore"), ("Philippines", "Philippines"),
    ("Taiwan", "Taiwan"), ("Hong Kong", "Hong Kong"),
    ("Australia", "Australia"), ("New Zealand", "New Zealand"),
    # ISO-3 codes
    ("DEU", "Germany"), ("FRA", "France"), ("ITA", "Italy"), ("ESP", "Spain"),
    ("GBR", "United Kingdom"), ("NLD", "Netherlands"), ("POL", "Poland"),
    ("GRC", "Greece"), ("IND", "India"), ("CHN", "China"), ("JPN", "Japan"),
    ("TUR", "Turkiye"), ("CZE", "Czechia"), ("KOR", "South Korea"),
    ("RUS", "Russia"), ("ARE", "United Arab Emirates"), ("VNM", "Vietnam"),
    ("CIV", "Cote d'Ivoire"), ("USA", "United States"), ("AUT", "Austria"),
    # further common aliases seen in trade data
    ("Great Britain", "United Kingdom"), ("England", "United Kingdom"),
    ("Scotland", "United Kingdom"), ("Wales", "United Kingdom"),
    ("America", "United States"), ("United States of America", "United States"),
    ("PRC", "China"), ("People's Republic of China", "China"),
    ("Brasil", "Brazil"), ("KSA", "Saudi Arabia"), ("Emirates",
    "United Arab Emirates"), ("Czech Republic", "Czechia"),
    ("Bosnia", "Bosnia and Herzegovina"), ("Bosnia-Herzegovina",
    "Bosnia and Herzegovina"), ("Burma", "Myanmar"), ("Macedonia",
    "North Macedonia"), ("Korea DPR", "North Korea"), ("DPRK", "North Korea"),
]

# Values that are NOT a country and must return None - 25+ required.
NEGATIVE = [
    "", "   ", None,
    "n/a", "na", "tbd", "test", "-", "?", "unknown",
    "Europe", "EU", "EMEA", "APAC", "asia", "africa",
    "worldwide", "global", "international", "overseas", "ausland",
    "various", "multiple", "other", "balkan", "benelux", "nordic",
    "123", "xx", "qq", "korea",                       # bare 'korea' is ambiguous
]


def test_table_minimums():
    """The task requires 60+ positive aliases and 25+ negative cases."""
    assert len(POSITIVE) >= 60
    assert len(NEGATIVE) >= 25


@pytest.mark.parametrize(("value", "expected"), POSITIVE)
def test_positive(value, expected):
    assert normalize_country(value) == expected, value


@pytest.mark.parametrize("value", NEGATIVE)
def test_negative(value):
    assert normalize_country(value) is None, repr(value)


def test_every_canonical_name_normalizes_to_itself():
    """Round-trip: each canonical name maps to itself in any case."""
    canonicals = {expected for _, expected in POSITIVE}
    assert len(canonicals) >= 40
    for name in canonicals:
        assert normalize_country(name) == name
        assert normalize_country(name.upper()) == name
        assert normalize_country(name.lower()) == name


def test_only_digits_and_blank_after_strip():
    assert normalize_country("  123  ") is None
    assert normalize_country("\t\n") is None
