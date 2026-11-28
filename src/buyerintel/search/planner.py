"""Query planner (04_M9 s8.4, task M9.5.2).

`plan_queries` generalizes `discover.country_queries` into the adapter-facing
`EngineQuery` (s8.1): role words x product terms for company finding,
sourcing contexts for source finding, translated variants for non-English
countries (via `search/translate.py`, cached in `llm_cache`), operator
support per the `operators:` table in `config/engines.yaml`, and a budget
cap per the `budgets:` block.

It does NOT duplicate the existing helpers: product terms arrive resolved
from the ontology (the caller uses `ontology.load_index`/`querygen.product_terms`),
and `discover.country_queries` keeps working untouched (its `COUNTRY_ROLES`
list is the older discover-time set; the planner uses the verbatim s8.4 list).
"""

from __future__ import annotations

from buyerintel.config import load_yaml
from buyerintel.search.adapters import EngineQuery
from buyerintel.search.translate import translate

# s8.4 role words (English), verbatim.
ROLE_WORDS = (
    "importer",
    "distributor",
    "wholesaler",
    "buyer",
    "purchasing",
    "trader",
    "packer",
    "processor",
    "manufacturer of herbal tea",
    "private label",
)

# s8.4 sourcing contexts for source finding.
SOURCE_CONTEXTS = ("exhibitors", "members", "directory", "suppliers list", "trade fair")

# s8.4 operator table (the shipped `operators:` block in engines.yaml
# matches; keep the engine sets in sync with the yaml).
OPERATOR_SUPPORT: dict[str, tuple[str, ...]] = {
    '"': (
        "duckduckgo",
        "google",
        "bing",
        "brave",
        "yandex",
        "baidu",
        "sogou",
        "naver",
        "yahoo_japan",
        "searxng",
    ),
    "site:": ("google", "bing", "duckduckgo", "brave", "yandex"),
    "intitle:": ("google", "bing"),
}

# s8.4 budget defaults (the shipped `budgets:` block matches).
BUDGET_DEFAULTS: dict = {
    "per_engine_per_day": {"google": 90},
    "default_per_engine_per_day": 200,
    "per_run": 60,
}


def _engines_config() -> dict:
    return load_yaml("engines.yaml") or {}


def engines_supporting(operator: str, config: dict | None = None) -> list[str]:
    """Engines that support an operator, from the `operators:` table.

    An unknown operator is supported by nothing (never sent).
    """
    table = (config if config is not None else _engines_config()).get("operators") or {}
    support = table.get(operator, OPERATOR_SUPPORT.get(operator, ()))
    return list(support)


def _quote(phrase: str) -> str:
    """Quote multi-word phrases - quotes are supported by every engine."""
    return f'"{phrase}"' if " " in phrase else phrase


def apply_operator(text: str, operator: str, engines: list[str], config: dict | None = None) -> str:
    """Attach an operator to the query's last word IF every hinted engine
    supports it; otherwise the operator is dropped silently (s8.4) and the
    plain text goes out. Without a hint the router picks engines freely, so
    only universally supported operators survive.
    """
    if not operator:
        return text
    supporters = engines_supporting(operator, config)
    if not engines or any(engine not in supporters for engine in engines):
        return text
    words = text.split()
    if not words:
        return text
    words[-1] = f"{operator}{words[-1]}"
    return " ".join(words)


def _budgets(config: dict | None) -> dict:
    raw = (config or {}).get("budgets") or {}
    budgets = dict(BUDGET_DEFAULTS)
    budgets["per_engine_per_day"] = dict(BUDGET_DEFAULTS["per_engine_per_day"])
    budgets["per_engine_per_day"].update(raw.get("per_engine_per_day") or {})
    for key in ("default_per_engine_per_day", "per_run"):
        if raw.get(key) is not None:
            budgets[key] = raw[key]
    return budgets


def _languages_for(country: str) -> list[str]:
    """Non-English languages for a country (querygen.COUNTRY_LANG)."""
    from buyerintel.search.querygen import COUNTRY_LANG

    lang = COUNTRY_LANG.get(country or "", "en")
    return [lang] if lang and lang != "en" else []


def plan_queries(
    *,
    country: str,
    product_terms: list[str],
    purpose: str,
    languages: list[str] | None = None,
    operator: str | None = None,
    engine_hint: list[str] | None = None,
    role_weights: dict | None = None,
    used_today: dict | None = None,
    session=None,
    llm_router=None,
    config: dict | None = None,
) -> list[EngineQuery]:
    """Build the EngineQuery list for one country/purpose (s8.4).

    - find_companies: the s8.4 role words x product terms; find_sources:
      the sourcing contexts x product terms; other purposes: terms only
      (name variants are `querygen.company_name_variants`'s job).
    - Multi-word components are quoted (quotes work on every engine).
    - `languages` (default: the country's querygen.COUNTRY_LANG when
      non-English) adds translated variants - English always kept; with
      the shipped engine 'none' nothing translates and the plan stays
      English-only (never blocks).
    - `operator` is attached only when every hinted engine supports it
      (dropped silently otherwise).
    - Ordering: `role_weights` (role word -> frequency in already-found
      companies; the caller computes it from the DB) puts high-yield
      queries first; unweighted roles keep the spec-list order.
    - Budgets (`budgets:`): the plan stops at `per_run`; over-budget
      hinted engines are removed from the hints, and a query whose every
      hinted engine is over budget is dropped.
    """
    cfg = config if config is not None else _engines_config()
    country = (country or "").strip()
    hint = list(engine_hint or [])
    seen_terms: list[str] = []
    for term in product_terms or []:
        term = (term or "").strip()
        if term and term.lower() not in [t.lower() for t in seen_terms]:
            seen_terms.append(term)
    if not seen_terms:
        return []

    words: tuple[str, ...]
    if purpose == "find_sources":
        words = SOURCE_CONTEXTS
    elif purpose == "find_companies":
        words = ROLE_WORDS
    else:
        words = ("",)

    weights = role_weights or {}
    rows: list[tuple[int, int, str, str, str]] = []
    order = 0
    for term in seen_terms:
        for word in words:
            parts = [_quote(term)]
            if word:
                parts.append(_quote(word))
            if country:
                parts.append(country)
            text = " ".join(parts)
            weight = int(weights.get(word, 0)) if word else 0
            rows.append((-weight, order, term, word, text))
            order += 1
    rows.sort(key=lambda r: (r[0], r[1]))

    queries: list[EngineQuery] = []
    for _neg, _order_no, _term, _word, text in rows:
        queries.append(
            EngineQuery(
                text=text,
                engine_hint=list(hint),
                country=country or None,
                language="en",
                purpose=purpose,
            )
        )

    # translated variants (s8.4): added, English always kept
    langs = list(languages) if languages is not None else _languages_for(country)
    for lang in langs:
        if not lang or lang == "en":
            continue
        term_map = {
            term: (translate(term, lang, llm_router=llm_router, session=session) or "")
            for term in seen_terms
        }
        word_map = {
            word: (translate(word, lang, llm_router=llm_router, session=session) or "")
            for word in words
            if word
        }
        for _neg, _order_no, term, word, _text in rows:
            parts = []
            if term_map[term]:
                parts.append(_quote(term_map[term]))
            if word:
                if not word_map[word]:
                    continue  # role word untranslated -> skip this variant
                parts.append(_quote(word_map[word]))
            if country:
                parts.append(country)
            translated_text = " ".join(parts)
            if translated_text == text:
                continue
            queries.append(
                EngineQuery(
                    text=translated_text,
                    engine_hint=list(hint),
                    country=country or None,
                    language=lang,
                    purpose=purpose,
                )
            )

    # operators (s8.4): attached only when every hinted engine supports it
    if operator:
        queries = [
            EngineQuery(
                text=apply_operator(q.text, operator, q.engine_hint, cfg),
                engine_hint=q.engine_hint,
                country=q.country,
                language=q.language,
                purpose=q.purpose,
            )
            for q in queries
        ]

    # budgets (s8.4): per-engine-per-day removes over-budget hinted engines,
    # per_run caps the plan
    budgets = _budgets(cfg)
    if used_today:
        per_day = budgets["per_engine_per_day"]
        default_day = budgets["default_per_engine_per_day"]

        def over(engine: str) -> bool:
            return used_today.get(engine, 0) >= per_day.get(engine, default_day)

        capped: list[EngineQuery] = []
        for q in queries:
            if q.engine_hint:
                keep = [e for e in q.engine_hint if not over(e)]
                if not keep:
                    continue
                q.engine_hint = keep
            capped.append(q)
        queries = capped
    return queries[: budgets["per_run"]]
