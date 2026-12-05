"""shipments/sunat_leads.py - the tc=5 leads wiring (M10.9.25): the
partida view's grouped IMPORTER rows (name + RUC + FOB + DUA count -
the LIVE-verified contract) become Company candidates + Shipment
evidence rows, through the csv_import pattern (match-or-create by
normalized name, idempotent upsert_shipment). The aggregate is
marked as such in raw_json (a group row is NOT a bill of lading
line). A non-results state creates NOTHING (the honest states, A4).
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from buyerintel.db.models import Company
from buyerintel.shipments.base import upsert_shipment
from buyerintel.shipments.csv_import import match_or_create_company
from buyerintel.shipments.sunat import sunat_partida_query

log = logging.getLogger(__name__)


def _parse_dmy(s: str) -> datetime:
    return datetime.strptime(s.strip(), "%d/%m/%Y")


def _tag_company(company: Company, *, ruc: str | None) -> None:
    """Fill the RUC into registry_id (never overwriting) and make
    sure the 'sunat' tag is on."""
    tags = list(company.tags or [])
    if "sunat" not in tags:
        tags.append("sunat")
        company.tags = tags
    ruc = (ruc or "").strip()
    if ruc and not (company.registry_id or "").strip():
        company.registry_id = ruc


def sunat_leads(session: Session, *, partida: str, fec_inicio: str,
                fec_fin: str, grupo: str = "1",
                fetch=None) -> dict:
    """One tc=5 partida consulta -> the importer candidates + the
    window's aggregate evidence. Returns {state, importers,
    companies_created, shipments_created, names} - a non-results
    state (error/form_shell/empty) creates NOTHING and reports the
    state honestly."""
    out = sunat_partida_query(partida=partida, fec_inicio=fec_inicio,
                              fec_fin=fec_fin, grupo=grupo, fetch=fetch)
    result: dict = {"state": out["state"],
                    "partida": out["payload"]["criterio"],
                    "importers": 0, "companies_created": 0,
                    "shipments_created": 0, "names": []}
    if out["state"] != "results":
        return result

    hs = out["payload"]["criterio"]
    when = _parse_dmy(fec_fin)
    for g in out.get("groups") or []:
        name = (g.get("name") or "").strip()
        if not name:
            continue
        company, created = match_or_create_company(session, name)
        if company is None:
            continue
        _tag_company(company, ruc=g.get("code"))
        if created:
            result["companies_created"] += 1
        result["importers"] += 1
        result["names"].append(name)
        made = upsert_shipment(
            session, source="sunat", company_id=company.id,
            date=when, hs_code=hs, product_desc=None,
            qty=g.get("peso_neto"), unit="kg" if g.get("peso_neto") else None,
            value_usd=g.get("fob_usd"), origin=None, dest="PE",
            shipper=None, consignee=name,
            raw_json={"kind": "sunat_group", "duas": g.get("duas"),
                      "cif_usd": g.get("cif_usd"),
                      "acotacion_usd": g.get("acotacion_usd"),
                      "grupo": grupo,
                      "window": f"{fec_inicio}..{fec_fin}"})
        if made:
            result["shipments_created"] += 1
    session.flush()
    return result
