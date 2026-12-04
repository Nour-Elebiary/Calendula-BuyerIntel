"""The class templates (M10.9.11.5, the owner's adoption): reusable
per-page-class recipe defaults - config/templates/<class>.yaml carrying
the selector ladder, the field mappings and the pagination shape for a
common page class (exhibitor list, member directory). A hand recipe
inherits by reference (`template: <class>`) and every template value
only FILLS AN EMPTY SLOT - the recipe's own values always win. The
BOL portal recipes (M10.9.11b.5) reuse these ladders.

A7: no network - the shipped templates are validated as data; the
merge tests run against tmp dirs.
"""

from __future__ import annotations

import yaml

from buyerintel.sources.recipes import SiteRecipe, apply_template, load_recipe, load_template


def test_the_shipped_templates_validate_and_carry_ladders():
    from buyerintel.config import CONFIG_DIR

    tdir = CONFIG_DIR / "templates"
    for name in ("exhibitor_list", "member_directory"):
        tpl = load_template(name, templates_dir=tdir)
        assert tpl is not None, name
        assert tpl["selector_ladder"], f"{name} ladder empty"
        assert tpl["fields"], f"{name} fields empty"
        assert tpl["fields"].get("name"), f"{name} needs a name field"


def test_apply_template_fills_empty_slots_only():
    tpl = {
        "item_selector": "table.listing tbody tr",
        "fields": {"name": "td.company", "country": "td.country"},
        "pagination": {"next": "a.next"},
    }
    recipe = {"host": "acme.example", "item_selector": "ul.exhibitors li",
              "fields": {}}
    merged = apply_template(recipe, tpl)
    # the recipe's own selector WINS
    assert merged["item_selector"] == "ul.exhibitors li"
    # the empty fields dict is FILLED from the template
    assert merged["fields"] == {"name": "td.company", "country": "td.country"}
    # the missing pagination is FILLED
    assert merged["pagination"] == {"next": "a.next"}
    # the input is not mutated
    assert recipe["fields"] == {}


def test_apply_template_the_ladder_picks_item_selector():
    tpl = {"selector_ladder": ["div.cards .card", "table tr"],
           "fields": {"name": ".name"}}
    recipe = {"host": "acme.example"}
    merged = apply_template(recipe, tpl)
    assert merged["item_selector"] == "div.cards .card"


def test_hand_recipe_with_a_template_merges(tmp_path):
    tpl_dir = tmp_path / "templates"
    tpl_dir.mkdir()
    (tpl_dir / "exhibitor_list.yaml").write_text(yaml.safe_dump({
        "page_class": "exhibitor_list",
        "selector_ladder": ["table tr", "ul li"],
        "fields": {"name": "td.name", "url": "td.name a::attr(href)"},
    }), encoding="utf-8", newline="\n")
    sites_dir = tmp_path / "sites"
    sites_dir.mkdir()
    (sites_dir / "acme.yaml").write_text(yaml.safe_dump({
        "host": "acme.example",
        "kind": "expo",
        "verified_on": "2026-12-04",
        "fixture": "tests/fixtures/sites/acme.html",
        "list_url": "https://acme.example/exhibitors",
        "template": "exhibitor_list",
    }), encoding="utf-8", newline="\n")

    class _Src:
        recipe = "acme"
        url = "https://acme.example/exhibitors"

    recipe, path = load_recipe(_Src(), sites_dir=sites_dir,
                               templates_dir=tpl_dir)
    assert recipe is not None
    assert recipe["item_selector"] == "table tr"      # the ladder's first
    assert recipe["fields"]["name"] == "td.name"      # from the template
    assert recipe["host"] == "acme.example"           # the recipe's own


def test_an_unknown_template_is_honest_and_untemplated(tmp_path):
    sites_dir = tmp_path / "sites"
    sites_dir.mkdir()
    (sites_dir / "acme.yaml").write_text(yaml.safe_dump({
        "host": "acme.example",
        "verified_on": "2026-12-04",
        "fixture": "x.html",
        "item_selector": "ul li",
        "template": "no_such_class",
    }), encoding="utf-8", newline="\n")

    class _Src:
        recipe = "acme"
        url = "https://acme.example/"

    recipe, path = load_recipe(_Src(), sites_dir=sites_dir,
                               templates_dir=tmp_path)
    assert recipe is not None          # the recipe still loads
    assert recipe["item_selector"] == "ul li"   # untemplated, own values


def test_the_site_recipe_model_accepts_the_template_key():
    r = SiteRecipe(host="a.example", template="exhibitor_list")
    assert r.template == "exhibitor_list"
    # extra keys still reject (fail loudly - the s7.5 rule stands)
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        SiteRecipe(host="a.example", no_such_key=1)
