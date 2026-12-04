"""ACCESS CONFIG tests (05_M10 task M10.0.3 - tests BEFORE the module).

`access/config.py` loads and validates `config/access.yaml` (pydantic,
extra='forbid': an unknown key is an error). The task also flips the
ladder/escalation flags to true and makes network.yaml tell the truth -
those are gated here too, so a later edit cannot silently revert them.
"""
from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from buyerintel.access.config import AccessConfig, load_access_config


def test_loads_the_shipped_access_yaml():
    cfg = load_access_config()
    assert cfg.version == 1
    assert cfg.mode == "auto"
    assert cfg.timeout_s == 30
    assert cfg.max_rotations == 3
    assert cfg.min_visible_chars == 500
    # section 5 values
    assert cfg.browser.headless is True
    assert cfg.browser.solve_cloudflare is True
    assert cfg.browser.real_chrome is False
    assert cfg.browser.max_concurrent == 2
    assert cfg.profiles.pool_size == 12
    # M10.A.4: the webshare sync's file is one more loader file
    assert cfg.proxies.files == ["config/proxies.txt",
                                 "data/proxies.webshare.txt"]
    assert cfg.proxies.public_sources.enabled is True
    assert cfg.proxies.sticky.requests == 25
    assert cfg.captcha.enabled is True
    assert cfg.captcha.proxyless is True
    # OWNER OVERRIDE 2026-12-04: the captcha self-limits are OFF
    # (0 = unlimited in the ledger); the vendors' own free quotas remain
    assert cfg.captcha.limits.daily_solves == 0
    assert cfg.captcha.limits.monthly_solves == 0
    assert cfg.captcha.limits.poll_s == 2
    assert cfg.flaresolverr.url == "http://localhost:8191"
    assert cfg.sessions.persist is True


def test_free_first_solver_order_from_51():
    cfg = load_access_config()
    order = cfg.captcha.order
    # OWNER ADOPTION 2026-12-04: the local, vendor-free ddddocr rung is
    # first (no key, no quota); nopecha is the first VENDOR rung
    assert order[0] == "local_ocr"
    assert order[1] == "nopecha"                    # free quota first among vendors
    assert order.index("llm_vision") < order.index("capsolver")
    # paid providers exist in the config but only run with a key
    for paid in ("capsolver", "twocaptcha", "capmonster", "anticaptcha"):
        assert paid in order


def test_51_additions_present():
    cfg = load_access_config()
    assert cfg.pacing["google_serp"] == (25, 45)
    assert cfg.pacing["default"] == (2, 5)
    assert cfg.breaker.challenges == 3
    assert cfg.breaker.window_minutes == 10
    assert cfg.breaker.breaker_minutes == 60
    assert cfg.proxies.budgets["webshare"].mb_per_month == 900
    for host in ("google.com", "www.google.com", "maps.google.com"):
        assert cfg.proxies.per_host[host] == "direct_then_pool"
    assert cfg.engine_order[0] == "duckduckgo"
    assert cfg.engine_order[-1] == "google_maps"


def test_unknown_top_level_key_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["nonsense"] = 1
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


def test_unknown_nested_key_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["browser"]["also_nonsense"] = True
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


def test_unknown_provider_key_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["captcha"]["providers"]["twocaptcha"]["bogus"] = "x"
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


def test_wrong_type_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["max_rotations"] = "three"
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


def test_bad_pacing_shape_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["pacing"]["default"] = [2]
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


def test_bad_mode_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["mode"] = "tor"
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


def test_bad_per_host_policy_rejected():
    cfg = load_access_config()
    data = copy.deepcopy(cfg.model_dump(mode="python"))
    data["proxies"]["per_host"]["google.com"] = "whenever"
    with pytest.raises(ValidationError):
        AccessConfig.model_validate(data)


# ------------------------------------------- the flipped flags (the task)

def test_enrich_ladder_rungs_456_are_true():
    from buyerintel.config import load_yaml

    ladder = (load_yaml("enrich.yaml").get("ladder") or {})
    assert ladder.get("rung4_botasaurus") is True
    assert ladder.get("rung5_flaresolverr") is True
    assert ladder.get("rung6_captcha") is True


def test_engines_escalation_flags_are_true():
    from buyerintel.config import load_yaml

    esc = (load_yaml("engines.yaml").get("escalation") or {})
    assert (esc.get("flaresolverr") or {}).get("enabled") is True
    assert (esc.get("captcha_solver") or {}).get("enabled") is True


def test_network_yaml_tells_the_truth():
    from buyerintel.config import load_yaml

    network = load_yaml("network.yaml")
    assert network.get("mode") == "auto"
    direct = network.get("direct") or {}
    assert direct.get("respect_robots_txt") is False
