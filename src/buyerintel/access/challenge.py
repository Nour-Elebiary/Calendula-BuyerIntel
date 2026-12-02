"""access/challenge.py - the challenge detector (05_M10 section 9.1,
task M10.4.3): `detect(url, status, headers, html) -> Challenge | None`
plus one extraction function per widget kind.

Rules the code follows:

- Detection is CHEAP (string checks over the first ~8 KB of html, a
  couple of small regexes) and OFFLINE - no network, ever.
- The signals are 9.1's; for the four widget kinds they are CONFIRMED
  against the M10.4.2 fixtures (the vendors' documented markup, captured
  2026-12-02) and the sitekeys come from the extraction functions tested
  on those fixtures. The remaining kinds (cloudflare_interstitial,
  google_sorry, yandex_smartcaptcha, consent_wall, rate_limit_page,
  generic_image_captcha) carry 9.1's named signals as HYPOTHESES -
  pending_fixture in config/challenge_kinds.yaml; real captures (M10.6)
  may correct them.
- `baidu_verify` has NO detector: 9.1 names no concrete marker and
  inventing one from memory would break A4; such pages fall through to
  the coarse fallback.
- The coarse `looks_blocked(status, html)` in enrich/fetch.py stays as
  the fallback and maps to kind `challenge_unknown` (low confidence).
- Callers (the ladder wiring in enrich/fetch.py, the AccessClient in
  section 10) must run this on EVERY response BEFORE it is cached;
  a page with a challenge is never cached.
"""
from __future__ import annotations

import re

from buyerintel.access.types import Challenge

# detection reads at most the first 8 KB (9.1: cheap)
_HEAD = 8192

# 9.1's accept list for consent walls (verbatim from the spec table)
_ACCEPT_TEXTS = [
    "accept all", "i agree",            # English
    "alle akzeptieren",                 # German
    "tout accepter",                    # French
    "aceptar todo",                     # Spanish
    "accetta tutto",                    # Italian
    "kabul et",                         # Turkish
    "принять все",                      # Russian
    "全部接受",                          # Chinese
]

# reCAPTCHA's hosts (the fixtures + 9.1's named iframe URL)
_RECAPTCHA_HOSTS = ("www.google.com", "www.recaptcha.net")


def _tags(html: str):
    """The opening tags of the head of the html (cheap, no parser)."""
    return re.findall(r"<[a-zA-Z]+[^>]*>", html[:_HEAD])


def _tag_with(html: str, needle: str) -> str | None:
    """The first tag whose text contains `needle` (e.g. a div with class
    g-recaptcha) - attribute order independent."""
    for tag in _tags(html):
        if needle in tag:
            return tag
    return None


def _data_sitekey(tag: str) -> str | None:
    m = re.search(r'data-sitekey\s*=\s*["\']([^"\']+)["\']', tag)
    return m.group(1) if m else None


# ------------------------------------------------------- extraction (9.1)

def extract_recaptcha_v2(html: str) -> tuple[str | None, str | None]:
    """reCAPTCHA v2 -> (sitekey, data_s). The g-recaptcha tag's
    data-sitekey, else the anchor iframe's k= parameter (9.1's two named
    routes); data_s from a hidden input named data-s (the solver's
    'sometimes a data-s value')."""
    tag = _tag_with(html, "g-recaptcha")
    sitekey = _data_sitekey(tag) if tag else None
    if sitekey is None:
        m = re.search(r"recaptcha/api2/anchor\?[^>]*?[?&]k=([\w-]+)",
                      html[:_HEAD])
        if m:
            sitekey = m.group(1)
    m = re.search(
        r'<input[^>]*name\s*=\s*["\']data-s["\'][^>]*>', html[:_HEAD])
    data_s = None
    if m:
        vm = re.search(r'value\s*=\s*["\']([^"\']*)["\']', m.group(0))
        data_s = vm.group(1) if vm else None
    return sitekey, data_s


def extract_recaptcha_v3(html: str) -> tuple[str | None, str | None]:
    """reCAPTCHA v3 -> (sitekey, action). The sitekey is the api.js
    render= parameter (the v3 doc's load shape); the action from
    data-action or grecaptcha.execute('KEY', {action: '...'})."""
    m = re.search(r"recaptcha/api\.js\?render=([\w-]+)", html[:_HEAD])
    sitekey = m.group(1) if m else None
    action = None
    m = re.search(r'data-action\s*=\s*["\']([^"\']+)["\']', html[:_HEAD])
    if m:
        action = m.group(1)
    else:
        m = re.search(r"grecaptcha\.execute\([^)]*action\s*:\s*['\"]"
                      r"([\w/]+)['\"]", html[:_HEAD])
        if m:
            action = m.group(1)
    return sitekey, action


def extract_hcaptcha(html: str) -> str | None:
    """hCaptcha -> the h-captcha tag's data-sitekey."""
    tag = _tag_with(html, "h-captcha")
    return _data_sitekey(tag) if tag else None


def extract_turnstile(html: str) -> str | None:
    """Turnstile -> the cf-turnstile tag's data-sitekey."""
    tag = _tag_with(html, "cf-turnstile")
    return _data_sitekey(tag) if tag else None


def extract_google_sorry(html: str) -> tuple[str | None, dict]:
    """google_sorry -> (sitekey, hidden fields). 9.1: 'the page carries a
    reCAPTCHA widget inside a form that posts back to a /sorry/
    address'; the solver needs the form's hidden fields (including any
    data-s value). No fixture yet (pending_fixture) - conservative: the
    sitekey via extract_recaptcha_v2's routes, the hidden fields from
    the FIRST form whose action contains /sorry/."""
    head = html[:_HEAD]
    sitekey, data_s = extract_recaptcha_v2(head)
    hidden: dict = {}
    m = re.search(r'<form[^>]*action\s*=\s*["\'][^"\']*?/sorry/[^>]*>',
                  head)
    if m:
        for tag in re.findall(r"<input[^>]*>", head):
            if "hidden" not in tag:
                continue
            nm = re.search(r'name\s*=\s*["\']([^"\']+)["\']', tag)
            vm = re.search(r'value\s*=\s*["\']([^"\']*)["\']', tag)
            if nm:
                hidden[nm.group(1)] = vm.group(1) if vm else ""
    if data_s:
        hidden["data-s"] = data_s
    return sitekey, hidden


# ------------------------------------------------------------- detection

def _detect_widget_kinds(url: str, html: str) -> Challenge | None:
    """The four widget kinds (fixture-confirmed signal order: v3's
    render= script is checked BEFORE v2's g-recaptcha branch - the v3
    doc's own example carries both)."""
    # recaptcha_v3: api.js?render=<sitekey> (9.1; the v3 doc's load shape)
    sitekey, action = extract_recaptcha_v3(html)
    if sitekey is not None:
        return Challenge(
            kind="recaptcha_v3", page_url=url, sitekey=sitekey,
            extra={"action": action} if action else {},
            evidence=["recaptcha/api.js?render="], confidence=0.9)
    # recaptcha_v2
    sitekey, data_s = extract_recaptcha_v2(html)
    if sitekey is not None:
        return Challenge(
            kind="recaptcha_v2", page_url=url, sitekey=sitekey,
            extra={"data_s": data_s} if data_s else {},
            evidence=["g-recaptcha"], confidence=0.9)
    # hcaptcha
    sitekey = extract_hcaptcha(html)
    if sitekey is not None and "hcaptcha.com" in html[:_HEAD]:
        return Challenge(kind="hcaptcha", page_url=url, sitekey=sitekey,
                         evidence=["h-captcha"], confidence=0.9)
    # turnstile
    sitekey = extract_turnstile(html)
    if sitekey is not None and "challenges.cloudflare.com/turnstile" \
            in html[:_HEAD]:
        return Challenge(kind="cloudflare_turnstile", page_url=url,
                         sitekey=sitekey,
                         evidence=["cf-turnstile"], confidence=0.9)
    # yandex_smartcaptcha (9.1's named markers; pending_fixture)
    yandex_tag = _tag_with(html, "smart-captcha")
    if yandex_tag is None and "smartcaptcha.yandexcloud.net" in html[:_HEAD]:
        yandex_tag = ""
    sitekey = _data_sitekey(yandex_tag) if yandex_tag else None
    if sitekey is not None:
        return Challenge(kind="yandex_smartcaptcha", page_url=url,
                         sitekey=sitekey, evidence=["smart-captcha"],
                         confidence=0.85)
    return None


def detect(url: str, status: int | None = None, headers=None,
           html: str = "") -> Challenge | None:
    """One challenge decision (9.1): cheap string/tag checks over the
    head of `html`, the status and the response headers. Returns None
    for a clean page (including real 404s). The order is: the
    interstitial (it carries no widgets), the URL-based kinds, the
    widget kinds (v3 before v2 - the v3 doc's example carries both
    markers), then the text-based kinds, then the coarse
    challenge_unknown fallback."""
    headers = headers or {}
    head = (html or "")[:_HEAD]
    lowered = head.lower()
    url = url or ""

    # -- cloudflare_interstitial --------------------------------------
    cf_ev: list[str] = []
    if status in (403, 503):
        cf_ev.append(f"status {status}")
    if "just a moment..." in lowered:
        cf_ev.append("title 'Just a moment...'")
    for marker in ("cf-chl", "challenge-platform"):
        if marker in head:
            cf_ev.append(marker)
    if str(headers.get("cf-mitigated", "")).lower() == "challenge":
        cf_ev.append("cf-mitigated: challenge")
    if len(cf_ev) >= 2 or (cf_ev and str(headers.get("server", "")).lower()
                           == "cloudflare"):
        return Challenge(kind="cloudflare_interstitial", page_url=url,
                         evidence=cf_ev, confidence=0.95)

    # -- URL-based kinds ----------------------------------------------
    host = url.split("//", 1)[-1].split("/", 1)[0].lower()
    path = url.split("//", 1)[-1].split("/", 1)
    path = "/" + path[1] if len(path) > 1 else "/"
    if host.endswith("google.com") and (path.startswith("/sorry/")
                                        or path == "/sorry"):
        return Challenge(kind="google_sorry", page_url=url,
                         evidence=["url path /sorry/"], confidence=0.95)
    if host.startswith("consent.") or host == "consent.google.com":
        return Challenge(kind="consent_wall", page_url=url,
                         evidence=[f"consent host {host}"],
                         confidence=0.9)
    if "showcaptcha" in path:
        return Challenge(kind="yandex_smartcaptcha", page_url=url,
                         evidence=["url path showcaptcha"], confidence=0.85)
    if status == 429:
        return Challenge(kind="rate_limit_page", page_url=url,
                         evidence=["status 429"], confidence=0.85)

    # -- the widget kinds (fixture-confirmed) --------------------------
    found = _detect_widget_kinds(url, head)
    if found is not None:
        return found

    # -- text-based kinds ---------------------------------------------
    if "too many requests" in lowered or "unusual traffic" in lowered:
        return Challenge(kind="rate_limit_page", page_url=url,
                         evidence=["too many requests / unusual traffic"],
                         confidence=0.85)

    # consent_wall: an accept phrase in a form/button (lower confidence -
    # cookie banners also say 'Accept all')
    if any(text in lowered for text in _ACCEPT_TEXTS) and "<form" in lowered:
        matched = next(t for t in _ACCEPT_TEXTS if t in lowered)
        return Challenge(kind="consent_wall", page_url=url,
                         evidence=[f"accept text {matched!r}"],
                         confidence=0.6)

    # generic_image_captcha: an img next to a captcha-named input, with
    # none of the known widgets present
    if not _detect_widget_kinds(url, head):
        for m in re.finditer(r"<input[^>]*>", head):
            tag = m.group(0)
            nm = re.search(r'(?:name|id)\s*=\s*["\']([^"\']*captcha[^"\']*)'
                           r'["\']', tag)
            if not nm:
                continue
            window = head[max(0, m.start() - 600):m.end() + 600]
            if "<img" in window:
                return Challenge(
                    kind="generic_image_captcha", page_url=url,
                    extra={"input": nm.group(1)},
                    evidence=[f"input {nm.group(1)!r} + a nearby img"],
                    confidence=0.6)

    # -- the coarse fallback (9.1) -------------------------------------
    from buyerintel.enrich.fetch import CHALLENGE_MARKERS, looks_blocked

    if looks_blocked(status, html):
        return Challenge(kind="challenge_unknown", page_url=url,
                         evidence=["looks_blocked markers"],
                         confidence=0.4)
    if any(marker in lowered for marker in CHALLENGE_MARKERS):
        return Challenge(kind="challenge_unknown", page_url=url,
                         evidence=["looks_blocked markers"],
                         confidence=0.4)
    return None
