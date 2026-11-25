"""Country normalization (04_M9 s5.2 item 5, task M9.1.4).

`normalize_country` maps free-text country values to the stored format found
by the s4.4 inspection (DECISIONS, task M9.1.2): full English country names
("Germany", "Italy", ...). The built-in table holds the ISO short names plus
common aliases (UK, USA, U.S.A., Holland, Deutschland, Turkiye, Czechia,
South Korea, Korea Republic, Russian Federation, UAE, Viet Nam,
Cote d'Ivoire). Unknown values return None - the caller stores them raw and
flags `country_unrecognized` in `needs`.

ISO-3166 alpha-2 codes are deliberately NOT accepted: many are common words
("NO", "AT", "BE", "IT") and would silently convert prose into countries.
ISO-3 alpha-3 codes are unambiguous and accepted.
"""
from __future__ import annotations

import unicodedata

# Characters that vanish entirely (so "U.S.A." -> "usa") or become spaces
# (so "Bosnia-Herzegovina" -> "bosnia herzegovina").
_VANISH = set(".,;:'’`")
_SPACE = set("-–—/()[]")

# (canonical full English name, [input aliases beyond the name itself])
_ENTRIES: list[tuple[str, list[str]]] = [
    # Europe
    ("Germany", ["DEU", "deutschland"]),
    ("France", ["FRA"]),
    ("Italy", ["ITA"]),
    ("Spain", ["ESP", "espana"]),
    ("Portugal", ["PRT"]),
    ("Netherlands", ["NLD", "holland", "the netherlands"]),
    ("Belgium", ["BEL"]),
    ("Luxembourg", ["LUX"]),
    ("Austria", ["AUT", "oesterreich"]),
    ("Switzerland", ["CHE"]),
    ("Ireland", ["IRL", "republic of ireland"]),
    ("United Kingdom", ["GBR", "uk", "great britain", "britain", "england",
                        "scotland", "wales", "northern ireland"]),
    ("Denmark", ["DNK"]),
    ("Sweden", ["SWE"]),
    ("Norway", ["NOR"]),
    ("Finland", ["FIN"]),
    ("Iceland", ["ISL"]),
    ("Poland", ["POL"]),
    ("Czechia", ["CZE", "czech republic", "tschechien"]),
    ("Slovakia", ["SVK"]),
    ("Hungary", ["HUN"]),
    ("Romania", ["ROU", "rumania"]),
    ("Bulgaria", ["BGR"]),
    ("Greece", ["GRC", "hellas"]),
    ("Croatia", ["HRV"]),
    ("Slovenia", ["SVN"]),
    ("Serbia", ["SRB"]),
    ("Bosnia and Herzegovina", ["BIH", "bosnia", "bosnia herzegovina"]),
    ("North Macedonia", ["MKD", "macedonia", "fyrom"]),
    ("Montenegro", ["MNE"]),
    ("Albania", ["ALB"]),
    ("Estonia", ["EST"]),
    ("Latvia", ["LVA"]),
    ("Lithuania", ["LTU"]),
    ("Belarus", ["BLR"]),
    ("Ukraine", ["UKR"]),
    ("Moldova", ["MDA"]),
    ("Malta", ["MLT"]),
    ("Cyprus", ["CYP"]),
    ("Russia", ["RUS", "russian federation"]),
    ("Turkiye", ["TUR", "turkey", "turkei"]),
    ("Georgia", ["GEO"]),
    ("Armenia", ["ARM"]),
    ("Azerbaijan", ["AZE"]),
    # Americas
    ("United States", ["USA", "us", "united states of america", "america"]),
    ("Canada", ["CAN"]),
    ("Mexico", ["MEX"]),
    ("Brazil", ["BRA", "brasil"]),
    ("Argentina", ["ARG"]),
    ("Chile", ["CHL"]),
    ("Peru", ["PER"]),
    ("Colombia", ["COL"]),
    ("Ecuador", ["ECU"]),
    ("Venezuela", ["VEN"]),
    ("Uruguay", ["URY"]),
    ("Paraguay", ["PRY"]),
    ("Bolivia", ["BOL"]),
    ("Dominican Republic", ["DOM"]),
    ("Costa Rica", ["CRI"]),
    ("Panama", ["PAN"]),
    ("Guatemala", ["GTM"]),
    ("Honduras", ["HND"]),
    ("Nicaragua", ["NIC"]),
    ("El Salvador", ["SLV"]),
    ("Cuba", ["CUB"]),
    ("Jamaica", ["JAM"]),
    # Asia and the Middle East
    ("China", ["CHN", "prc", "peoples republic of china", "mainland china"]),
    ("Hong Kong", ["HKG"]),
    ("Taiwan", ["TWN", "chinese taipei"]),
    ("Japan", ["JPN"]),
    ("South Korea", ["KOR", "korea republic", "republic of korea"]),
    ("North Korea", ["PRK", "korea dpr", "dprk",
                     "democratic peoples republic of korea"]),
    ("India", ["IND"]),
    ("Pakistan", ["PAK"]),
    ("Bangladesh", ["BGD"]),
    ("Sri Lanka", ["LKA"]),
    ("Nepal", ["NPL"]),
    ("Vietnam", ["VNM", "viet nam"]),
    ("Thailand", ["THA"]),
    ("Indonesia", ["IDN"]),
    ("Malaysia", ["MYS"]),
    ("Singapore", ["SGP"]),
    ("Philippines", ["PHL"]),
    ("Myanmar", ["MMR", "burma"]),
    ("Cambodia", ["KHM"]),
    ("Laos", ["LAO"]),
    ("United Arab Emirates", ["ARE", "uae", "emirates"]),
    ("Saudi Arabia", ["SAU", "ksa"]),
    ("Qatar", ["QAT"]),
    ("Kuwait", ["KWT"]),
    ("Oman", ["OMN"]),
    ("Bahrain", ["BHR"]),
    ("Jordan", ["JOR"]),
    ("Lebanon", ["LBN"]),
    ("Israel", ["ISR"]),
    ("Syria", ["SYR"]),
    ("Iraq", ["IRQ"]),
    ("Iran", ["IRN"]),
    ("Afghanistan", ["AFG"]),
    ("Kazakhstan", ["KAZ"]),
    ("Uzbekistan", ["UZB"]),
    ("Turkmenistan", ["TKM"]),
    ("Kyrgyzstan", ["KGZ"]),
    ("Tajikistan", ["TJK"]),
    # Africa
    ("Egypt", ["EGY"]),
    ("Morocco", ["MAR"]),
    ("Tunisia", ["TUN"]),
    ("Algeria", ["DZA"]),
    ("Libya", ["LBY"]),
    ("South Africa", ["ZAF"]),
    ("Nigeria", ["NGA"]),
    ("Ghana", ["GHA"]),
    ("Kenya", ["KEN"]),
    ("Ethiopia", ["ETH"]),
    ("Tanzania", ["TZA"]),
    ("Uganda", ["UGA"]),
    ("Senegal", ["SEN"]),
    ("Cote d'Ivoire", ["CIV", "ivory coast", "cote divoire"]),
    ("Cameroon", ["CMR"]),
    ("Mozambique", ["MOZ"]),
    ("Zimbabwe", ["ZWE"]),
    ("Zambia", ["ZMB"]),
    ("Rwanda", ["RWA"]),
    # Oceania
    ("Australia", ["AUS"]),
    ("New Zealand", ["NZL"]),
]


def _key(value: str) -> str:
    """Fold a country value to its lookup key.

    Casefold, NFKD-decompose and drop combining marks (accents), drop dots
    and apostrophes, turn separators into spaces, collapse whitespace.
    Both table keys and lookups go through this function, so they always
    agree.
    """
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    out = []
    for ch in no_accents:
        if ch.isspace() or ch in _SPACE:
            out.append(" ")
        elif ch in _VANISH:
            continue
        elif ch.isalnum():
            out.append(ch)
        else:
            out.append(" ")
    return " ".join("".join(out).split())


_ALIASES: dict[str, str] = {}
for _canonical, _aliases in _ENTRIES:
    for _alias in [_canonical, *_aliases]:
        _ALIASES.setdefault(_key(_alias), _canonical)


def normalize_country(text: str | None) -> str | None:
    """Normalize a free-text country to the stored format (full English name).

    Returns None for empty/blank input and for values not in the built-in
    table; the caller stores those raw and flags `country_unrecognized`
    in `needs` (s5.2 item 5).
    """
    if not text:
        return None
    return _ALIASES.get(_key(text))


# Canonical full name -> ISO-3166 alpha-2. NOT part of the alias lookup
# (alpha-2 codes are refused as input on purpose); used as the phonenumbers
# region hint when parsing phone numbers (s5.2 item 4).
_ISO2: dict[str, str] = {
    "Germany": "DE", "France": "FR", "Italy": "IT", "Spain": "ES",
    "Portugal": "PT", "Netherlands": "NL", "Belgium": "BE", "Luxembourg": "LU",
    "Austria": "AT", "Switzerland": "CH", "Ireland": "IE",
    "United Kingdom": "GB", "Denmark": "DK", "Sweden": "SE", "Norway": "NO",
    "Finland": "FI", "Iceland": "IS", "Poland": "PL", "Czechia": "CZ",
    "Slovakia": "SK", "Hungary": "HU", "Romania": "RO", "Bulgaria": "BG",
    "Greece": "GR", "Croatia": "HR", "Slovenia": "SI", "Serbia": "RS",
    "Bosnia and Herzegovina": "BA", "North Macedonia": "MK",
    "Montenegro": "ME", "Albania": "AL", "Estonia": "EE", "Latvia": "LV",
    "Lithuania": "LT", "Belarus": "BY", "Ukraine": "UA", "Moldova": "MD",
    "Malta": "MT", "Cyprus": "CY", "Russia": "RU", "Turkiye": "TR",
    "Georgia": "GE", "Armenia": "AM", "Azerbaijan": "AZ",
    "United States": "US", "Canada": "CA", "Mexico": "MX", "Brazil": "BR",
    "Argentina": "AR", "Chile": "CL", "Peru": "PE", "Colombia": "CO",
    "Ecuador": "EC", "Venezuela": "VE", "Uruguay": "UY", "Paraguay": "PY",
    "Bolivia": "BO", "Dominican Republic": "DO", "Costa Rica": "CR",
    "Panama": "PA", "Guatemala": "GT", "Honduras": "HN", "Nicaragua": "NI",
    "El Salvador": "SV", "Cuba": "CU", "Jamaica": "JM",
    "China": "CN", "Hong Kong": "HK", "Taiwan": "TW", "Japan": "JP",
    "South Korea": "KR", "North Korea": "KP", "India": "IN",
    "Pakistan": "PK", "Bangladesh": "BD", "Sri Lanka": "LK", "Nepal": "NP",
    "Vietnam": "VN", "Thailand": "TH", "Indonesia": "ID", "Malaysia": "MY",
    "Singapore": "SG", "Philippines": "PH", "Myanmar": "MM", "Cambodia": "KH",
    "Laos": "LA", "United Arab Emirates": "AE", "Saudi Arabia": "SA",
    "Qatar": "QA", "Kuwait": "KW", "Oman": "OM", "Bahrain": "BH",
    "Jordan": "JO", "Lebanon": "LB", "Israel": "IL", "Syria": "SY",
    "Iraq": "IQ", "Iran": "IR", "Afghanistan": "AF", "Kazakhstan": "KZ",
    "Uzbekistan": "UZ", "Turkmenistan": "TM", "Kyrgyzstan": "KG",
    "Tajikistan": "TJ", "Egypt": "EG", "Morocco": "MA", "Tunisia": "TN",
    "Algeria": "DZ", "Libya": "LY", "South Africa": "ZA", "Nigeria": "NG",
    "Ghana": "GH", "Kenya": "KE", "Ethiopia": "ET", "Tanzania": "TZ",
    "Uganda": "UG", "Senegal": "SN", "Cote d'Ivoire": "CI",
    "Cameroon": "CM", "Mozambique": "MZ", "Zimbabwe": "ZW", "Zambia": "ZM",
    "Rwanda": "RW", "Australia": "AU", "New Zealand": "NZ",
}


def country_to_iso2(name: str | None) -> str | None:
    """ISO-3166 alpha-2 for a canonical (or aliased) country name, or None."""
    if not name:
        return None
    canonical = normalize_country(name) or name
    return _ISO2_BY_KEY.get(_key(canonical))


_ISO2_BY_KEY: dict[str, str] = {_key(name): code for name, code in _ISO2.items()}
