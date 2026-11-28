"""Result classifier (04_M9 s8.5, task M9.5.3).

`classify_result(result, *, config)` assigns ONE of the nine classes, first
match wins in the spec's table order; `classify_results` is the batch entry
that groups ambiguous results (two or more keyword rules matching) into a
single LLM call (`complete_json`, task='judging', data_class='public', up to
10 results) and falls back to a host heuristic when it fails.

The classifier is PURE (no session): routing actions - `upsert_source` +
SOURCE_PROBE, `IntakeRow` intake, the social attach-or-drop decision (which
needs the run's company set) - belong to the caller (the SEARCH_RUN task).
`count_classes` produces the per-class counts stored in
`search_run.classified`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from buyerintel.search.adapters import SearchResult

CLASSES = (
    "social_profile",
    "marketplace_listing",
    "expo_page",
    "association_page",
    "directory_listing",
    "pdf_document",
    "article_news",
    "company_site",
    "junk",
)

KEYWORD_KINDS = ("expo", "association", "directory")

# the class name per keyword kind (s8.5 table verbatim)
CLASS_OF = {
    "expo": "expo_page",
    "association": "association_page",
    "directory": "directory_listing",
}

# the pdf exception (s8.5): a .pdf whose title lists exhibitors/members
# becomes a source of kind 'other' instead of a dropped document
PDF_EXCEPTION_TITLES = ("exhibitor list", "member list")

# the pdf rule is checked BEFORE the keyword rules so its own exception is
# reachable (a .pdf whose path says 'exhibitor' is a document, not a page)
_RULE_ORDER = ("social", "marketplace", "pdf", "keywords", "news", "company_site", "junk")

# s8.5: the URL has a date path segment -> news/article
_DATE_SEGMENT = re.compile(r"/(?:19|20)\d{2}[/\-](?:0[1-9]|1[0-2])(?:[/\-]\d{1,2})?(?:/|$)")

# the LLM fallback heuristic: a host that looks like a company
SHORT_HOST = 30

BATCH_MAX = 10

LLM_SCHEMA = {
    "type": "object",
    "required": ["classes"],
    "properties": {
        "classes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index", "class"],
                "properties": {"index": {"type": "integer"}, "class": {"type": "string"}},
            },
        },
    },
}


@dataclass
class ResultClass:
    """One classification outcome (pure - the caller routes it)."""

    name: str  # one of CLASSES
    result: SearchResult | None = None
    source_kind: str | None = None  # for upsert_source (expo/.../other)
    profile_url: str | None = None  # marketplace -> IntakeRow(profile_url=...)
    intake: object | None = None  # company_site / marketplace IntakeRow
    profile_name: str | None = None  # social_profile: the name to match
    drop: bool = False  # not routed (but still counted)
    llm: bool = False  # decided by the LLM call


def load_classify_config() -> dict:
    """The s8.5 rules from config/intake.yaml + config/sources.yaml.

    The intake.yaml lists come from the VALIDATED loader (extra="forbid",
    s13.3); sources.yaml's `classify:` keyword lists are read directly.
    """
    from buyerintel.config import load_yaml
    from buyerintel.intake.config import load_intake_config

    intake = load_intake_config()
    sources = load_yaml("sources.yaml") or {}
    return {
        "social_hosts": list(intake.social_hosts),
        "marketplace_hosts": list(intake.marketplace_hosts),
        "news_hosts": list(intake.news_hosts),
        "non_company_hosts": list(intake.non_company_hosts),
        "junk_hosts": list(intake.junk_hosts),
        "junk_paths": list(intake.junk_paths),
        "keywords": {
            kind: list((sources.get("classify") or {}).get(kind) or []) for kind in KEYWORD_KINDS
        },
    }


def _host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _path_of(url: str) -> str:
    try:
        return urlsplit(url).path or "/"
    except ValueError:
        return "/"


def _host_matches(host: str, hosts: list[str]) -> bool:
    """Subdomain-aware: the host IS the entry or a subdomain of it."""
    return any(host == h or host.endswith(f".{h}") for h in hosts if h)


def _haystack(url: str, title: str) -> str:
    """The path plus title, punctuation normalized (companies-list ->
    companies list) so keyword lists match either spelling."""
    text = f"{_path_of(url)} {title}".lower()
    return re.sub(r"[-_+.]+", " ", text)


def _clean_title(title: str, url: str) -> str:
    """The page title cleaned for a company name guess: drop the common
    separator suffixes ('GmbH | Home'), collapse whitespace; fall back to
    the host."""
    text = (title or "").strip()
    for sep in (" | ", " - ", " – ", " — ", " :: ", " » ", " • "):
        if sep in text:
            text = text.split(sep)[0].strip()
            break
    text = re.sub(r"\s+", " ", text)
    if not text:
        text = _host_of(url) or "Unknown"
    return text


def _keyword_hits(cfg: dict, url: str, title: str) -> list[str]:
    """The keyword kinds whose list matches the path or title.

    A keyword matches on an END BOUNDARY (followed by a non-letter or the
    string's end): 'expo' must not match 'exports', while compounds like
    'expo-events' or 'expo-directory' still match after normalization.
    """
    text = _haystack(url, title)
    hits = []
    for kind in KEYWORD_KINDS:
        for word in (cfg.get("keywords") or {}).get(kind) or []:
            if word and re.search(re.escape(word.lower()) + r"(?![a-z])", text):
                hits.append(kind)
                break
    return hits


def _is_company_looking(url: str) -> bool:
    """The s8.5 fallback heuristic: short host, home page or an
    about/contact path."""
    host = _host_of(url).removeprefix("www.")
    path = _path_of(url)
    if len(host) > SHORT_HOST:
        return False
    if path in ("", "/"):
        return True
    if "about" in path or "contact" in path:
        return True
    return path.count("/") <= 1


def _intake_row(name: str, url: str, *, profile_url: str | None = None, name_guess: bool = False):
    from buyerintel.intake.core import IntakeRow

    return IntakeRow(
        name=name,
        website=None if profile_url else url,
        profile_url=profile_url,
        extra=({"name_guess": True} if name_guess else {}),
    )


def _classify_deterministic(
    result: SearchResult, cfg: dict
) -> tuple[ResultClass | None, list[str]]:
    """The first-match-wins rules (s8.5 table order, with the pdf rule
    ahead of the keyword rules so its exception is reachable). Returns
    (outcome, keyword_hits); outcome None <=> 2+ keyword rules matched
    (ambiguous - the LLM batch or the heuristic decides)."""
    url = (result.url or "").strip()
    title = (result.title or "").strip()
    host = _host_of(url)
    path = _path_of(url).lower()

    if not url or not host:
        return ResultClass(name="junk", result=result, drop=True), []
    if _host_matches(host, cfg.get("social_hosts") or []):
        return (
            ResultClass(
                name="social_profile", result=result, profile_name=_clean_title(title, url)
            ),
            [],
        )
    if _host_matches(host, cfg.get("marketplace_hosts") or []):
        return (
            ResultClass(
                name="marketplace_listing",
                result=result,
                profile_url=url,
                intake=_intake_row(
                    _clean_title(title, url), url, profile_url=url, name_guess=not title
                ),
            ),
            [],
        )
    if path.endswith(".pdf"):
        text = title.lower()
        if any(marker in text for marker in PDF_EXCEPTION_TITLES):
            return ResultClass(name="pdf_document", result=result, source_kind="other"), []
        return ResultClass(name="pdf_document", result=result, drop=True), []

    hits = _keyword_hits(cfg, url, title)
    if len(hits) == 1:
        return ResultClass(name=CLASS_OF[hits[0]], result=result, source_kind=hits[0]), hits
    if len(hits) > 1:
        return None, hits
    if _host_matches(host, cfg.get("news_hosts") or []) or _DATE_SEGMENT.search(
        url.lower().split("?")[0]
    ):
        return ResultClass(name="article_news", result=result, drop=True), []
    # junk by HOST or PATH runs before company_site: the table puts
    # company_site above junk, but a login/cart/search URL on an otherwise
    # unknown host must never become a company (the junk rule's own text)
    if _host_matches(host, cfg.get("junk_hosts") or []) or any(
        path.startswith(p) for p in cfg.get("junk_paths") or []
    ):
        return ResultClass(name="junk", result=result, drop=True), []
    if not _host_matches(host, cfg.get("non_company_hosts") or []):
        return (
            ResultClass(
                name="company_site",
                result=result,
                intake=_intake_row(_clean_title(title, url), url, name_guess=True),
            ),
            [],
        )
    # any other non-company host nothing above claimed
    return ResultClass(name="junk", result=result, drop=True), []


def classify_result(result: SearchResult, *, config: dict | None = None, llm=None) -> ResultClass:
    """Classify one search result (s8.5): first match wins, table order."""
    cfg = config if config is not None else load_classify_config()
    outcome, _hits = _classify_deterministic(result, cfg)
    if outcome is not None:
        return outcome
    # ambiguous: a single LLM call MAY classify; else the heuristic
    if llm is not None:
        return classify_results([result], config=cfg, llm=llm)[0]
    name = "company_site" if _is_company_looking(result.url) else "junk"
    row = ResultClass(name=name, result=result)
    if name == "company_site":
        row.intake = _intake_row(
            _clean_title(result.title, result.url), result.url, name_guess=True
        )
    return row


def classify_results(
    results: list[SearchResult], *, config: dict | None = None, llm=None
) -> list[ResultClass]:
    """Classify a batch; ambiguous results go into ONE complete_json call
    (up to 10, task='judging', data_class='public', s8.5)."""
    cfg = config if config is not None else load_classify_config()
    out: list[ResultClass | None] = []
    ambiguous: list[tuple[int, SearchResult]] = []
    for index, result in enumerate(results):
        outcome, _hits = _classify_deterministic(result, cfg)
        if outcome is None:
            ambiguous.append((index, result))
        out.append(outcome)

    if ambiguous and llm is not None:
        batch = ambiguous[:BATCH_MAX]
        prompt = (
            "Classify these search results into exactly one class each. "
            f"Classes: {', '.join(CLASSES)}.\n"
            + "\n".join(f"{i}. {r.title or ''} {r.url}" for i, (_idx, r) in enumerate(batch))
        )
        answers: dict[int, str] = {}
        try:
            answer = llm.complete_json(
                prompt, schema=LLM_SCHEMA, task="judging", data_class="public"
            )
            for row in (answer or {}).get("classes") or []:
                index, name = row.get("index"), row.get("class")
                if isinstance(index, int) and name in CLASSES:
                    answers[index] = name
        except Exception:  # noqa: BLE001 - the heuristic fallback applies
            answers = {}
        for i, (idx, result) in enumerate(batch):
            name = answers.get(i)
            llm_decided = name is not None
            if not llm_decided:
                name = "company_site" if _is_company_looking(result.url) else "junk"
            row = ResultClass(name=name, result=result, llm=llm_decided)
            if name == "company_site":
                row.intake = _intake_row(
                    _clean_title(result.title, result.url), result.url, name_guess=True
                )
            out[idx] = row
    for idx, result in ambiguous[(BATCH_MAX if llm is not None else 0) :]:
        # no llm, an llm answer missing, or batch overflow: the heuristic
        name = "company_site" if _is_company_looking(result.url) else "junk"
        row = ResultClass(name=name, result=result)
        if name == "company_site":
            row.intake = _intake_row(
                _clean_title(result.title, result.url), result.url, name_guess=True
            )
        out[idx] = row

    return [row for row in out if row is not None]


def count_classes(classes: list[ResultClass]) -> dict[str, int]:
    """The per-class counts stored in search_run.classified (s8.5)."""
    counts: dict[str, int] = {}
    for row in classes:
        counts[row.name] = counts.get(row.name, 0) + 1
    return counts
