"""Validated loader for `config/intake.yaml` (04_M9 s13.3, task M9.1.3).

Both M9 config loaders validate with pydantic and reject unknown keys
(fail loudly, never ignore a typo - s13.3). The starter lists themselves
live in the YAML (s13.4 hosts, s13.5 column aliases) and are extended by
editing the YAML only.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from buyerintel.config import CONFIG_DIR


class DomainFindConfig(BaseModel):
    """Thresholds for `intake/domain_find.py` (s5.5, task M9.4.3)."""

    model_config = ConfigDict(extra="forbid")

    accept: float
    review: float
    llm_min_confidence: float
    max_candidates: int


class ImportConfig(BaseModel):
    """Door C import limits (s9, task M9.2.x)."""

    model_config = ConfigDict(extra="forbid")

    auto_confirm_threshold: float
    max_rows: int
    max_file_mb: int


class IntakeConfig(BaseModel):
    """Validated `config/intake.yaml` (s13.3)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    version: int
    junk_names: list[str]
    free_mail_domains: list[str]
    non_company_hosts: list[str]
    marketplace_hosts: list[str]
    news_hosts: list[str]
    # s8.5 result classifier (search/classify.py, task M9.5.3); defaults keep
    # older yaml files without the blocks loadable
    social_hosts: list[str] = []
    junk_hosts: list[str] = []
    junk_paths: list[str] = []
    domain_find: DomainFindConfig
    import_config: ImportConfig = Field(alias="import")
    column_aliases: dict[str, list[str]] = {}


def load_intake_config(path: Path | None = None) -> IntakeConfig:
    """Load and validate `config/intake.yaml`.

    Unknown keys and wrong types raise ValueError naming the offending key
    and the file; a missing file raises FileNotFoundError.
    """
    path = path or CONFIG_DIR / "intake.yaml"
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    try:
        return IntakeConfig.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"invalid intake.yaml at {path}: {exc}") from exc
