"""The SUNAT tc=5 leads wiring (M10.9.25 - tests BEFORE the code):
the grouped importer rows become Company candidates + Shipment
evidence rows (the csv_import pattern: match-or-create, idempotent,
honest - a non-results state creates NOTHING). A7: the fake local
server; no test touches the network."""
from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest
from sqlalchemy import select

from buyerintel.db.models import Company, Shipment
from buyerintel.shipments.sunat_leads import sunat_leads

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RESULTS_PAGE = (
    b"<html><body>Resultados de Consulta 1 a 2 de 2"
    b"<table><tr><td>Importador</td><td>FOB US$</td><td>CIF US$</td>"
    b"<td>Acotaci&oacute;n US$</td><td>DUA's</td><td>Peso Neto</td>"
    b"<td>Peso Bruto</td></tr>"
    b"<tr><td>20563656566 20563656566</td>"
    b"<td>--&gt; LIMA RESTAURANT DEPOT S.A.C.</td><td>453.02</td>"
    b"<td>479.72</td><td>86.35</td><td>1</td><td>100.00</td>"
    b"<td>103.97</td></tr>"
    b"<tr><td>20100070970 20100070970</td>"
    b"<td>--&gt; SUPERMERCADOS PERUANOS S.A.</td><td>1,234.56</td>"
    b"<td>1,300.00</td><td>100.00</td><td>3</td><td>500.00</td>"
    b"<td>520.00</td></tr></table>"
    b"<form name='form1'></form></body></html>")


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Set-Cookie", "CONSDEPASESSION=fake-1; Path=/")
        self.end_headers()
        self.wfile.write(b"<html><form name='form1'>"
                         b"<input type='hidden' name='accion'>"
                         b"</form></html>")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get(
            "Content-Length", 0))).decode()
        params = parse_qs(body)
        cookie = self.headers.get("Cookie", "")
        self.send_response(200)
        self.end_headers()
        if "CONSDEPASESSION" not in cookie \
                or params.get("accion") != ["consultarImportador"] \
                or (params.get("criterio") or [""])[0] != "0909620000":
            self.wfile.write(b"<html><form name='form1'></form></html>")
            return
        self.wfile.write(RESULTS_PAGE)


@pytest.fixture(scope="module")
def fake_sunat():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture()
def _fake_base(fake_sunat, monkeypatch):
    from buyerintel.shipments import sunat as sunat_mod

    monkeypatch.setattr(sunat_mod, "BASE", fake_sunat)
    yield
    # monkeypatch restores BASE


def test_sunat_leads_creates_companies_and_evidence(session, _fake_base):
    out = sunat_leads(session, partida="090962", fec_inicio="01/10/2024",
                      fec_fin="30/10/2024")
    session.commit()
    assert out["state"] == "results"
    assert out["importers"] == 2
    assert out["companies_created"] == 2
    assert out["shipments_created"] == 2

    co = session.scalar(select(Company).where(
        Company.canonical_name == "LIMA RESTAURANT DEPOT S.A.C."))
    assert co is not None
    assert co.registry_id == "20563656566"
    assert "sunat" in (co.tags or [])

    sh = session.scalars(select(Shipment).where(
        Shipment.company_id == co.id)).all()
    assert len(sh) == 1
    row = sh[0]
    assert row.source == "sunat"
    assert row.hs_code == "0909620000"      # the zero-padded partida
    assert row.value_usd == 453.02
    assert row.dest == "PE"
    assert row.consignee == "LIMA RESTAURANT DEPOT S.A.C."
    assert row.date.strftime("%d/%m/%Y") == "30/10/2024"
    assert row.raw_json["duas"] == 1
    assert row.raw_json["kind"] == "sunat_group"


def test_sunat_leads_is_idempotent(session, _fake_base):
    first = sunat_leads(session, partida="0909620000",
                        fec_inicio="01/10/2024", fec_fin="30/10/2024")
    second = sunat_leads(session, partida="0909620000",
                         fec_inicio="01/10/2024", fec_fin="30/10/2024")
    session.commit()
    assert first["companies_created"] == 2
    assert second["companies_created"] == 0
    assert second["shipments_created"] == 0


def test_sunat_leads_matches_the_existing_company(session, _fake_base):
    session.add(Company(canonical_name="lima restaurant depot s.a.c.",
                        tags=["shipments_csv"]))
    session.flush()
    out = sunat_leads(session, partida="0909620000",
                      fec_inicio="01/10/2024", fec_fin="30/10/2024")
    session.commit()
    assert out["companies_created"] == 1        # only the NEW one
    co = session.scalars(select(Company)).all()
    lima = [c for c in co if "LIMA" in c.canonical_name.upper()]
    assert len(lima) == 1                       # matched, not duplicated
    assert lima[0].registry_id == "20563656566"  # the RUC filled in


def test_sunat_leads_non_results_creates_nothing(session, monkeypatch):
    """A form_shell (no cookie rode the POST - the fake answers the
    bare form) creates NOTHING - the honest states (A4)."""
    from buyerintel.shipments import sunat as sunat_mod

    monkeypatch.setattr(sunat_mod, "BASE", "http://127.0.0.1:1")  # dead
    out = sunat_leads(session, partida="0909620000",
                      fec_inicio="01/10/2024", fec_fin="30/10/2024")
    session.commit()
    assert out["state"] == "error"
    assert out["companies_created"] == 0
    assert out["shipments_created"] == 0
    assert session.scalars(select(Company)).all() == []
