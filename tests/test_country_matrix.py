"""The country matrix (M10.9.11b.2, the BOL build order's second
task): the disclosure-countries list + the per-portal recipe stubs in
config/shipments.yaml (marked verify_live - the live verification IS
the fixture capture, done per portal at build time) + the honest
state view (the built sources vs the stubs vs the CSV fallback) +
the `shipments-sources` CLI.

A7: config-only + the loader; no network.
"""

from __future__ import annotations

from buyerintel.shipments.country_matrix import matrix_rows


def test_the_matrix_lives_in_the_config_and_is_honest():
    from buyerintel.config import load_yaml

    matrix = load_yaml("shipments.yaml").get("disclosure_countries") or []
    assert len(matrix) >= 10          # the plan's disclosure list
    for portal in matrix:
        assert portal["country"], portal
        assert portal["portal"], portal
        assert portal["base_url"].startswith("http"), portal
        assert portal["state"] in ("verify_live", "restricted",
                                   "vendor_only"), portal
        assert portal["recipe"], portal
    by_country = {p["country"]: p for p in matrix}
    assert "PE" in by_country         # SUNAT first
    assert by_country["IN"]["state"] == "restricted"   # ~2019
    assert by_country["TW"]["state"] == "vendor_only"


def test_matrix_rows_the_built_sources_lead():
    rows = matrix_rows()
    by_name = {r["name"]: r for r in rows}
    # the built source shows built - honestly
    assert by_name["us_bol"]["state"] == "built"
    assert "ImportYeti" in by_name["us_bol"]["coverage"]
    # the CSV importer is the named fallback
    assert by_name["csv_import"]["state"] == "fallback"
    # the disclosure portals appear as verify_live rows
    pe = [r for r in rows if r["country"] == "PE"]
    assert pe and pe[0]["state"] == "verify_live"
    assert pe[0]["portal"] == "SUNAT"


def test_matrix_rows_count_and_shape():
    rows = matrix_rows()
    assert len(rows) >= 12
    for r in rows:
        assert {"name", "state", "country", "portal", "what_is_needed"} \
            <= set(r)
