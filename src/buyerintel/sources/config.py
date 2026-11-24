"""Validated loader for `config/sources.yaml` (04_M9 s13.3, task M9.1.3).

Validates with pydantic and rejects unknown keys (fail loudly, never ignore
a typo - s13.3). The `classify:` keyword lists per source kind are extended
by editing the YAML only.
"""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from buyerintel.config import CONFIG_DIR


class ExpoCheckDays(BaseModel):
    """Expo refresh windows (s7.6, task M9.3.7)."""

    model_config = ConfigDict(extra="forbid")

    soon: int
    later: int
    past: int
    soon_window_days: int


class ClassifyConfig(BaseModel):
    """Keyword lists per source kind, lowercase (s13.3, used by s7.1)."""

    model_config = ConfigDict(extra="forbid")

    expo: list[str]
    association: list[str]
    chamber: list[str]
    directory: list[str]


class SourcesConfig(BaseModel):
    """Validated `config/sources.yaml` (s13.3)."""

    model_config = ConfigDict(extra="forbid")

    version: int
    min_rows: int
    max_pages_probe: int
    max_pages_mine: int
    max_scroll_rounds: int
    max_profiles_per_run: int
    expo_check_days: ExpoCheckDays
    classify: ClassifyConfig


def load_sources_config(path: Path | None = None) -> SourcesConfig:
    """Load and validate `config/sources.yaml`.

    Unknown keys and wrong types raise ValueError naming the offending key
    and the file; a missing file raises FileNotFoundError.
    """
    path = path or CONFIG_DIR / "sources.yaml"
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    try:
        return SourcesConfig.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"invalid sources.yaml at {path}: {exc}") from exc
