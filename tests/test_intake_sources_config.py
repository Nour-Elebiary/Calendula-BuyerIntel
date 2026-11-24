"""Config loader tests (04_M9 s13.3, task M9.1.3).

- Both `config/intake.yaml` and `config/sources.yaml` load into validated
  pydantic models.
- A malformed copy (unknown key, wrong type) is rejected with a clear error.
"""
from __future__ import annotations

import pytest
import yaml

from buyerintel.intake.config import load_intake_config
from buyerintel.sources.config import load_sources_config


def test_loads_the_real_intake_yaml():
    cfg = load_intake_config()
    assert cfg.version == 1
    # s13.3: junk names cover the s5.2 rejection list
    for junk in ("n/a", "tbd", "test", "-", "unknown"):
        assert junk in cfg.junk_names
    # s5.2 item 3 free-mail list
    assert "gmail.com" in cfg.free_mail_domains
    # s13.4 starter non-company hosts
    for host in ("facebook.com", "linkedin.com", "alibaba.com", "10times.com"):
        assert host in cfg.non_company_hosts
    assert "facebook.com" not in cfg.marketplace_hosts       # subset, social not B2B
    assert "alibaba.com" in cfg.marketplace_hosts
    assert cfg.domain_find.accept == 0.75
    assert cfg.domain_find.review == 0.55
    assert cfg.import_config.auto_confirm_threshold == 0.85
    # s13.5 starter aliases: role -> list of header aliases
    assert "company" in cfg.column_aliases["name"]
    assert "vat number" in cfg.column_aliases["vat_id"]
    assert cfg.column_aliases["person_title"]


def test_loads_the_real_sources_yaml():
    cfg = load_sources_config()
    assert cfg.version == 1
    assert cfg.min_rows == 5                                 # s7.5 default
    assert cfg.max_pages_probe == 2
    assert cfg.max_pages_mine == 50
    assert cfg.max_scroll_rounds == 40
    assert cfg.max_profiles_per_run == 5000
    assert cfg.expo_check_days.soon == 7                     # s7.6
    assert cfg.expo_check_days.later == 30
    assert cfg.expo_check_days.past == 90
    assert cfg.expo_check_days.soon_window_days == 120
    # s13.3 classify: keyword lists per kind
    assert "exhibitor" in cfg.classify.expo
    assert "members" in cfg.classify.association
    assert "chamber of commerce" in cfg.classify.chamber
    assert "suppliers" in cfg.classify.directory


def test_malformed_intake_copy_rejected(tmp_path):
    path = tmp_path / "intake.yaml"
    good = load_intake_config().model_dump(by_alias=True)
    bad = dict(good)
    bad["typo_key"] = True                                   # unknown key
    path.write_text(yaml.safe_dump(bad), encoding="utf-8")

    with pytest.raises(ValueError) as excinfo:
        load_intake_config(path)
    assert "typo_key" in str(excinfo.value)                  # names the offender
    assert "intake.yaml" in str(excinfo.value)               # names the file

    wrong_type = dict(good)
    wrong_type["domain_find"] = {"accept": "high"}           # wrong type
    path.write_text(yaml.safe_dump(wrong_type), encoding="utf-8")
    with pytest.raises(ValueError):
        load_intake_config(path)


def test_malformed_sources_copy_rejected(tmp_path):
    path = tmp_path / "sources.yaml"
    good = load_sources_config().model_dump()
    bad = dict(good)
    bad["min_rowz"] = 5                                      # unknown key (typo)
    path.write_text(yaml.safe_dump(bad), encoding="utf-8")

    with pytest.raises(ValueError) as excinfo:
        load_sources_config(path)
    assert "min_rowz" in str(excinfo.value)
    assert "sources.yaml" in str(excinfo.value)

    wrong_type = dict(good)
    wrong_type["classify"] = "no lists"                      # wrong type
    path.write_text(yaml.safe_dump(wrong_type), encoding="utf-8")
    with pytest.raises(ValueError):
        load_sources_config(path)


def test_missing_file_raises_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="sources.yaml"):
        load_sources_config(tmp_path / "sources.yaml")
    with pytest.raises(FileNotFoundError, match="intake.yaml"):
        load_intake_config(tmp_path / "intake.yaml")


def test_defaults_when_key_lists_are_empty(tmp_path):
    """Lists may be extended/emptied by editing the YAML only (s13.4/13.5)."""
    path = tmp_path / "intake.yaml"
    path.write_text(
        "version: 1\n"
        "junk_names: [test]\n"
        "free_mail_domains: []\n"
        "non_company_hosts: []\n"
        "marketplace_hosts: []\n"
        "news_hosts: []\n"
        "domain_find: {accept: 0.7, review: 0.5, llm_min_confidence: 0.7, "
        "max_candidates: 8}\n"
        "import: {auto_confirm_threshold: 0.85, max_rows: 1000, max_file_mb: 50}\n"
        "column_aliases: {}\n",
        encoding="utf-8")
    cfg = load_intake_config(path)
    assert cfg.junk_names == ["test"]
    assert cfg.free_mail_domains == []
    assert cfg.column_aliases == {}
