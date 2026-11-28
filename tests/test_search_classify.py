"""Result classifier tests (04_M9 s8.5, task M9.5.3 - tests BEFORE the file).

classify_result(result, *, config) -> ResultClass: first match wins in the
spec's table order (social, marketplace, pdf-with-exception, expo,
association, directory, news, company_site, junk). The 40-row synthetic
battery is THE ACCEPTANCE: at least 90 percent agreement.

classify_results(results, *, config, llm) is the batch entry: ambiguous
results (two or more keyword rules matching) go into ONE complete_json
call (up to 10, task='judging', data_class='public'); on failure the
fallback heuristic (company_site only for a company-looking host).
"""

from __future__ import annotations

from buyerintel.search.adapters import SearchResult
from buyerintel.search.classify import (
    CLASSES,
    ResultClass,
    classify_result,
    classify_results,
    count_classes,
    load_classify_config,
)

CFG = {
    "social_hosts": [
        "facebook.com",
        "linkedin.com",
        "instagram.com",
        "x.com",
        "twitter.com",
        "youtube.com",
        "tiktok.com",
        "pinterest.com",
    ],
    "marketplace_hosts": [
        "alibaba.com",
        "made-in-china.com",
        "indiamart.com",
        "tradeindia.com",
        "globalsources.com",
        "europages.com",
        "kompass.com",
        "amazon.com",
        "ebay.com",
    ],
    "news_hosts": ["news.example.com", "herald.example"],
    "non_company_hosts": [
        "facebook.com",
        "linkedin.com",
        "instagram.com",
        "x.com",
        "twitter.com",
        "youtube.com",
        "tiktok.com",
        "pinterest.com",
        "wikipedia.org",
        "wikidata.org",
        "alibaba.com",
        "made-in-china.com",
        "indiamart.com",
        "tradeindia.com",
        "globalsources.com",
        "europages.com",
        "kompass.com",
        "10times.com",
        "eventbrite.com",
        "yelp.com",
        "tripadvisor.com",
        "amazon.com",
        "ebay.com",
        "google.com",
        "bing.com",
        "baidu.com",
        "yandex.com",
        "naver.com",
        "duckduckgo.com",
        "yahoo.com",
        "translate.google.com",
        "archive.org",
        "github.com",
    ],
    "junk_hosts": [
        "google.com",
        "bing.com",
        "baidu.com",
        "yandex.com",
        "naver.com",
        "duckduckgo.com",
        "yahoo.com",
        "sogou.com",
        "brave.com",
        "ecosia.org",
        "startpage.com",
        "webcache.googleusercontent.com",
        "openstreetmap.org",
        "osm.org",
        "maps.apple.com",
    ],
    "junk_paths": ["/login", "/signin", "/sign-in", "/cart", "/checkout", "/basket", "/wishlist"],
    "keywords": {
        "expo": [
            "exhibitor",
            "exhibitors",
            "aussteller",
            "exposant",
            "participants",
            "trade fair",
            "expo",
            "messe",
            "salon",
        ],
        "association": [
            "members",
            "membership",
            "association",
            "federation",
            "council",
            "chamber",
            "handelskammer",
        ],
        "directory": [
            "directory",
            "suppliers",
            "manufacturers",
            "companies list",
            "yellow pages",
            "supplier database",
        ],
    },
}


def _res(url, title=""):
    return SearchResult(engine="duckduckgo", title=title, url=url)


# ------------------------------------------------------------ the 40 battery

LABELS = [
    # social profiles (4)
    ("https://www.facebook.com/kraeuter-mueller", "Kräuter Müller", "social_profile"),
    ("https://www.linkedin.com/in/herbs-import-gmbh", "Herbs Import GmbH", "social_profile"),
    ("https://instagram.com/teahouse.de", "Teahouse", "social_profile"),
    ("https://www.youtube.com/watch?v=abc", "Herb video", "social_profile"),
    # marketplace listings (4)
    (
        "https://german.alibaba.com/product-detail/herbs-123.html",
        "Herbs powder",
        "marketplace_listing",
    ),
    ("https://www.made-in-china.com/products-index/herbs", "Herbs", "marketplace_listing"),
    ("https://www.indiamart.com/greenleaf-extracts/", "Greenleaf", "marketplace_listing"),
    ("https://www.europages.com/company/herbs.html", "Herbs Co", "marketplace_listing"),
    # pdf documents (3)
    ("https://www.biofach.de/media/exhibitor-list-2026.pdf", "Exhibitor list 2026", "pdf_document"),
    ("https://trade-council.example/members-list.pdf", "Member list", "pdf_document"),
    ("https://research.example/annual-report.pdf", "Annual report", "pdf_document"),
    # expo pages (4)
    ("https://www.messe-frankfurt.com/exhibitors/herbs.html", "Exhibitors", "expo_page"),
    ("https://www.biofach.de/en/aussteller", "Aussteller", "expo_page"),
    ("https://expo-events.example/trade-fair-tea", "Tea trade fair", "expo_page"),
    ("https://salons.example/salon-des-herbes", "Salon des herbes", "expo_page"),
    # association pages (4)
    ("https://www.tea-association.example/members", "Our members", "association_page"),
    ("https://herbs-federation.example/membership", "Membership", "association_page"),
    ("https://www.ihk.example/handelskammer", "Handelskammer", "association_page"),
    ("https://trade-council.example/about/council", "The council", "association_page"),
    # directory listings (4)
    ("https://www.yellowpages.example/search/herbs", "Herbs - Yellow Pages", "directory_listing"),
    ("https://directories.example/suppliers/herbs", "Herb suppliers", "directory_listing"),
    ("https://www.manufacturers-directory.example/tea", "Tea makers", "directory_listing"),
    ("https://b2b.example/companies-list/herbs", "Herb companies", "directory_listing"),
    # article / news (3)
    ("https://news.example.com/2025/03/herb-market", "Herb market grows", "article_news"),
    ("https://herald.example/2026-01-15/tea-exports", "Tea exports", "article_news"),
    ("https://news.example.com/market-report", "Market report", "article_news"),
    # company sites (6)
    ("https://www.herbhandel-x.de", "Herbhandel X GmbH | Home", "company_site"),
    ("https://kraeuter-mueller.de/about", "Kräuter Müller GmbH", "company_site"),
    ("https://www.tea-imports.co.uk/contact", "Tea Imports Ltd", "company_site"),
    ("https://herbs-direct.example", "Herbs Direct", "company_site"),
    ("https://www.gewuerz-mayer.de/produkte", "Gewürz Mayer", "company_site"),
    ("https://www.herbal-source.de/impressum", "Herbal Source GmbH", "company_site"),
    # junk (8)
    ("https://www.google.com/search?q=herbs", "herbs - Google Search", "junk"),
    ("https://translate.google.com/translate?u=herbs", "Translated", "junk"),
    ("https://webcache.googleusercontent.com/search?q=cache:herbs", "Cache", "junk"),
    ("https://maps.google.com/maps?q=herbs", "Maps", "junk"),
    ("https://www.ecosia.org/search?q=herbs", "herbs - Ecosia", "junk"),
    ("https://www.herbshop.example/login", "Sign in", "junk"),
    ("https://shop.example/cart", "Your cart", "junk"),
    ("https://de.wikipedia.org/wiki/Herbs", "Herbs - Wikipedia", "junk"),
]


def test_acceptance_40_labelled_results_at_least_90_percent():
    assert len(LABELS) == 40
    agreed = 0
    wrong = []
    for url, title, expected in LABELS:
        got = classify_result(_res(url, title), config=CFG).name
        if got == expected:
            agreed += 1
        else:
            wrong.append((url, expected, got))
    assert agreed / 40 >= 0.9, wrong


# --------------------------------------------------------------- precedence


def test_first_match_wins_table_order():
    # a marketplace host with expo keywords -> marketplace (earlier row)
    got = classify_result(
        _res("https://alibaba.com/exhibitors/herbs", "Herb exhibitors"), config=CFG
    )
    assert got.name == "marketplace_listing"
    # a social host with a members path -> social (earlier row)
    got = classify_result(_res("https://www.linkedin.com/company/x/members", "Members"), config=CFG)
    assert got.name == "social_profile"


def test_pdf_rule_and_its_exception():
    plain = classify_result(_res("https://research.example/report.pdf"), config=CFG)
    assert plain.name == "pdf_document"
    assert plain.drop is True and plain.intake is None
    exhibitor = classify_result(
        _res("https://fair.example/exhibitor-list.pdf", "Exhibitor list"), config=CFG
    )
    assert exhibitor.name == "pdf_document"
    assert exhibitor.drop is False and exhibitor.source_kind == "other"
    member = classify_result(
        _res("https://council.example/member-list.pdf", "Member list"), config=CFG
    )
    assert member.name == "pdf_document" and member.source_kind == "other"


def test_news_hosts_and_date_paths():
    got = classify_result(_res("https://unknown-press.example/story", "Story"), config=CFG)
    # not in news_hosts, no date segment, generic host -> company_site
    assert got.name == "company_site"
    got = classify_result(_res("https://blog.example/2026/10/launch", "Launch"), config=CFG)
    assert got.name == "article_news"
    got = classify_result(_res("https://blog.example/2026-10-05/launch", "L"), config=CFG)
    assert got.name == "article_news"
    # a bare year is not a date path (conservative)
    got = classify_result(_res("https://heritage.example/1850/founded", "F"), config=CFG)
    assert got.name == "company_site"


def test_company_site_row_shape():
    got = classify_result(
        _res("https://www.herbhandel-x.de", "Herbhandel X GmbH | Home"), config=CFG
    )
    assert got.name == "company_site"
    row = got.intake
    assert row is not None
    assert row.name == "Herbhandel X GmbH"  # cleaned title
    assert row.website == "https://www.herbhandel-x.de"
    assert row.extra["name_guess"] is True
    # a title-less result falls back to the host
    got = classify_result(_res("https://teavalley.example.com"), config=CFG)
    assert got.intake.name == "teavalley.example.com"


def test_social_profile_carries_the_profile_name():
    got = classify_result(
        _res("https://www.linkedin.com/in/herbs-import-gmbh", "Herbs Import GmbH"), config=CFG
    )
    assert got.name == "social_profile"
    assert got.profile_name == "Herbs Import GmbH"
    # the attach-vs-drop decision needs the run's companies (a session):
    # the classifier itself does not make it (no session in the signature)
    assert got.intake is None and got.drop is False


def test_junk_paths_and_hosts():
    for url in (
        "https://shop.example/checkout",
        "https://site.example/signin",
        "https://www.bing.com/search?q=x",
    ):
        got = classify_result(_res(url, "x"), config=CFG)
        assert got.name == "junk", url
        assert got.drop is True


# ------------------------------------------------------- ambiguity + the LLM


def AMBIG_CFG():
    import copy

    cfg = copy.deepcopy(CFG)
    cfg["keywords"]["directory"] = ["directory"]
    return cfg


def test_ambiguous_result_without_llm_uses_the_heuristic():
    # path matches BOTH 'expo' and 'directory' keywords -> ambiguous
    url = "https://bigportal.example/expo-directory"
    got = classify_result(_res(url, "Herb expo directory"), config=AMBIG_CFG())
    # fallback: short host, shallow path -> company-looking -> company_site
    assert got.name == "company_site"
    # a deep listing path -> junk
    got = classify_result(
        _res("https://bigportal.example/expo-directory/herbs/list/page/2"), config=AMBIG_CFG()
    )
    assert got.name == "junk"


def test_classify_results_single_llm_call_for_ambiguous(monkeypatch):
    ambiguous_url = "https://bigportal.example/expo-directory"
    plain_url = "https://kraeuter-mueller.de/about"
    results = [
        _res(ambiguous_url, "Herb expo directory"),
        _res(plain_url, "Kräuter Müller"),
        _res("https://alibaba.com/p/1", "Alibaba herbs"),
    ]
    calls = []

    class FakeLLM:
        def complete_json(self, prompt, *, schema, task, data_class, **kw):
            calls.append((prompt, schema, task, data_class))
            return {"classes": [{"index": 0, "class": "directory_listing"}]}

    classes = classify_results(results, config=AMBIG_CFG(), llm=FakeLLM())
    assert [c.name for c in classes] == ["directory_listing", "company_site", "marketplace_listing"]
    # ONE call, spec'd task/data_class, the batch capped at 10
    assert len(calls) == 1
    prompt, schema, task, data_class = calls[0]
    assert task == "judging" and data_class == "public"
    assert isinstance(schema, dict) and "classes" in schema.get("required", [])
    assert ambiguous_url in prompt and plain_url not in prompt  # only ambiguous sent


def test_classify_results_llm_failure_falls_back(monkeypatch):
    ambiguous_url = "https://bigportal.example/expo-directory"
    results = [_res(ambiguous_url, "Herb expo directory")]

    class Boom:
        def complete_json(self, *a, **kw):
            raise RuntimeError("no keys")

    classes = classify_results(results, config=AMBIG_CFG(), llm=Boom())
    assert classes[0].name in ("company_site", "junk")  # the heuristic

    classes = classify_results(results, config=AMBIG_CFG(), llm=None)
    assert classes[0].name in ("company_site", "junk")


def test_llm_garbage_answers_fall_back():
    results = [_res("https://bigportal.example/expo-directory/herbs", "H")]

    class Garbage:
        def complete_json(self, *a, **kw):
            return {"classes": [{"index": 0, "class": "not_a_class"}]}

    classes = classify_results(results, config=AMBIG_CFG(), llm=Garbage())
    assert classes[0].name in ("company_site", "junk")


# ------------------------------------------------------------ counts + config


def test_count_classes_shape():
    classes = classify_results(
        [
            _res("https://www.herbhandel-x.de", "H X"),
            _res("https://www.biofach.de/en/aussteller", "Aussteller"),
            _res("https://www.google.com/search", "g"),
        ],
        config=CFG,
    )
    counts = count_classes(classes)
    assert counts == {"company_site": 1, "expo_page": 1, "junk": 1}
    assert set(CLASSES) == {
        "social_profile",
        "marketplace_listing",
        "expo_page",
        "association_page",
        "directory_listing",
        "pdf_document",
        "article_news",
        "company_site",
        "junk",
    }


def test_load_classify_config_reads_the_yaml_files():
    cfg = load_classify_config()
    assert "alibaba.com" in cfg["marketplace_hosts"]
    assert "facebook.com" in cfg["social_hosts"]
    assert "google.com" in cfg["non_company_hosts"]
    assert "exhibitor" in cfg["keywords"]["expo"]
    assert "companies list" in cfg["keywords"]["directory"]
    # the shipped yaml classifies the basic cases too
    got = classify_result(_res("https://www.linkedin.com/in/herbs", "H"), config=cfg)
    assert got.name == "social_profile"
    got = classify_result(_res("https://www.herbhandel-x.de", "Herbhandel X"), config=cfg)
    assert got.name == "company_site"


def test_result_class_defaults():
    rc = ResultClass(name="junk")
    assert rc.drop is False and rc.source_kind is None
    assert rc.profile_url is None and rc.intake is None
    assert rc.profile_name is None and rc.llm is False
