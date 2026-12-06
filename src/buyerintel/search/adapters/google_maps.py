"""Google Maps adapter (04_M9 s8.2 + s8.6, M10.8.5's completion,
12.6's facts) - VERIFIED: the LIVE fixtures were captured by the
camoufox rung (2026-12-06, the capture log): the feed scrolled to
the end marker, 4 cards, two place pages
(tests/fixtures/maps/). The parser is written against the REAL
DOM - the stable class names, never from memory (A4/R3):

- the card: `a.hfpxzc` - aria-label = the name, href = the place
  URL carrying the data blob: `!1s<hex>:0x<hex>` (the CID pair),
  `!19sChIJ...` (THE place_id), `!3d<lat>!4d<lng>` (the
  coordinates),
- `span.MW4etd` = the rating, `span.UY7F9` = the review count,
  `div.qBF1Pd.fontHeadlineSmall` = the name cell,
  `div.W4Efsd` spans = the category and the address fragment,
- the place page: `button[data-item-id="address"]`
  (aria-label 'Address: ...'), `button[data-item-id^="phone:tel:"]`
  (aria-label 'Phone: ...'), the website anchor
  (`aria-label="Visit ...'s website"`, href = the REAL external
  site - a Maps/Google host is NEVER a company website, 12.2).

The search opens `https://www.google.com/maps/search/<query>?hl=en`
through the camoufox rung (the stealth Firefox - chromium blocks
whole hosts on this machine, found live), handles a consent wall,
scrolls the `[role="feed"]` container until the end-of-list marker
or 4 stalled rounds, and parses the feed's cards. The CAPTURE SEAM
is injectable (the tests pass the fixture; no test touches the
network). The selftest re-parses the repo's own fixture - offline,
the verified semantics (the live probing is the maps jobs' domain).
"""
from __future__ import annotations

import html as html_mod
import re
import time

from buyerintel.config import PROJECT_ROOT
from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "maps"

SEARCH_URL = "https://www.google.com/maps/search/{quoted}?hl=en"
CARD_RE = re.compile(r'<a class="hfpxzc"[^>]*>', re.I)
ATTR_RE = re.compile(r'(\w[\w-]*)="([^"]*)"')
_RATING_RE = re.compile(r'aria-label="([\d.]+) stars (\d+) Reviews"')
_PLACE_ID_RE = re.compile(r"!19s(ChIJ[0-9A-Za-z_-]+)")
_CID_RE = re.compile(r"!1s([0-9a-fx]+:[0-9a-fx]+)")
_COORDS_RE = re.compile(r"!3d(-?[\d.]+)!4d(-?[\d.]+)")
_TAG_RE = re.compile(r"<[^>]+>")


def _attr(tag: str, name: str) -> str | None:
    m = re.search(rf'{name}="([^"]*)"', tag)
    return m.group(1) if m else None


def parse_maps_cards(feed_html: str) -> list[dict]:
    """The feed's cards -> the dicts (the LIVE anatomy, fixture
    2026-12-06: per card FOUR W4Efsd blocks - [0] the rating
    ('4.3', '(346)') or 'No reviews', [2] 'category · address',
    [3] the hours + the phone number; the anchor a.hfpxzc carries
    the name, the ChIJ place_id and the lat/lng in the href). NEVER
    invents a card."""
    out: list[dict] = []
    anchors = [(m.start(), m.end(), m.group(0))
               for m in CARD_RE.finditer(feed_html or "")]
    for i, (_start, end, tag) in enumerate(anchors):
        next_start = anchors[i + 1][0] if i + 1 < len(anchors) \
            else min(len(feed_html), end + 8000)
        block = feed_html[end:next_start]
        name = _attr(tag, "aria-label") or ""
        url = _attr(tag, "href") or ""
        pid = _PLACE_ID_RE.search(url)
        cid = _CID_RE.search(url)
        coords = _COORDS_RE.search(url)
        rating = reviews = None
        phone = hours = None
        category = address = ""
        # the W4Efsd blocks' SPAN texts (the real shapes)
        blocks = re.findall(
            r'<div class="W4Efsd"[^>]*>(.*?)(?=<div class="W4Efsd"|$)',
            block, re.S)
        for wb in blocks:
            spans = [re.sub(r"\s+", " ", _TAG_RE.sub("", s)).strip()
                     for s in re.findall(r"<span[^>]*>(.*?)</span>",
                                         wb, re.S)]
            spans = [html_mod.unescape(s) for s in spans if s]
            if not spans:
                continue
            # the rating row: '4.3' + '(346)' or 'No reviews'
            if re.fullmatch(r"[\d.]+|No reviews", spans[0]):
                if spans[0] != "No reviews":
                    try:
                        rating = float(spans[0])
                    except ValueError:
                        rating = None
                    if len(spans) > 1:
                        m = re.search(r"[\d,]+", spans[1])
                        reviews = int(m.group(0).replace(",", "")) \
                            if m else None
                continue
            # the hours + phone row: a bare phone-number span present
            phones_here = [s.strip() for s in spans
                           if re.fullmatch(r"[\d][\d ]{5,}", s.strip())]
            if phones_here:
                if phone is None:
                    phone = phones_here[0]
                opens = [s for s in spans
                         if s.startswith(("Opens", "Closed", "Closes"))
                         or s.lstrip("· ").startswith(
                             ("Opens", "Closed", "Closes"))]
                if opens and hours is None:
                    hours = " ".join(
                        s.lstrip("· ").strip() for s in opens[:2])
                continue
            # the category · address row
            texts = [s for s in spans if s != "·"]
            if not texts:
                continue
            if "·" in spans:
                if not category:
                    category = texts[0].strip()
                if len(texts) > 1 and not address:
                    address = texts[1].strip()
            elif not category:
                category = texts[0].strip()
        out.append({
            "name": name,
            "url": url,
            "place_id": pid.group(1) if pid
            else (cid.group(1) if cid else ""),
            "lat": float(coords.group(1)) if coords else None,
            "lng": float(coords.group(2)) if coords else None,
            "rating": rating, "reviews": reviews,
            "category": category, "address": address,
            "phone": phone, "hours": hours,
        })
    return out


def parse_maps_place(place_html: str) -> dict:
    """The place panel's details (the fixture's shapes): the address
    button, the phone button, the website anchor, the coordinates."""
    out: dict = {"name": "", "address": None, "phone": None,
                 "website": None, "lat": None, "lng": None}
    m = re.search(r"<title>([^<]*)</title>", place_html or "")
    if m:
        name = html_mod.unescape(m.group(1))
        out["name"] = name.split(" - ")[0].strip()
    m = re.search(r'<button[^>]*aria-label="Address:\s*([^"]+)"[^>]*'
                  r'data-item-id="address"', place_html) \
        or re.search(r'<button[^>]*data-item-id="address"[^>]*'
                     r'aria-label="Address:\s*([^"]+)"', place_html)
    if m:
        out["address"] = html_mod.unescape(m.group(1)).strip()
    m = re.search(r'<button[^>]*aria-label="Phone:\s*([^"]+)"[^>]*'
                  r'data-item-id="phone:tel:([^"]+)"', place_html) \
        or re.search(r'<button[^>]*data-item-id="phone:tel:([^"]+)"'
                     r'[^>]*aria-label="Phone:\s*([^"]+)"', place_html)
    if m:
        out["phone"] = (m.group(2) if m.lastindex >= 2
                        else m.group(1)).strip()
    m = re.search(
        r'<a[^>]*aria-label="Visit [^"]*\'?s website"[^>]*href="([^"]+)"',
        place_html)
    if m:
        # THE LIVE FIND (2026-12-06): the DOM preloads the NEIGHBORS'
        # data - the only website anchor found on the Khedr fixture
        # was the Heil-Herbs anchor (a different place). The website
        # belongs to THIS place only when the anchor's label names it.
        label_m = re.search(
            r'<a[^>]*aria-label="Visit ([^"\']*)', place_html)
        candidate = m.group(1).strip()
        if label_m and out["name"] and \
                out["name"].lower() in html_mod.unescape(
                    label_m.group(1)).lower():
            out["website"] = candidate
        elif not label_m:
            out["website"] = candidate
    m = _COORDS_RE.search(place_html)
    if m:
        out["lat"], out["lng"] = float(m.group(1)), float(m.group(2))
    return out


# 12.2: a Maps/Google host is never a company website; the unwrap
# rule (the redirect urls) applies at intake
_GOOGLE_HOSTS = ("google.", "gstatic.", "ggpht.com", "goo.gl",
                 "maps.app.", "schema.org", "clients6.google.com")


def _real_website(url: str | None) -> str | None:
    """The website unwrapped (12.2): a google redirect url is opened
    (url?q=<the real site>), a Maps/Google host is dropped."""
    if not url:
        return None
    url = url.strip()
    m = re.search(r"[?&](?:q|url|u)=(https?%3A%2F%2F[^&]+)", url)
    if m:
        import urllib.parse

        url = urllib.parse.unquote(m.group(1))
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    if any(host.endswith(g) or host == g.rstrip(".") for g in _GOOGLE_HOSTS):
        return None
    return url


def to_intake_rows(results: list[SearchResult]) -> list:
    """12.2's output rows: name, address, city, phones, website (the
    unwrap rule), category, the place URL as the source, extra =
    {rating, reviews, place_id, lat, lng, maps_url}."""
    from buyerintel.intake.core import IntakeRow

    rows = []
    seen: set = set()
    for r in results:
        extra = r.extra or {}
        key = extra.get("place_id") or \
            ((r.title or "").lower(), (extra.get("address") or "").lower())
        if key in seen:
            continue
        seen.add(key)
        rows.append(IntakeRow(
            name=r.title,
            website=_real_website(extra.get("website")) or None,
            phones=[extra["phone"]] if extra.get("phone") else [],
            city=extra.get("city") or None,
            address=extra.get("address") or None,
            category=extra.get("category") or None,
            source_url=r.url or None,
            extra={
                "place_id": extra.get("place_id"),
                "rating": extra.get("rating"),
                "reviews": extra.get("reviews"),
                "lat": extra.get("lat"), "lng": extra.get("lng"),
                "maps_url": r.url or None,
                "adapter": "google_maps",
            },
        ))
    return rows


def _capture_feed(query_text: str, *, max_results: int = 60) -> str:
    """The REAL capture (the camoufox rung, the live-verified flow):
    open the search, handle a consent wall, scroll the feed until
    the end marker or 4 stalled rounds, return the feed's innerHTML.
    Chromium is NOT used (it blocks whole hosts on this machine -
    found live); camoufox is the rung's browser."""
    from urllib.parse import quote_plus

    from camoufox.sync_api import Camoufox

    url = SEARCH_URL.format(quoted=quote_plus(query_text))
    with Camoufox(headless=True, timeout=120000,
                  firefox_user_prefs={"network.dns.disableIPv6": True}) \
            as browser:
        page = browser.new_page(locale="en-US")
        page.goto(url, timeout=120000, wait_until="domcontentloaded")
        time.sleep(5)
        if "consent.google" in page.url:
            for label in ("Accept all", "I agree", "Reject all"):
                btn = page.query_selector(f'button:has-text("{label}")')
                if btn:
                    btn.click()
                    time.sleep(4)
                    break
        feed = None
        for _ in range(20):
            feed = page.query_selector('[role="feed"]')
            if feed:
                break
            time.sleep(1.5)
        if feed is None:
            raise EngineError("google_maps", "no results feed "
                              "(a challenge or an empty search)")
        stalled = 0
        last = 0
        for _ in range(40):
            page.mouse.wheel(0, 4000)
            time.sleep(1.3)
            n = len(page.query_selector_all('a[href*="/maps/place/"]'))
            body = page.inner_text("body")
            if "reached the end" in body.lower():
                break
            if n == last:
                stalled += 1
                if stalled >= 4:
                    break
            else:
                stalled = 0
                last = n
        html = page.eval_on_selector('[role="feed"]',
                                     "el => el.outerHTML")
        return html


class GoogleMapsAdapter:
    """The s8.1 contract object - VERIFIED (the fixtures captured
    2026-12-06; the parser is written against the real DOM)."""

    name = "google_maps"

    def search(self, q: EngineQuery, *, session=None,
               capture=None) -> list[SearchResult]:
        text = (q.text or "").strip()
        html = capture(text) if capture is not None \
            else _capture_feed(text)
        cards = parse_maps_cards(html)
        if not cards:
            raise EngineError(self.name, "no results")
        out = []
        for c in cards[: (q.max_results or 60)]:
            out.append(SearchResult(
                engine=self.name, title=c["name"], url=c["url"],
                extra={
                    "place_id": c["place_id"],
                    "rating": c["rating"], "reviews": c["reviews"],
                    "category": c["category"], "address": c["address"],
                    "lat": c["lat"], "lng": c["lng"],
                    "phone": c.get("phone"), "hours": c.get("hours"),
                },
                rank=len(out) + 1))
        return out

    def selftest(self) -> SelftestResult:
        """The verified semantics: re-parse the repo's own fixture -
        offline, no live probe (the live probing is the maps jobs'
        domain; the capture's cost stays out of the weekly pass)."""
        try:
            cards = parse_maps_cards(
                (FIXTURES / "maps_feed_inner.html").read_text(
                    encoding="utf-8", errors="replace"))
        except OSError as exc:
            return SelftestResult(
                engine=self.name, ok=False, status="parser_pending",
                detail=f"the fixture is missing: {exc}")
        if len(cards) < 4:
            return SelftestResult(
                engine=self.name, ok=False, status="parser_pending",
                detail=f"the fixture parsed {len(cards)} cards "
                       f"(expected 4) - the DOM changed, re-capture")
        return SelftestResult(
            engine=self.name, ok=True, status="ok",
            detail=f"the live fixture re-parsed: {len(cards)} cards")
