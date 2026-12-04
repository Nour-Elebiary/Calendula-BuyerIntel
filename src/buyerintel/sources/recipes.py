"""Site recipes (04_M9 s7.5, task M9.3.6).

Hand recipes live in `config/sites/<host>.yaml` (host with dots replaced
by underscores) and are data - adding one never needs a Python change.
Learned recipes live in `config/sites/_learned/<host>.yaml` and are
written by mine_source only (never edited by hand).

Loading rules (s7.5): a hand recipe requires `host`, `verified_on` and
`fixture`; a recipe without them is IGNORED (a note, never fatal). An
explicit `source.recipe` stem wins over the learned file. The learned
file requires `learned_on`.
"""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from buyerintel.config import CONFIG_DIR
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

DEFAULT_SITES_DIR = CONFIG_DIR / "sites"
LEARNED_DIR_NAME = "_learned"
DEFAULT_TEMPLATES_DIR = CONFIG_DIR / "templates"


class SiteRecipe(BaseModel):
    """One recipe file (s7.5 shape; unknown keys reject - fail loudly)."""

    model_config = ConfigDict(extra="forbid")

    host: str
    kind: str | None = None
    verified_on: date | None = None
    learned_on: date | None = None
    fixture: str | None = None
    list_url: str | None = None
    scenario: str | None = None        # learned files: the winning id
    scenarios: list[str] = []
    item_selector: str | None = None
    fields: dict[str, str] = {}
    pagination: dict | None = None
    api: dict | None = None
    detail: dict | None = None
    notes: str | None = None
    scroll_rounds: int | None = None
    template: str | None = None        # a class template (M10.9.11.5)


def learned_path(host: str, sites_dir: Path | None = None) -> Path:
    stem = (host or "").lower().replace(".", "_") or "unknown"
    return ((sites_dir or DEFAULT_SITES_DIR) / LEARNED_DIR_NAME
            / f"{stem}.yaml")


def _load_file(path: Path) -> SiteRecipe | None:
    """Parse + validate one recipe file; invalid means IGNORED (s7.5)."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return SiteRecipe.model_validate(data)
    except FileNotFoundError:
        return None
    except (ValidationError, yaml.YAMLError, OSError) as exc:
        log.warning("recipe %s ignored: %s", path, exc)
        return None


def load_template(name: str, *, templates_dir: Path | None = None) -> dict | None:
    """One class template (M10.9.11.5): config/templates/<name>.yaml -
    the selector ladder, the field mappings, the pagination shape for a
    common page class. A missing/malformed template is None, honest."""
    path = (templates_dir or DEFAULT_TEMPLATES_DIR) / f"{name}.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return None
    except (yaml.YAMLError, OSError) as exc:
        log.warning("template %s ignored: %s", path, exc)
        return None
    if not isinstance(data, dict):
        return None
    return data


_TEMPLATE_KEYS = ("item_selector", "fields", "pagination")


def apply_template(recipe: dict, template: dict) -> dict:
    """Merge a class template into a recipe dict: every template value
    only FILLS AN EMPTY SLOT - the recipe's own values always win. The
    input dict is not mutated."""
    merged = dict(recipe)
    for key in _TEMPLATE_KEYS:
        own = merged.get(key)
        empty = own is None or own == {} or own == ""
        if not empty:
            continue
        tpl_value = template.get(key)
        if tpl_value is not None:
            merged[key] = tpl_value
    if not merged.get("item_selector"):
        ladder = template.get("selector_ladder") or []
        if ladder:
            merged["item_selector"] = ladder[0]
    return merged


def load_recipe(
    source, sites_dir: Path | None = None,
    templates_dir: Path | None = None,
) -> tuple[dict | None, Path | None]:
    """The recipe for one source (s7.5): the explicit `source.recipe` stem
    in config/sites/ first, else the learned file for the source's host.
    Hand recipes may inherit a class template (`template: <class>`,
    M10.9.11.5) - every template value fills an empty slot only; learned
    files are never templated.

    Returns (recipe dict, path) or (None, None). Hand recipes must carry
    `verified_on` AND `fixture`; learned files must carry `learned_on`;
    anything else is ignored."""
    from urllib.parse import urlsplit

    explicit = getattr(source, "recipe", None)
    if explicit:
        path = (sites_dir or DEFAULT_SITES_DIR) / f"{explicit}.yaml"
        recipe = _load_file(path)
        if recipe is not None:
            if recipe.verified_on is None or not recipe.fixture:
                log.warning("recipe %s ignored: needs verified_on + fixture",
                            path)
            else:
                merged = recipe.model_dump()
                tpl_name = merged.pop("template", None)
                if tpl_name:
                    template = load_template(
                        tpl_name, templates_dir=templates_dir)
                    if template is not None:
                        merged = apply_template(merged, template)
                    else:
                        log.warning("template %s not found - %s runs "
                                    "untemplated", tpl_name, explicit)
                return merged, path
    host = urlsplit(source.url or "").hostname or ""
    path = learned_path(host, sites_dir)
    recipe = _load_file(path)
    if recipe is not None:
        if recipe.learned_on is None:
            log.warning("learned recipe %s ignored: no learned_on", path)
            return None, None
        return recipe.model_dump(), path
    return None, None


def write_learned(
    host: str, scenario_id: str, *, scroll_rounds: int | None = None,
    sites_dir: Path | None = None,
) -> Path:
    """Write the learned recipe (s7.5): ONLY the winning scenario id, its
    parameters (the ladder's scroll rounds; pagination/API templates come
    with L8's replay) and learned_on. Never edited by hand."""
    data: dict = {"host": host, "scenario": scenario_id,
                  "scenarios": [scenario_id]}
    if scroll_rounds is not None:
        data["scroll_rounds"] = scroll_rounds
    data["learned_on"] = utcnow().date().isoformat()
    path = learned_path(host, sites_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False), encoding="utf-8", newline="\n")
    return path


def delete_learned(host: str, sites_dir: Path | None = None) -> bool:
    """Delete the learned recipe (s7.5 relearn rule). True when it existed."""
    path = learned_path(host, sites_dir)
    if path.exists():
        path.unlink()
        return True
    return False
