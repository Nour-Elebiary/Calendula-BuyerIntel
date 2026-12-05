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

# the results table's total marker: '1 a 0 de 0' / '1 a 25 de 118'
# (live 2026-12-05: the marker sits in a td align="right")
_TOTAL_RE = re.compile(r"\b1 a \d+ de (\d+)\b", re.I)

# the tc=5 grouped row: [code(dup), name('--> X'), FOB, CIF, acot,
# DUAs, peso_neto, peso_bruto] - the live fixture's shape
_CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.I | re.S)
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_NUM_RE = re.compile(r"^-?[\d,]+(\.\d+)?$")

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
    'error_page' (the portal's own error), 'results' (the results
    table's '1 a N de M' total marker - LIVE FIND 2026-12-05: the
    results page ALSO contains the query form, so the form check
    must come SECOND; the first order misread every true results
    page as form_shell), 'form_shell' (the form re-rendered, no
    marker - the consulta did not answer), 'empty'."""
    if not html or not html.strip():
        return "empty"
    if ERROR_MARK in html:
        return "error_page"
    if _TOTAL_RE.search(html):
        return "results"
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


def _leg_fetcher(*, fetch=None):
    """The two legs MUST share one HTTP session: the carga leg sets
    the portal's session cookies and the consulta POST sends them
    (the browser's rendered results prove the contract - the FIRST
    _default_fetch created a fresh client per call, dropped the
    cookies, and the POST answered the form re-rendered = the
    'form_shell' mystery, found live 2026-12-05). Returns a
    two-arg fetch(url, data) that rides ONE client (or the injected
    test seam, unchanged)."""
    if fetch is not None:
        return lambda url, data=None: fetch(url, data=data)
    import httpx

    from buyerintel.shipments.us_bol import USER_AGENT

    client = httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=60,
        follow_redirects=True)

    def fetch_leg(url: str, data: dict | None = None) -> str:
        try:
            if data is None:
                return client.get(url).text
            return client.post(url, data=data).text
        except Exception:
            client.close()
            raise

    return fetch_leg


def sunat_import_query(*, tipo: str, documento: str, fec_inicio: str,
                       fec_fin: str, fetch=None) -> dict:
    """The two-leg consulta flow (carga -> post, the captured
    contract, ONE shared session - the carga's cookies ride the
    POST): returns {state, payload, url, html?} - the states are
    classify_sunat_response's; a 'results' state carries the html
    (the caller saves/parses it; the connector itself keeps no
    copy). NEVER invents rows."""
    url = f"{BASE}/cl-ad-consdepa/ConsImpoIAServlet"
    do_fetch = _leg_fetcher(fetch=fetch)
    payload = build_consulta_payload(tipo=tipo, documento=documento,
                                     fec_inicio=fec_inicio,
                                     fec_fin=fec_fin)
    try:
        # leg 1: establish the session state with the carga
        do_fetch(f"{BASE}/cl-ad-consdepa/ConsImpoIAServlet"
                 "?accion=cargarConsulta&tipoConsulta=14")
        # leg 2: the consulta POST (the carga's cookies ride it)
        html = do_fetch(url, data=payload)
    except Exception as exc:  # noqa: BLE001 - the network is not a crash
        return {"state": "error", "payload": payload, "url": url,
                "note": str(exc)[:160]}
    out = {"state": classify_sunat_response(html), "payload": payload,
           "url": url}
    if out["state"] == "results":
        out["html"] = html
    return out


def _num(s: str) -> float | None:
    """A SUNAT number ('453.02' / '1,234.56') or None when blank
    (never a guessed 0)."""
    s = (s or "").strip().replace(",", "")
    if not s or not _NUM_RE.match(s.replace(",", "") or s):
        if not s:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_partida_groups(html: str) -> list[dict]:
    """The tc=5 grouped rows (the live fixture's shape: header row
    'Importador | FOB US$ | CIF US$ | Acotación US$ | DUA's | Peso
    Neto | Peso Bruto', data rows of [code, name('--> X'), numbers]).
    The header row and the form rows are skipped; only the data rows
    are parsed. NEVER invents rows."""
    import html as html_mod

    out: list[dict] = []
    for tr in _ROW_RE.findall(html or ""):
        cells = [re.sub(r"\s+", " ",
                        _TAG_RE.sub("", html_mod.unescape(c))).strip()
                 for c in _CELL_RE.findall(tr)]
        cells = [c for c in cells if c]
        if len(cells) < 8 or cells[0] in ("Importador", "Aduana"):
            continue
        if "-->" in cells[1]:
            name = cells[1].split("-->", 1)[1].strip()
        else:
            name = cells[1]
        out.append({
            "code": cells[0].split()[0] if cells[0].split() else "",
            "name": name,
            "fob_usd": _num(cells[2]),
            "cif_usd": _num(cells[3]),
            "acotacion_usd": _num(cells[4]),
            "duas": _num(cells[5]),
            "peso_neto": _num(cells[6]),
            "peso_bruto": _num(cells[7]),
        })
    return out


def sunat_partida_query(*, partida: str, fec_inicio: str, fec_fin: str,
                        grupo: str = "1", orden: str = "fob",
                        donacion: str = "1", fetch=None) -> dict:
    """The tipoConsulta=5 DEDICATED partida view (the portal's own
    menu: 'Partida Arancelaria') - the LIVE FIND 2026-12-05: the
    tc=14 detailed view answers 0 rows for partida searches (the
    browser agrees), while tc=5 returns the REAL aggregates (the
    group rows: the importers with FOB/CIF/DUA counts). The contract
    (the captured JS): accion=consultarImportador, criterio = the
    partida (>= 9 digits - 6-digit codes are zero-padded to 10),
    grupo = the grouping (1 IMPORTADOR / 4 ADUANA / 6 PAIS),
    orden = fob, donacion = 1. Returns {state, groups?, importers,
    url} - the states are classify_sunat_response's; 'results'
    carries the parsed groups and the marker's importer count. NEVER
    invents rows."""
    partida = partida.strip()
    if len(partida) < 9:            # the captured JS: >= 9 digits
        partida = partida.ljust(10, "0")
    url = f"{BASE}/cl-ad-consdepa/ConsImpoIAServlet"
    do_fetch = _leg_fetcher(fetch=fetch)
    payload = {
        "accion": "consultarImportador", "tipoConsulta": "5",
        "fec_inicio": fec_inicio, "fec_fin": fec_fin,
        "criterio": partida, "grupo": grupo, "orden": orden,
        "donacion": donacion, "vig001278": "T",
    }
    try:
        do_fetch(f"{BASE}/cl-ad-consdepa/ConsImpoIAServlet"
                 "?accion=cargarConsulta&tipoConsulta=5")
        html = do_fetch(url, data=payload)
    except Exception as exc:  # noqa: BLE001 - the network is not a crash
        return {"state": "error", "payload": payload, "url": url,
                "note": str(exc)[:160]}
    state = classify_sunat_response(html)
    out: dict = {"state": state, "payload": payload, "url": url}
    if state == "results":
        out["html"] = html
        groups = parse_partida_groups(html)
        out["groups"] = groups
        total = _TOTAL_RE.search(html)
        out["importers"] = int(total.group(1)) if total else len(groups)
    return out
