"""shipments/sunat_probe.py - the data-availability probe (the
owner's request, 2026-12-05): sweep partida x month through the
tipoConsulta=5 DEDICATED partida view (the LIVE FIND: the tc=14
detailed view answers 0 rows for partida searches - the browser
agrees - while tc=5 returns the real aggregates). ONE shared http
session per consulta (the carga's cookies ride the POST).

The owner authorized the pull volume ("as much as we want"); the
probe stays POLITE anyway (1.2 s between consultas).

Outputs:
- data/sunat_availability.json - the full map (partida -> months ->
  {importers, duas, fob_usd})
- data/sunat_availability.md   - the readable report
- the FIRST results page with rows is captured as
  tests/fixtures/sunat/partida_importers.html when missing (A4:
  live evidence; the parser fixture).

NEVER invents rows: a 'results' state with the marker is parsed;
no marker/empty = None, reported honestly.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from buyerintel.config import PROJECT_ROOT
from buyerintel.shipments.sunat import (
    sunat_partida_query,
)

log = logging.getLogger(__name__)

DATA_DIR = PROJECT_ROOT / "data"
FIXTURE = (PROJECT_ROOT / "tests" / "fixtures" / "sunat"
           / "partida_importers.html")
POLITE_DELAY_S = 1.2

# the results table's total marker: '1 a 0 de 0' / '1 a 25 de 118'
_TOTAL_RE = re.compile(r"\b1 a \d+ de (\d+)\b", re.I)


def count_rows(html: str) -> int | None:
    """The results table's total from the '1 a N de M' marker (the
    owner's paste, live 2026-12-05). None when no marker (an
    error/other page - never a guessed 0)."""
    m = _TOTAL_RE.search(html or "")
    return int(m.group(1)) if m else None


def months_window(*, months: int = 12, end=None) -> list[tuple[str, str]]:
    """`months` consecutive 30-day windows ending at the most recent
    complete month (the 1st of the current month minus a day):
    [(dd/mm/yyyy, dd/mm/yyyy), ...] OLDEST first. The windows are
    fixed-30-day (the portal's rule), so they drift vs the calendar
    months by design."""
    from datetime import date, timedelta

    if end is None:
        today = date.today()
        end = today.replace(day=1) - timedelta(days=1)
    out = []
    for i in range(months - 1, -1, -1):
        fin = end - timedelta(days=30 * i)
        inicio = fin - timedelta(days=29)
        out.append((inicio.strftime("%d/%m/%Y"), fin.strftime("%d/%m/%Y")))
    return out


def primary_partidas() -> list[str]:
    """The catalog's PRIMARY partida codes (hs_codes.yaml), zero-
    padded to the 10 digits the portal's partida field wants."""
    from buyerintel.config import load_yaml

    codes_cfg = load_yaml("hs_codes.yaml").get("codes") or {}
    out: list[str] = []
    for codes in codes_cfg.values():
        for c in codes:
            code = c["code"].ljust(10, "0")
            if c.get("primary") and code not in out:
                out.append(code)
    return out


def all_partidas() -> list[str]:
    """The FULL catalog list (the owner's request, M10.9.24): every
    DISTINCT code in hs_codes.yaml - primary AND secondary (the 42-
    product company profile's catalog) - zero-padded to 10."""
    from buyerintel.config import load_yaml

    codes_cfg = load_yaml("hs_codes.yaml").get("codes") or {}
    out: list[str] = []
    for codes in codes_cfg.values():
        for c in codes:
            code = c["code"].ljust(10, "0")
            if code not in out:
                out.append(code)
    return out


def probe_availability(*, documentos: list[str] | None = None,
                       months: int = 12, delay_s: float = POLITE_DELAY_S,
                       all_codes: bool = False, fixture_ok=FIXTURE,
                       when=None) -> dict:
    """One probe pass: partida x month through the tc=5 partida view
    (grupo=1 IMPORTADOR - the actual buyers); the availability map
    (importers + DUA count + FOB per month). all_codes=True sweeps
    EVERY catalog code (the full list, M10.9.24); the default is the
    PRIMARY codes. The FIRST results page with rows is saved as the
    parser fixture when missing (A4)."""
    from buyerintel.timeutil import utcnow

    if all_codes:
        documentos = all_partidas()
    documentos = documentos or primary_partidas()
    when = when or utcnow()
    windows = months_window(months=months)
    results: dict[str, dict[str, dict | None]] = {}
    states: dict[str, int] = {}
    fixture_saved = False
    n = 0
    total_queries = len(documentos) * len(windows)
    for doc in documentos:
        results[doc] = {}
        for inicio, fin in windows:
            n += 1
            log.info("sunat probe %d/%d: partida %s %s..%s",
                     n, total_queries, doc, inicio, fin)
            out = sunat_partida_query(partida=doc, fec_inicio=inicio,
                                      fec_fin=fin)
            states[out["state"]] = states.get(out["state"], 0) + 1
            month: dict | None = None
            if out["state"] == "results":
                groups = out.get("groups") or []
                duas = sum(int(g["duas"]) for g in groups
                           if g.get("duas"))
                fob = sum(g["fob_usd"] for g in groups
                          if g.get("fob_usd"))
                month = {"importers": out.get("importers"),
                         "duas": duas, "fob_usd": round(fob, 2)}
                if (out.get("importers") or 0) > 0 and not fixture_saved \
                        and fixture_ok is not None \
                        and not Path(fixture_ok).is_file():
                    Path(fixture_ok).parent.mkdir(parents=True,
                                                  exist_ok=True)
                    Path(fixture_ok).write_text(out["html"],
                                                encoding="utf-8")
                    fixture_saved = True
                    log.info("the parser fixture SAVED from partida "
                             "%s %s..%s (%s importers)", doc, inicio,
                             fin, out["importers"])
            results[doc][f"{inicio}..{fin}"] = month
            time.sleep(delay_s)
    report = {
        "generated": when.isoformat(),
        "queries": total_queries,
        "states": states,
        "partidas": {
            doc: {
                "total_duas": sum(m["duas"] for m in months_map.values()
                                  if m and m.get("duas")),
                "total_fob_usd": round(sum(
                    m["fob_usd"] for m in months_map.values()
                    if m and m.get("fob_usd")), 2),
                "months_with_rows": sum(
                    1 for m in months_map.values()
                    if m and m.get("importers")),
                "months": months_map,
            }
            for doc, months_map in results.items()},
        "fixture_saved": fixture_saved,
    }
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "sunat_availability.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (DATA_DIR / "sunat_availability.md").write_text(
        render_availability_md(report), encoding="utf-8")
    return report


def render_availability_md(report: dict) -> str:
    """The readable report: the partidas ranked by total DUAs, the
    per-month counts, the FOB totals."""
    lines = ["# SUNAT data availability", "",
             f"Generated {report['generated'][:19]} - "
             f"{report['queries']} consultas; states: {report['states']}.",
             "",
             "HONESTY NOTE: 'importers' is the marker total (exact); "
             "'DUAs' and 'FOB US$' are summed over the FIRST results "
             "page - a LOWER BOUND when a month's importers exceed "
             "one page (the portal paginates).",
             ""]
    if report.get("fixture_saved"):
        lines += ["The parser's fixture was SAVED from the first "
                  "results page with rows.", ""]
    ranked = sorted(report["partidas"].items(),
                    key=lambda kv: -kv[1]["total_duas"])
    lines += ["| partida | DUAs | FOB US$ | months with rows |",
              "|---|---|---|---|"]
    for doc, info in ranked:
        lines.append(f"| {doc} | {info['total_duas']} | "
                     f"{info['total_fob_usd']} | "
                     f"{info['months_with_rows']} |")
    lines += ["", "## Per month (grupo=1 IMPORTADOR)", ""]
    for doc, info in ranked:
        if not info["total_duas"]:
            continue
        lines += [f"### {doc}", "",
                  "| window | importers | DUAs | FOB US$ |",
                  "|---|---|---|---|"]
        for window, m in info["months"].items():
            if m:
                lines.append(f"| {window} | {m['importers']} | "
                             f"{m['duas']} | {m['fob_usd']} |")
        lines.append("")
    return "\n".join(lines)
