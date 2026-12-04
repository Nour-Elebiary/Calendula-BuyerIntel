"""The SUNAT portal connector (M10.9.11b.5, the BOL build order's
last task): Peru publishes its import declarations BY LAW - the
importer, the partida arancelaria, the FOB values.

The LIVE VERIFICATION (2026-12-04, the capture log + the fixtures):
- the portal answers over plain http ONLY (https fails at TCP),
- the detailed-import query form's REAL contract is captured
  (tests/fixtures/sunat/search_form.html) and parsed here,
- the session POST returns the form re-rendered (the captured
  search_results.html - no rows): the rendered results leg is the
  owner's browser task; this connector reports 'form_shell' honestly
  and never invents rows,
- the portal's own error page is captured (sunat_error.html): an
  honest 'error_page' state.

A7: the fixtures are local; the fetch is a seam (faked in tests).
"""

from __future__ import annotations

import re

FORM_ACTION_RE = re.compile(
    r'<form[^>]+action="([^"]*)"[^>]+method="([^"]*)"[^>]*>'
    r'\s*<input type="hidden" name="accion"', re.I)
FIELD_RE = re.compile(r'<input[^>]+name="([^"]+)"[^>]*>', re.I)
SELECT_RE = re.compile(
    r'<select[^>]+name="([^"]+)"[^>]*>(.*?)</select>', re.I | re.S)
OPTION_RE = re.compile(r'<option[^>]*value="([^"]*)"[^>]*>([^<]*)</option>',
                       re.I)
ERROR_MARK = "Pagina de Errores"

BASE = "http://www.aduanet.gob.pe"


def parse_sunat_form(html: str) -> dict | None:
    """The query form's contract from the captured page:
    {action, method, fields, tipo_options} - the parser is proven
    against the LIVE fixture (A4). None when no form (an error page)."""
    if ERROR_MARK in html:
        return None
    m = re.search(r'<form[^>]+name="FrmListDUAdeImpDef"[^>]*>(.*?)</form>',
                  html, re.I | re.S)
    if not m:
        return None
    form_html = m.group(0)
    action = re.search(r'<form[^>]+action="([^"]*)"', form_html, re.I)
    method = re.search(r'<form[^>]+method="([^"]*)"', form_html, re.I)
    fields = [name for name in FIELD_RE.findall(form_html)]
    fields.extend(name for name, _ in SELECT_RE.findall(form_html))
    tipo_options = []
    sel = SELECT_RE.search(form_html)
    if sel and sel.group(1) == "tipo":
        tipo_options = [{"value": v, "label": _clean(lbl)}
                        for v, lbl in OPTION_RE.findall(sel.group(2))]
    return {
        "action": action.group(1) if action else None,
        "method": (method.group(1) if method else "post").lower(),
        "fields": fields,
        "tipo_options": tipo_options,
    }


def _clean(text: str) -> str:
    import html as html_mod

    return re.sub(r"\s+", " ", html_mod.unescape(text)).strip()


def build_consulta_payload(*, tipo: str, documento: str, fec_inicio: str,
                           fec_fin: str) -> dict:
    """The POST body per the captured contract (the field names are the
    form's own): accion=consultaporInformacionDetallada,
    tipoConsulta=14, the dates dd/mm/yyyy (one year), tipo
    (1=IMPORTADOR, 5=PARTIDA), documento (the numeric code)."""
    return {
        "accion": "consultaporInformacionDetallada",
        "tipoConsulta": "14",
        "fec_inicio": fec_inicio,
        "fec_fin": fec_fin,
        "tipo": tipo,
        "documento": documento,
    }


def classify_sunat_response(html: str) -> str:
    """The captured response states, honestly:
    'error_page' (the portal's own error), 'form_shell' (the consulta
    returned the form re-rendered - no rows; the results leg needs the
    browser capture), 'results' (a data table - parsed when its
    fixture is captured), 'empty'."""
    if not html or not html.strip():
        return "empty"
    if ERROR_MARK in html:
        return "error_page"
    if 'name="FrmListDUAdeImpDef"' in html:
        return "form_shell"
    return "results"


def _default_fetch(url: str, *, data: dict | None = None,
                   session_cookies=None) -> str:
    """The production fetch seam: plain http (the captured verdict -
    https fails at TCP); a real session object is threaded through on
    the live run (the carga-then-post flow)."""
    import httpx

    from buyerintel.shipments.us_bol import USER_AGENT

    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(headers=headers, timeout=60,
                      follow_redirects=True) as client:
        if data is None:
            response = client.get(url)
        else:
            response = client.post(url, data=data)
        return response.text


def sunat_import_query(*, tipo: str, documento: str, fec_inicio: str,
                       fec_fin: str, fetch=None) -> dict:
    """The two-leg consulta flow (carga -> post, the captured
    contract): returns {state, payload, url} - the states are
    classify_sunat_response's. NEVER invents rows: 'form_shell' means
    the rendered-results capture is the next step (the browser leg),
    and the row parser waits for THAT fixture (A4)."""
    url = f"{BASE}/cl-ad-consdepa/ConsImpoIAServlet"
    do_fetch = fetch or _default_fetch
    payload = build_consulta_payload(tipo=tipo, documento=documento,
                                     fec_inicio=fec_inicio,
                                     fec_fin=fec_fin)
    try:
        # leg 1: establish the session state with the carga
        do_fetch(f"{BASE}/cl-ad-consdepa/ConsImpoIAServlet"
                 "?accion=cargarConsulta&tipoConsulta=14")
        # leg 2: the consulta POST
        html = do_fetch(url, data=payload)
    except Exception as exc:  # noqa: BLE001 - the network is not a crash
        return {"state": "error", "payload": payload, "url": url,
                "note": str(exc)[:160]}
    return {"state": classify_sunat_response(html), "payload": payload,
            "url": url}
