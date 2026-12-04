"""The disclosure-country matrix (M10.9.11b.2, the BOL build order's
second task): one honest view of EVERY shipment source - the built
ones, the disclosure-country portal stubs (config/shipments.yaml
`disclosure_countries`, marked verify_live), and the CSV importer
(the spec's named fallback). The `shipments-sources` CLI renders it.

The plan (docs/14_BOL_FULL_REACH.md layer 1): one recipe per portal,
fixture-first (A4) - the live verification IS the fixture capture,
done per portal at build time (SUNAT first). This module renders the
matrix; it never fetches.

A7: config-only; no network.
"""

from __future__ import annotations

from buyerintel.config import load_yaml


def matrix_rows() -> list[dict]:
    """All shipment sources as honest rows:
    {name, state, country, portal, coverage, what_is_needed}.

    state: built | fallback | verify_live | restricted | vendor_only.
    """
    cfg = load_yaml("shipments.yaml")
    rows: list[dict] = []

    us = ((cfg.get("sources") or {}).get("us_bol") or {})
    rows.append({
        "name": "us_bol",
        "state": "built" if us.get("enabled", True) else "disabled",
        "country": "US",
        "portal": "ImportYeti public pages",
        "coverage": "ImportYeti US ocean imports 2015+; the SHIPPER field "
                    "names the world's exporters",
        "what_is_needed": "" if us.get("enabled", True)
                          else "enable sources.us_bol",
    })

    rows.append({
        "name": "csv_import",
        "state": "fallback",
        "country": "any",
        "portal": "the vendor CSV exports",
        "coverage": "any country's BOL export through the alias table",
        "what_is_needed": "buy/download the export once",
    })

    for portal in cfg.get("disclosure_countries") or []:
        state = portal.get("state", "verify_live")
        needed = {
            "verify_live": "the live verification IS the fixture capture "
                           "(the recipe " + str(portal.get("recipe")) + ")",
            "restricted": "verify what remains openly searchable "
                          "(restricted ~2019)",
            "vendor_only": "no public portal - the vendor export only",
        }.get(state, "")
        rows.append({
            "name": portal.get("recipe") or portal["portal"],
            "state": state,
            "country": portal["country"],
            "portal": portal["portal"],
            "coverage": portal.get("base_url", ""),
            "what_is_needed": needed,
        })
    return rows
