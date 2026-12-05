"""The SUNAT portal connector (M10.9.11b.5, the BOL build order's
last task) - the parsers proven against the LIVE-captured fixtures
(2026-12-04):

- search_form.html: the REAL query form (the field names, the tipo
  options, the action/method),
- search_results.html: the session POST's response - the form
  re-rendered, NO rows (the results leg needs the browser capture),
- sunat_error.html: the portal's own error page.

A7: the fixtures are local; the fetch is faked. No network.
"""

from __future__ import annotations

from pathlib import Path

from buyerintel.shipments.sunat import (
    build_consulta_payload,
    classify_sunat_response,
    parse_sunat_form,
    sunat_import_query,
)

FIXTURES = Path(__file__).parent / "fixtures" / "sunat"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="latin-1")


def test_parse_sunat_form_the_real_contract():
    form = parse_sunat_form(_fixture("search_form.html"))
    assert form is not None
    assert form["action"] == "/cl-ad-consdepa/ConsImpoIAServlet"
    assert form["method"] == "post"
    for name in ("accion", "tipoConsulta", "fec_inicio", "fec_fin",
                 "tipo", "documento"):
        assert name in form["fields"], name
    options = {o["value"]: o["label"] for o in form["tipo_options"]}
    assert "1" in options and "IMPORTADOR" in options["1"].upper()
    assert "5" in options and "PARTIDA" in options["5"].upper()


def test_parse_sunat_form_none_on_the_error_page():
    assert parse_sunat_form(_fixture("sunat_error.html")) is None


def test_classify_the_captured_responses():
    assert classify_sunat_response(_fixture("search_form.html")) == \
        "form_shell"      # the form re-rendered IS the shell shape
    assert classify_sunat_response(_fixture("sunat_error.html")) == \
        "error_page"
    assert classify_sunat_response("") == "empty"


def test_build_consulta_payload_the_captured_field_names():
    payload = build_consulta_payload(
        tipo="5", documento="0909210000",
        fec_inicio="01/06/2025", fec_fin="30/06/2025")
    assert payload["accion"] == "consultaporInformacionDetallada"
    assert payload["tipoConsulta"] == "14"
    assert payload["tipo"] == "5"
    assert payload["documento"] == "0909210000"


def test_sunat_import_query_the_captured_no_rows_state(monkeypatch):
    """The LIVE capture (the owner's manual empty consulta): the
    results page WITH the '1 a 0 de 0' marker - and (live find
    2026-12-05) the page ALSO carries the query form, so the marker
    decides: state 'results', 0 rows - never invented rows."""
    from buyerintel.shipments import sunat as mod
    from buyerintel.shipments.sunat_probe import count_rows

    calls: list = []

    def fake_fetch(url, *, data=None, session_cookies=None):
        calls.append((url, data))
        if data is None:
            return _fixture("search_form.html")   # the carga leg
        return _fixture("search_results.html")    # the consulta leg

    monkeypatch.setattr(mod, "_default_fetch", fake_fetch)
    out = sunat_import_query(tipo="5", documento="0909210000",
                             fec_inicio="01/06/2025",
                             fec_fin="30/06/2025",
                             fetch=fake_fetch)
    assert out["state"] == "results"
    assert count_rows(out["html"]) == 0           # the honest total
    assert len(calls) == 2                        # carga then consulta
    assert calls[1][1]["documento"] == "0909210000"


def test_sunat_import_query_the_error_page_is_honest(monkeypatch):
    from buyerintel.shipments import sunat as mod

    def fake_fetch(url, *, data=None, session_cookies=None):
        if data is None:
            return _fixture("search_form.html")
        return _fixture("sunat_error.html")

    monkeypatch.setattr(mod, "_default_fetch", fake_fetch)
    out = sunat_import_query(tipo="1", documento="20100047218",
                             fec_inicio="01/06/2025",
                             fec_fin="30/06/2025",
                             fetch=fake_fetch)
    assert out["state"] == "error_page"


def test_the_sunat_contract_is_recorded_end_to_end():
    """The recipe FILE waits for the results fixture (the recipes gate
    demands >= 5 named rows per fixture - a form fixture can't). The
    contract lives in the module + the fixtures: the payload builder
    matches the captured form exactly, and the fixtures are banked."""
    from buyerintel.config import CONFIG_DIR, load_yaml

    fdir = CONFIG_DIR.parent / "tests" / "fixtures" / "sunat"
    for name in ("search_form.html", "search_results.html",
                 "sunat_error.html"):
        assert (fdir / name).exists(), name
    form = parse_sunat_form((fdir / "search_form.html")
                            .read_text(encoding="latin-1"))
    # the payload builder's field names ARE the captured form's
    payload = build_consulta_payload(tipo="5", documento="0909210000",
                                     fec_inicio="01/06/2025",
                                     fec_fin="30/06/2025")
    for name in payload:
        assert name in form["fields"], name
    # and the matrix points at the recipe stub for when the results
    # fixture lands
    pe = [p for p in (load_yaml("shipments.yaml")
                      .get("disclosure_countries") or [])
          if p["country"] == "PE"][0]
    assert pe["recipe"] == "pe_sunat"
    assert pe["state"] == "verify_live"
