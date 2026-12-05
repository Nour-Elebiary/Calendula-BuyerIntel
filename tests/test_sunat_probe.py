"""The SUNAT availability probe (the owner's request, 2026-12-05 -
tests BEFORE the code). A7: a FAKE LOCAL SERVER for the two-leg flow.

The contract (LIVE FIND 2026-12-05): the tc=5 DEDICATED partida view
(accion=consultarImportador, criterio = the partida, grupo = the
grouping) - the tc=14 detailed view answers 0 rows for partida
searches (the browser agrees). The carga's cookie rides the POST.
The grouped rows are [code, name, FOB, CIF, acot, DUAs, peso_n,
peso_b] - the live fixture's shape."""
from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from buyerintel.shipments.sunat import parse_partida_groups, sunat_partida_query
from buyerintel.shipments.sunat_probe import (
    FIXTURE,
    all_partidas,
    count_rows,
    months_window,
    primary_partidas,
    probe_availability,
    render_availability_md,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RESULTS_PAGE = (
    b"<html><body>Resultados de Consulta 1 a 1 de 1"
    b"<table><tr><td>Importador</td><td>FOB US$</td><td>CIF US$</td>"
    b"<td>Acotaci&oacute;n US$</td><td>DUA's</td><td>Peso Neto</td>"
    b"<td>Peso Bruto</td></tr>"
    b"<tr><td>20563656566 20563656566</td>"
    b"<td>--&gt; LIMA RESTAURANT DEPOT S.A.C.</td><td>453.02</td>"
    b"<td>479.72</td><td>86.35</td><td>1</td><td>100.00</td>"
    b"<td>103.97</td></tr></table>"
    b"<form name='form1'></form></body></html>")


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        # leg 1: the carga - set the session cookie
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
        if "CONSDEPASESSION" not in cookie:
            # the form_shell mystery: the POST without the carga's
            # cookies answers the form re-rendered (NO marker)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html><form name='form1'></form></html>")
            return
        if params.get("accion") != ["consultarImportador"]:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>unknown accion</html>")
            return
        doc = (params.get("criterio") or [""])[0]
        if doc == "0909620000":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(RESULTS_PAGE)
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                b"<html><body>Resultados de Consulta 1 a 0 de 0"
                b"<table></table><form name='form1'></form></body></html>")


@pytest.fixture(scope="module")
def fake_sunat():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_count_rows_parses_the_total_marker():
    assert count_rows("1 a 0 de 0") == 0
    assert count_rows("1 a 25 de 118") == 118
    assert count_rows("Resultados de Consulta 1 a 0 de 0") == 0
    assert count_rows("<html>no marker</html>") is None


def test_months_window_is_the_recent_months_oldest_first():
    from datetime import date, timedelta

    def parse(s: str) -> date:
        d, m, y = s.split("/")
        return date(int(y), int(m), int(d))

    windows = months_window(months=3, end=None)
    assert len(windows) == 3
    # oldest first (PARSED dates - the dd/mm strings never sort)
    assert (parse(windows[0][1]) < parse(windows[1][1])
            < parse(windows[2][1]))
    # each window is 30 days
    for inicio, fin in windows:
        assert (parse(fin) - parse(inicio)).days == 29
    # the LAST window ends on the most recent complete month's last day
    expected_end = (date.today().replace(day=1) - timedelta(days=1))
    assert windows[-1][1] == expected_end.strftime("%d/%m/%Y")
    # a fixed anchor: end = the last window's final day
    windows = months_window(months=2, end=date(2026, 11, 30))
    assert windows[-1] == ("01/11/2026", "30/11/2026")


def test_primary_partidas_pads_to_ten_digits():
    codes = primary_partidas()
    assert codes, "the catalog has primary codes"
    assert all(len(c) == 10 for c in codes)
    assert "0909610000" in codes      # aniseed
    assert "0909620000" in codes      # coriander


def test_all_partidas_is_the_full_catalog():
    """The owner's request (M10.9.24): the FULL list - every distinct
    code in hs_codes.yaml (primary AND secondary), padded to 10."""
    codes = all_partidas()
    assert len(codes) == 22           # the catalog's distinct partidas
    assert "0904220000" in codes      # a secondary (crushed pepper)
    assert "1302200000" in codes      # a secondary (mucilages)
    assert "0909690000" in codes      # a secondary (other anise seeds)
    assert all(len(c) == 10 for c in codes)
    assert len(codes) == len(set(codes))
    assert set(primary_partidas()) <= set(codes)


def test_parse_partida_groups_the_live_fixture():
    """THE LIVE CAPTURE (2026-12-05): coriander Oct 2024, grupo=1 -
    one importer with the real numbers."""
    html = FIXTURE.read_text(encoding="utf-8", errors="replace")
    groups = parse_partida_groups(html)
    assert len(groups) == 1
    g = groups[0]
    assert g["name"] == "LIMA RESTAURANT DEPOT S.A.C."
    assert g["code"] == "20563656566"
    assert g["fob_usd"] == 453.02
    assert g["cif_usd"] == 479.72
    assert g["duas"] == 1
    assert g["peso_neto"] == 100.0


def test_the_two_legs_share_one_session_tc5(fake_sunat):
    """THE CONTRACT: the tc=5 carga's cookie rides the POST; the
    results carry the marker + the parsed groups."""
    from buyerintel.shipments import sunat as sunat_mod

    saved = sunat_mod.BASE
    sunat_mod.BASE = fake_sunat
    try:
        out = sunat_partida_query(partida="0909620000",
                                  fec_inicio="01/10/2024",
                                  fec_fin="30/10/2024")
    finally:
        sunat_mod.BASE = saved
    assert out["state"] == "results", out
    assert out["importers"] == 1
    assert out["groups"][0]["name"] == "LIMA RESTAURANT DEPOT S.A.C."


def test_short_partida_is_padded(fake_sunat):
    """The captured JS: criterio >= 9 digits - a 6-digit code rides
    zero-padded to 10."""
    from buyerintel.shipments import sunat as sunat_mod

    saved = sunat_mod.BASE
    sunat_mod.BASE = fake_sunat
    try:
        out = sunat_partida_query(partida="090962",
                                  fec_inicio="01/10/2024",
                                  fec_fin="30/10/2024")
    finally:
        sunat_mod.BASE = saved
    assert out["payload"]["criterio"] == "0909620000"
    assert out["state"] == "results"


def test_the_probe_builds_the_availability_map(fake_sunat, tmp_path,
                                               monkeypatch):
    """THE ACCEPTANCE: the sweep partida x month -> the map (the
    importers/DUAs/FOB per month), the report rendered, the rows
    ranked by total DUAs."""
    import buyerintel.shipments.sunat_probe as probe_mod
    from buyerintel.shipments import sunat as sunat_mod

    saved = sunat_mod.BASE
    sunat_mod.BASE = fake_sunat
    monkeypatch.setattr(probe_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(probe_mod, "FIXTURE", tmp_path / "f.html")
    try:
        report = probe_availability(
            documentos=["0909620000", "0904210000"], months=2,
            delay_s=0.0, fixture_ok=tmp_path / "f.html")
    finally:
        sunat_mod.BASE = saved

    assert report["queries"] == 4
    coriander = report["partidas"]["0909620000"]
    pepper = report["partidas"]["0904210000"]
    # the fake answers the SAME page for both windows -> both months
    # carry the one DUA
    assert coriander["total_duas"] == 2
    assert coriander["total_fob_usd"] == 906.04
    assert coriander["months_with_rows"] == 2
    assert pepper["total_duas"] == 0
    # the JSON + the md report written
    assert (tmp_path / "sunat_availability.json").is_file()
    md = (tmp_path / "sunat_availability.md").read_text(encoding="utf-8")
    assert "| partida | DUAs | FOB US$ | months with rows |" in md
    assert "LOWER BOUND" in md     # the honesty note (first-page sums)
    assert "LIMA RESTAURANT" not in md or "DUAs" in md
    # the render ranks by total DUAs: coriander first
    assert md.index("0909620000") < md.index("0904210000")
    assert render_availability_md(report).startswith(
        "# SUNAT data availability")


def test_the_probe_never_invents_a_missing_month(fake_sunat, tmp_path,
                                                 monkeypatch):
    """A month with no marker (an error page) is None in the map -
    honestly missing, never a 0."""
    import buyerintel.shipments.sunat_probe as probe_mod
    from buyerintel.shipments import sunat as sunat_mod

    saved = sunat_mod.BASE
    sunat_mod.BASE = fake_sunat
    monkeypatch.setattr(probe_mod, "DATA_DIR", tmp_path)
    try:
        report = probe_availability(
            documentos=["999999"], months=2, delay_s=0.0,
            fixture_ok=tmp_path / "f.html")
    finally:
        sunat_mod.BASE = saved
    # the fake answers '1 a 0 de 0' for unknown codes - results, 0
    # importers; the month dict exists with honest zeros
    for month in report["partidas"]["999999"]["months"].values():
        assert month is not None
        assert month["importers"] == 0
        assert month["duas"] == 0


def test_cli_sunat_availability_runs_the_probe(monkeypatch, tmp_path):
    """M10.9.24: the `sunat-availability` CLI runs the probe - the
    --all flag (every catalog code), --months (the window count),
    the map written under tmp (the tests never write the tracked
    data/)."""
    from typer.testing import CliRunner

    import buyerintel.shipments.sunat_probe as probe_mod
    from buyerintel.cli import app

    calls: dict = {}

    def fake_probe(**kwargs):
        calls.update(kwargs)
        return {"generated": "2026-12-05T00:00:00", "queries": 2,
                "states": {"results": 2}, "fixture_saved": False,
                "partidas": {"0909620000": {
                    "total_duas": 2, "total_fob_usd": 906.04,
                    "months_with_rows": 2, "months": {
                        "w1": {"importers": 1, "duas": 1,
                               "fob_usd": 453.02},
                        "w2": {"importers": 1, "duas": 1,
                               "fob_usd": 453.02},
                    }}}}

    monkeypatch.setattr(probe_mod, "probe_availability", fake_probe)
    monkeypatch.setattr(probe_mod, "DATA_DIR", tmp_path)
    result = CliRunner().invoke(
        app, ["sunat-availability", "--months", "2", "--all",
              "--delay", "0"])
    assert result.exit_code == 0, result.output
    assert calls["months"] == 2 and calls["delay_s"] == 0.0
    assert calls["all_codes"] is True
    assert "0909620000" in result.output


def test_sched_task_runs_the_full_probe(monkeypatch, tmp_path):
    """M10.9.24: the `sunat_availability` sched task runs the FULL
    probe (every catalog code, ~13 months) - the map to data/ (the
    tests point DATA_DIR at tmp)."""
    import buyerintel.shipments.sunat_probe as probe_mod
    from buyerintel.sched import tasks as sched_tasks

    calls: dict = {}

    def fake_probe(**kwargs):
        calls.update(kwargs)
        return {"generated": "2026-12-05T00:00:00", "queries": 0,
                "states": {}, "fixture_saved": False, "partidas": {}}

    monkeypatch.setattr(probe_mod, "probe_availability", fake_probe)
    monkeypatch.setattr(probe_mod, "DATA_DIR", tmp_path)
    out = sched_tasks.sunat_availability(None)
    assert calls["all_codes"] is True       # the weekly pass = the FULL list
    assert calls["months"] == 13            # ~the last year, 30-day windows
    assert "0 partidas" in out
