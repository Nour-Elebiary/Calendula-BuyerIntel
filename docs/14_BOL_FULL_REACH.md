# 14 — BOL Full Reach (the bill-of-lading capture & use plan)

Written 2026-12-04 per the owner's directive: capture and use as much
bill-of-lading data as possible — for market analytics and for knowing
which companies are in the market, what they import of the products we
deal with (from Egypt, from us, or from competitors), when, how much.
Coverage target: ALL countries, Asia and Europe included.

The one physical law this plan cannot change: **each country decides
what its customs publish.** Company-level trade records are public by
law in a minority of jurisdictions; the EU makes publishing importer
names ILLEGAL (statistical confidentiality); most of Asia/Africa/Middle
East sells records only through vendors. Everything else is
reconstructed. The plan is honest about which layer each flow can reach.

---

## 1. The layered architecture (five layers, cheapest first)

### Layer 1 — free, company-level (the actual BOL records)

| Source | Coverage | Access | State |
| --- | --- | --- | --- |
| **ImportYeti** (the existing `us_bol` source, M7) | US ocean imports 2015→, ~70M+ BOLs; the SHIPPER field is the world's exporter — **Egyptian and Asian suppliers appear by name** | public company pages, no login, paced 3s | built (fixtures for the product/HS search flow pending — M10.9.11b.1) |
| **Public-by-law national customs portals** | the disclosure countries (verify live at build time): Peru (SUNAT), Mexico, Panama, Costa Rica, Colombia (DIAN), Paraguay, Uruguay, Ecuador, Chile, Sri Lanka, Philippines, Kenya, Israel, India (restricted ~2019 — verify what remains openly searchable), Pakistan, Taiwan (vendor-only — verify) | per-portal recipe (the class-recipe system) | to build — one recipe per portal, fixture-first (A4) |
| **Trase** (trase.earth) | company-level supply chains for Brazil/agri commodities (soy, beef, coffee…) | free, downloadable datasets | optional connector when agri HS codes matter |
| **Open Supply Hub** | production facilities + the brands listing them (not BOL, but the supplier graph) | free search + downloads; API paid | optional |

US exports note: vessel EXPORT manifests were made confidential by CBP
(2017) — do not plan on US-export company-level records.

### Layer 2 — free, aggregate (the market backdrop; no names, full countries)

| Source | What it gives | Access |
| --- | --- | --- |
| **UN Comtrade** (+ Comtrade Plus) | HS6 flows every country↔every country, monthly/annual — THE global backdrop incl. Egypt↔world | free tier (key for higher volume) |
| **USITC DataWeb / USA Trade Online** | US imports/exports by HS × country, free CSV | free, no key |
| **Eurostat Comext** | EU per-member-state imports by HS × partner (the legal substitute for EU company data) | free bulk download |
| **WITS / BACI (CEPII)** | World Bank trade stats / reconciled HS6 panel | free |
| **Atlas of Economic Complexity** | country×HS trade + complexity metrics, free API | free |

Layer 2 answers the market-analytical questions at full coverage:
market size, price/unit-value benchmarking (value/qty), growth,
seasonality, competitor COUNTRIES' share shifts. Unit values from
Comtrade + the pipeline's `default_unit_value_usd` fallback make
value estimates honest where qty-only records exist.

### Layer 3 — mirror mining (reconstructing closed flows)

For flows where NEITHER side publishes company-level (e.g., Egypt→EU):
- **Mirror data**: the partner's records where available (the US shows
  Egypt→US with names; Eurostat shows Egypt→DE at HS level; Comtrade
  shows Egypt→world).
- **Cross-partner company graphs**: an Egyptian exporter shipping to a
  US importer appears in the US BOL; the SAME exporter's other buyers
  surface from the other disclosure countries' records — the company
  graph grows country by country.
- **Diff mining over time**: new-entrant detection (an HS-code's
  importer set grows → the new name is a lead), supplier-switch
  detection (the consignee's shipper changes → an open buyer).

### Layer 4 — paid gate (optional, the existing pattern)

The M7 `paid_gate` pattern extends to trade data: ImportYeti's paid
API/downloads (≤25k rows/file, incl. Mexico + US exports), TradeInt /
Volza / PIERS credits when the owner chooses. The CSV importer accepts
ANY vendor export — buying data once beats scraping forever for bulk.

### Layer 5 — the pipeline's own ingestion (exists, M7)

`shipments-import` (the generic CSV importer: column aliases for any
layout, match-or-create companies, dedupe) + the forecast model
(expected next order window, seasonality) + the M5 scoring wire-ins
(shipment recency → timing points). Bulk acquisitions land through
here regardless of source.

## 2. The Egypt play (the owner's market)

1. **Who imports our products from Egypt**: Layer 1 — search the US BOL
   corpus by HS code/product → importers; filter shipper country = EG
   → the US buyers of Egyptian product in our categories.
2. **Our competitors' flows**: the same records list competing Egyptian
   shippers per consignee — volumes, frequency, seasonality.
3. **Who imports from elsewhere (the substitution map)**: the same
   HS-code importer set shows buyers currently sourcing from India,
   China, Turkey… — leads with an active need and an incumbent to beat.
4. **Egypt-bound flows**: Egypt's customs are closed; US export
   manifests confidential. Honest ceiling: aggregate (Comtrade) + the
   mirror layer. The owner's competitive advantage abroad is where the
   free company-level data lives (US-first, then the disclosure
   countries).
5. **EU buyers**: no company-level legally exists — Comext at HS level
   gives the per-country demand; the company names come from the
   recipe-based web paths (the expos/directories/chambers pipeline),
   not customs. The two pipelines cross-match on company names.

## 3. The build order (each its own completed commit)

| Task | Delivers |
| --- | --- |
| **M10.9.11b.1** | the ImportYeti PRODUCT/HS search flow: live-capture a search page + a company profile (the owner's machine), write the parsers from the fixtures, wire `fetch_shipments` for the product mode; tests first |
| **M10.9.11b.2** | the country-matrix module: `config/shipments.yaml` gains the disclosure-countries list + per-portal recipe stubs (marked `verify_live`); a `shipments-sources` CLI row showing each source's state honestly |
| **M10.9.11b.3** | the Comtrade/USITC/Comext aggregate connector(s): free tier fetch → the HS-code market tables (size, unit values, growth, seasonality) the forecast + SCORE consume |
| **M10.9.11b.4** | the SHIPMENTS_SCAN job: per tracked HS code, diff the importer set → new entrants + supplier switches → leads into the tier/SCORE flow; the competitor map (shipper-side) |
| **M10.9.11b.5** | the disclosure-country portal recipes, one per verified portal (SUNAT first — the live verification IS the fixture capture), reusing the class-template selector ladders |

## 4. Legal & A3 notes

US sea BOLs are public records (19 CFR 103.31) — business data only,
no personal data. National portals: scrape only what the law publishes;
respect per-portal pacing; never touch pre-clearance or
confidential-kept fields. The EU: aggregate only — attempting
company-level EU customs data is not pursued (it does not legally
exist). ImportYeti public pages: paced, public-only, robots-checked at
build time; bulk needs → the paid download, not scraping.

## 5. Provenance

The coverage/vendor landscape verified 2026-12-04 (websearch, capture
log): ImportYeti free = US sea 2015+, ~70M+ records, MCP server +
paid API; PIERS/Datamyne/Volza/TradeInt = the paid global layer; the
aggregate sources are the UN/World Bank/US Census/Eurostat/Harvard
free services. Each portal's live status verifies at build time (A4) —
the matrix above marks every unverified row `verify_live`.
