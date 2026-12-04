from __future__ import annotations

from buyerintel.config import load_settings, load_yaml


def test_settings_loads_all_config_files():
    settings = load_settings()
    assert settings.engines, "engines.yaml must be present"
    assert settings.providers, "providers.yaml must be present"
    assert settings.weights, "weights.yaml must be present"
    assert settings.personas, "personas.yaml must be present"
    assert settings.languages, "languages.yaml must be present"
    assert settings.channels, "channels.yaml must be present"
    assert settings.schedules is not None
    assert settings.products, "products.yaml must be present"


def test_network_egress_defaults_to_auto_tor_fallback_enabled():
    """Owner overrides: 03_ADDITIONS (2026-11-14) set mode: direct;
    05_M10 section 1 (2026-11-30) reversed it to mode: auto; the owner's
    2026-12-04 override enables the Tor CLIENT as the targeted fallback
    exit (the pool's tor row, synced by access/tor.py). Tor is still
    never a DEFAULT egress mode, and still never a relay/exit node
    (the 2026-11-14 boundary)."""
    network = load_yaml("network.yaml")
    assert network["mode"] == "auto"
    assert network["proxy"]["enabled"] is False   # empty pool until the owner adds proxies
    assert network["tor"]["enabled"] is True      # the client fallback (2026-12-04)
    assert network["tor"]["per_site"] == []       # nothing routes via tor by default


def test_weights_sum_to_100():
    weights = load_yaml("weights.yaml")
    total = sum(weights["weights"].values())
    assert total == 100, f"scoring weights must total 100, got {total}"


def test_fifteen_personas_defined():
    personas = load_yaml("personas.yaml")["personas"]
    assert len(personas) == 15
    ids = [p["id"] for p in personas]
    assert ids == [f"P{i}" for i in range(1, 16)]


def test_weights_v2_matches_persona_doc():
    """Persona doc section 9: 35/25/15/15/10."""
    weights = load_yaml("weights.yaml")
    assert weights["version"] == 2
    assert weights["weights"] == {
        "persona_fit_product_overlap": 35,
        "scale_buying_frequency": 25,
        "certification_alignment": 15,
        "reachability": 15,
        "timing_signals": 10,
    }


def test_secrets_never_loaded_from_committed_files():
    # load_secrets must tolerate a missing secrets.yaml (it is gitignored).
    from buyerintel.config import load_secrets

    secrets = load_secrets()
    assert isinstance(secrets, dict)


def test_language_seed_has_no_arabic_ui_conflict():
    # Arabic is a data language for search, not a UI language (spec section 2).
    languages = load_yaml("languages.yaml")
    assert languages["confirmed"] is False
    assert any(lang["code"] == "ar" for lang in languages["languages"])
