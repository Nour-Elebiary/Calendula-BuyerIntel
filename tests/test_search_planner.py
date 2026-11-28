"""search/planner.py tests (04_M9 s8.4, task M9.5.2 - tests BEFORE the file).

plan_queries(*, country, product_terms, purpose, languages=None) -> list[EngineQuery]:
- role words (verbatim s8.4 list) x product terms for find_companies;
  sourcing contexts for find_sources; terms only for other purposes.
- multi-word components are quoted (quotes are the one operator ALL
  engines support).
- languages: translated queries are ADDED, English always kept; with the
  shipped engine 'none' the plan is English-only and never blocks.
- operators: an operator requested with an engine_hint is kept only when
  EVERY hinted engine supports it (table under `operators:` in
  engines.yaml); otherwise dropped silently - the query still goes.
- budget: `budgets:` in engines.yaml - per-run cap on the plan and
  per-engine-per-day budgets remove over-budget hinted engines.
- product terms come from the caller (ontology via querygen.product_terms /
  load_index-resolved names) - the planner never hard-codes products.
"""

from __future__ import annotations

import buyerintel.search.translate as tr
from buyerintel.db.models import Product, ProductName
from buyerintel.search.adapters import EngineQuery
from buyerintel.search.planner import (
    ROLE_WORDS,
    SOURCE_CONTEXTS,
    apply_operator,
    engines_supporting,
    plan_queries,
)

# --------------------------------------------------------------- role words


def test_role_words_per_spec():
    assert ROLE_WORDS == (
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
    assert SOURCE_CONTEXTS == ("exhibitors", "members", "directory", "suppliers list", "trade fair")


def test_find_companies_roles_x_terms():
    queries = plan_queries(country="Germany", product_terms=["herbs"], purpose="find_companies")
    assert len(queries) == len(ROLE_WORDS)
    assert all(isinstance(q, EngineQuery) for q in queries)
    texts = " || ".join(q.text for q in queries)
    for role in ROLE_WORDS:
        assert role in texts
    for q in queries:
        assert q.purpose == "find_companies"
        assert q.country == "Germany"
        assert q.language == "en"
        assert q.max_results == 10
    assert "herbs importer Germany" in texts
    # multi-word roles are quoted (quotes work on every engine)
    assert 'herbs "manufacturer of herbal tea" Germany' in texts


def test_find_sources_contexts():
    queries = plan_queries(country="Germany", product_terms=["herbs"], purpose="find_sources")
    texts = " || ".join(q.text for q in queries)
    assert len(queries) == len(SOURCE_CONTEXTS)
    for context in SOURCE_CONTEXTS:
        assert context in texts
    assert all(q.purpose == "find_sources" for q in queries)
    assert 'herbs "trade fair" Germany' in texts
    assert 'herbs "suppliers list" Germany' in texts


def test_other_purposes_get_terms_only():
    queries = plan_queries(
        country="Germany", product_terms=["herbs", "herbal tea"], purpose="find_domain"
    )
    assert [q.text for q in queries] == ["herbs Germany", '"herbal tea" Germany']
    assert all(q.purpose == "find_domain" for q in queries)


def test_terms_deduped_and_multiword_quoted():
    queries = plan_queries(
        country="Germany", product_terms=["herbs", "herbs", "herbal tea"], purpose="find_companies"
    )
    assert len(queries) == 2 * len(ROLE_WORDS)
    texts = " || ".join(q.text for q in queries)
    assert '"herbal tea" importer Germany' in texts


def test_country_normalized_and_empty_terms():
    assert plan_queries(country=" germany ", product_terms=[], purpose="find_companies") == []
    queries = plan_queries(country="", product_terms=["herbs"], purpose="find_companies")
    expected = {f'herbs "{r}"' if " " in r else f"herbs {r}" for r in ROLE_WORDS}  # quoting rule
    assert {q.text for q in queries} == expected


# ---------------------------------------------------------------- languages


def test_translated_language_added_english_kept(monkeypatch):
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})

    class FakeRouter:
        def complete(self, prompt, **kwargs):
            return "T-" + prompt.splitlines()[-1]

    queries = plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_companies",
        languages=["de"],
        llm_router=FakeRouter(),
    )
    texts = " || ".join(q.text for q in queries)
    # English kept
    assert "herbs importer Germany" in texts
    # translated role words added
    assert "herbs T-importer Germany" in texts
    translated = [q for q in queries if q.language == "de"]
    assert translated and all(q.purpose == "find_companies" for q in translated)


def test_translation_none_falls_back_to_english_only():
    """The shipped engine 'none' translates nothing - English-only, no block."""
    queries = plan_queries(
        country="Germany", product_terms=["herbs"], purpose="find_companies", languages=["de"]
    )
    assert len(queries) == len(ROLE_WORDS)
    assert all(q.language == "en" for q in queries)


def test_translations_cached_across_plans(session, monkeypatch):
    """Spec s8.4: translations are cached in llm_cache - planning twice with
    the same session hits the engine once."""
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})
    calls = []

    class FakeRouter:
        def complete(self, prompt, **kwargs):
            calls.append(prompt)
            return "T-" + prompt.splitlines()[-1]

    plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_companies",
        languages=["de"],
        llm_router=FakeRouter(),
        session=session,
    )
    session.commit()
    plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_companies",
        languages=["de"],
        llm_router=FakeRouter(),
        session=session,
    )
    assert len(calls) == len(ROLE_WORDS) + 1  # role words + term


# ---------------------------------------------------------------- operators


def test_engines_supporting_table():
    assert set(engines_supporting('"')) >= {"duckduckgo", "google", "baidu"}
    assert engines_supporting("site:") == ["google", "bing", "duckduckgo", "brave", "yandex"]
    assert engines_supporting("intitle:") == ["google", "bing"]
    # an unknown operator is supported by nothing
    assert engines_supporting("allinurl:") == []


def test_engines_supporting_reads_engines_yaml(monkeypatch):
    monkeypatch.setattr(
        "buyerintel.search.planner._engines_config", lambda: {"operators": {"intitle:": ["google"]}}
    )
    assert engines_supporting("intitle:") == ["google"]


def test_apply_operator_kept_and_dropped():
    text = "herbs directory Germany"
    # supported by every hinted engine -> kept
    assert apply_operator(text, "intitle:", ["google", "bing"]) == "herbs directory intitle:Germany"
    # not supported by a hinted engine -> dropped silently, query still goes
    assert apply_operator(text, "intitle:", ["duckduckgo"]) == text
    # no hint: the router picks engines freely - only universal operators kept
    assert apply_operator(text, "intitle:", []) == text
    assert apply_operator(text, "site:", []) == text


def test_plan_queries_with_operator_hint():
    supported = plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_sources",
        operator="intitle:",
        engine_hint=["google", "bing"],
    )
    assert all("intitle:" in q.text for q in supported)
    assert all(q.engine_hint == ["google", "bing"] for q in supported)

    dropped = plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_sources",
        operator="intitle:",
        engine_hint=["duckduckgo"],
    )
    assert len(dropped) == len(SOURCE_CONTEXTS)  # queries still go
    assert all("intitle:" not in q.text for q in dropped)


# ------------------------------------------------------------------- budget


def test_per_run_budget_cutoff():
    queries = plan_queries(
        country="Germany",
        product_terms=["herbs", "tea"],
        purpose="find_companies",
        config={"budgets": {"per_run": 5}},
    )
    assert len(queries) == 5
    assert [q.text for q in queries] == [
        "herbs importer Germany",
        "herbs distributor Germany",
        "herbs wholesaler Germany",
        "herbs buyer Germany",
        "herbs purchasing Germany",
    ]  # spec-list order


def test_per_engine_budget_removes_over_budget_hinted_engines():
    cfg = {
        "budgets": {
            "per_engine_per_day": {"google": 90},
            "default_per_engine_per_day": 200,
            "per_run": 60,
        }
    }
    # google over budget, duckduckgo fine -> hint reduced, query survives
    queries = plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_companies",
        engine_hint=["google", "duckduckgo"],
        used_today={"google": 90},
        config=cfg,
    )
    assert queries and all(q.engine_hint == ["duckduckgo"] for q in queries)
    # every hinted engine over budget -> the query is dropped
    assert (
        plan_queries(
            country="Germany",
            product_terms=["herbs"],
            purpose="find_companies",
            engine_hint=["google"],
            used_today={"google": 90},
            config=cfg,
        )
        == []
    )
    # an unhinted query cannot be attributed to an engine and survives
    assert plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_companies",
        used_today={"google": 999},
        config=cfg,
    )


def test_default_budgets_per_run_60():
    queries = plan_queries(
        country="China", product_terms=[f"p{i}" for i in range(30)], purpose="find_companies"
    )
    assert len(queries) == 60  # default per_run


# -------------------------------------------------------- expected yield


def test_role_weights_order_the_plan():
    queries = plan_queries(
        country="Germany",
        product_terms=["herbs"],
        purpose="find_companies",
        role_weights={"buyer": 40, "importer": 30},
    )
    assert queries[0].text == "herbs buyer Germany"
    assert queries[1].text == "herbs importer Germany"
    # unweighted roles keep the spec order after the weighted ones
    assert queries[2].text == "herbs distributor Germany"


# --------------------------------------------- ontology terms (no hard-code)


def test_product_terms_come_from_the_caller_not_the_planner(session):
    """The planner never hard-codes products: terms arrive resolved from the
    ontology (querygen.product_terms over ProductName rows)."""
    product = Product(name="Chamomile", latin_name="Matricaria chamomilla")
    session.add(product)
    session.flush()
    session.add_all(
        [
            ProductName(product_id=product.id, language="en", kind="common", name="chamomile"),
            ProductName(
                product_id=product.id, language="la", kind="latin", name="matricaria chamomilla"
            ),
        ]
    )
    session.commit()

    from buyerintel.search.querygen import product_terms

    terms = [t for t, _lang in product_terms(session, "chamomile")]
    assert "chamomile" in terms and "matricaria chamomilla" in terms

    queries = plan_queries(country="Germany", product_terms=terms, purpose="find_companies")
    texts = " || ".join(q.text for q in queries)
    assert "chamomile importer Germany" in texts
    assert '"matricaria chamomilla" importer Germany' in texts
    assert "herbs" not in texts  # nothing invented
