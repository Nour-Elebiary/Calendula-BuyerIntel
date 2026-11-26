"""Row conversion tests (04_M9 s9.4 + s9.6, task M9.2.3).

Fixtures 7-9 produce the expected IntakeRows (with goldens), no company is
built from a title/section/total row, and the conversion rules (mixed
contact cells, bracket country, hyperlinks, skip reasons) are covered.
"""

from __future__ import annotations

import json
from pathlib import Path

from buyerintel.imports.detect import detect_columns
from buyerintel.imports.reader import read_file
from buyerintel.imports.rows import rows_from_part
from buyerintel.intake.config import load_intake_config
from buyerintel.intake.core import IntakeRow

FIXTURES = Path(__file__).parent / "fixtures" / "imports"


def _proposal(fixture_file: str):
    part = read_file(FIXTURES / fixture_file)[0]
    return part, detect_columns(part, config=load_intake_config())


def _golden(fixture_stem: str) -> dict:
    return json.loads((FIXTURES / f"{fixture_stem}.expected.json").read_text(encoding="utf-8"))


def _expected_intake(fixture_file: str) -> list[dict]:
    part, _ = _proposal(fixture_file)
    for entry in _golden(Path(fixture_file).stem)["expected_parts"]:
        if entry["sheet"] == part.sheet and "expected_intake" in entry:
            return entry["expected_intake"]
    raise AssertionError(f"no expected_intake for {fixture_file}")


# ----------------------------------------------------- fixtures 7-9 (s9.6)


def test_fixture7_xlsx_profile_links():
    part, proposal = _proposal("profile_links.xlsx")
    result = rows_from_part(part, proposal)
    expected = _expected_intake("profile_links.xlsx")
    assert len(result.rows) == len(expected) == 4
    assert not result.errors
    for row, exp in zip(result.rows, expected, strict=False):
        assert isinstance(row, IntakeRow)
        assert row.name == exp["name"]
        assert row.country == exp["country"]
        assert row.profile_url == exp["profile_url"]
        assert row.website is None  # link host is the source site


def test_fixture7_csv_profile_links():
    part, proposal = _proposal("profile_links.csv")
    result = rows_from_part(part, proposal)
    expected = _expected_intake("profile_links.csv")
    assert len(result.rows) == len(expected) == 3
    for row, exp in zip(result.rows, expected, strict=False):
        assert row.name == exp["name"]
        assert row.profile_url == exp["profile_url"]


def test_fixture8_mixed_contact_routed():
    part, proposal = _proposal("mixed_contact.csv")
    result = rows_from_part(part, proposal)
    expected = _expected_intake("mixed_contact.csv")
    assert len(result.rows) == len(expected) == 4
    assert not result.errors
    for row, exp in zip(result.rows, expected, strict=False):
        assert row.name == exp["name"]
        assert row.emails == exp.get("emails", [])
        assert row.phones == exp.get("phones", [])
        assert row.website == exp.get("website")


def test_fixture9_groups_and_no_label_rows():
    part, proposal = _proposal("hall_sections.csv")
    result = rows_from_part(part, proposal)
    expected = _expected_intake("hall_sections.csv")
    assert len(result.rows) == len(expected) == 4  # 6 csv rows - 2 labels
    assert not result.errors
    for row, exp in zip(result.rows, expected, strict=False):
        assert row.name == exp["name"]
        assert row.booth == exp["booth"]
        assert row.extra.get("group") == exp.get("group")
    # no company from a section row
    assert all(row.name not in {"Hall 3", "Product group: Teas"} for row in result.rows)


# ---------------------------------------------------------- s9.4 skip rules


def test_total_and_repeated_header_skipped():
    part, proposal = _proposal("hall_sections.csv")
    part.rows = part.rows + [
        ["total", ""],
        ["Count", ""],
        ["PAGE", ""],
        ["Name", "Booth"],  # repeated header
        ["A", ""],  # fewer than 2 characters
    ]
    result = rows_from_part(part, proposal)
    # the four original data rows survive; the five appended junk rows do not
    assert [row.name for row in result.rows] == [
        "Alpha Natur GmbH",
        "Beta Gewürz AG",
        "Gamma Herbs Ltd",
        "Delta Tea Co",
    ]
    reasons = {e["reason"] for e in result.errors}
    assert any("junk name" in r for r in reasons)
    assert any("repeated header" in r for r in reasons)
    assert any("name too short" in r for r in reasons)
    # {row, reason} shape with 1-based sheet row numbers (header row 1)
    assert result.errors[0]["row"] >= 2


# --------------------------------------------------------- s9.4 name rules


def test_bracket_country_moved():
    part, proposal = _proposal("hall_sections.csv")
    part.rows = [["Acme Ltd (UK)", "A1"], ["Beta (DEU)", "B2"]]
    result = rows_from_part(part, proposal)
    assert result.rows[0].name == "Acme Ltd"
    assert result.rows[0].country == "United Kingdom"
    assert result.rows[1].name == "Beta"
    assert result.rows[1].country == "Germany"


def test_bracket_not_a_country_stays():
    part, proposal = _proposal("hall_sections.csv")
    part.rows = [["Acme Ltd (sold)", "A1"]]
    result = rows_from_part(part, proposal)
    assert result.rows[0].name == "Acme Ltd (sold)"
    assert result.rows[0].country is None


def test_bracket_country_not_overwritten():
    part, proposal = _proposal("hall_sections.csv")
    part.header = ["Name", "Country", "Booth"]
    part.rows = [["Acme Ltd (UK)", "", "A1"], ["Beta Co", "Germany", "B2"]]
    proposal.columns["Country"] = {"role": "country", "score": 1.0, "method": "evidence"}
    result = rows_from_part(part, proposal)
    assert result.rows[0].country == "United Kingdom"  # country was empty
    assert result.rows[1].country == "Germany"  # kept


# ---------------------------------------------------- multi-value cells


def test_multi_website_first_wins_rest_social():
    part, proposal = _proposal("hall_sections.csv")
    part.header = ["Name", "Website"]
    part.rows = [["Multi GmbH", "a.example b.example"]]
    proposal.columns["Website"] = {"role": "website", "score": 1.0, "method": "evidence"}
    result = rows_from_part(part, proposal)
    assert result.rows[0].website == "a.example"
    assert result.rows[0].social_urls == ["b.example"]


def test_unmapped_columns_in_extra_verbatim():
    part, proposal = _proposal("hall_sections.csv")
    part.header = ["Name", "Booth", "Internal Note"]
    part.rows = [["Alpha", "A1", "call monday"]]
    proposal.unmapped = ["Internal Note"]
    result = rows_from_part(part, proposal)
    assert result.rows[0].extra["Internal Note"] == "call monday"


def test_ignore_role_column_dropped():
    part, proposal = _proposal("hall_sections.csv")
    part.header = ["Name", "Booth", "Checked"]
    part.rows = [["Alpha", "A1", "yes"]]
    proposal.columns["Checked"] = {"role": "ignore", "score": 1.0, "method": "llm"}
    result = rows_from_part(part, proposal)
    assert "Checked" not in result.rows[0].extra


def test_registries_landed_for_intake():
    part, proposal = _proposal("hall_sections.csv")
    part.header = ["Name", "VAT Number", "Registration Number"]
    part.rows = [["Alpha", "DE123456789", "HRB 12345"]]
    proposal.columns["VAT Number"] = {"role": "vat_id", "score": 1.0, "method": "evidence"}
    proposal.columns["Registration Number"] = {
        "role": "registry_id",
        "score": 1.0,
        "method": "evidence",
    }
    result = rows_from_part(part, proposal)
    assert result.rows[0].extra["vat_id"] == "DE123456789"
    assert result.rows[0].extra["registry_id"] == "HRB 12345"


# ---------------------------------------------------------- hyperlinks


def test_hyperlink_mixed_hosts_become_website():
    part, proposal = _proposal("profile_links.xlsx")
    # different host per row: not a source site -> targets become website
    part.hyperlinks = {(0, 0): "https://acme.example/home", (1, 0): "https://beta.example/"}
    result = rows_from_part(part, proposal)
    assert result.rows[0].website == "https://acme.example/home"
    assert result.rows[1].website == "https://beta.example/"
    assert result.rows[0].profile_url is None


def test_hyperlink_profiles_still_win():
    part, proposal = _proposal("profile_links.xlsx")
    result = rows_from_part(part, proposal)
    assert result.rows[0].profile_url == "https://expo-portal.example/exhibitor/2"


def test_hyperlink_not_used_when_profile_url_mapped():
    part, proposal = _proposal("profile_links.csv")
    part.hyperlinks = {(0, 0): "https://elsewhere.example/x"}
    result = rows_from_part(part, proposal)
    # Profile URL column is mapped; the hyperlink does not override it
    assert result.rows[0].profile_url == "https://expo-portal.example/exhibitor/2"


# ------------------------------------------------------------ no name column


def test_missing_name_column_all_errors():
    part, proposal = _proposal("hall_sections.csv")
    proposal.columns.pop("Name")
    proposal.unmapped.append("Name")
    result = rows_from_part(part, proposal)
    assert result.rows == []
    assert len(result.errors) == len(part.rows)
    assert all("name" in e["reason"].lower() for e in result.errors)


def test_names_only_rows_are_data():
    part, proposal = _proposal("names_only.csv")
    result = rows_from_part(part, proposal)
    assert len(result.rows) == 4
    assert not result.errors
    assert all(row.extra == {} for row in result.rows)
