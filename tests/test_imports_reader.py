"""Reader tests (04_M9 s9.2 + s9.6, task M9.2.1).

Every fixture from tests/fixtures/imports/ gets a test that checks the
detected sheet, header row and column count against its golden
`<name>.expected.json` (s9.6: "a test per fixture checks detected sheet,
header row and column count"). Plus: .xls rejection, hyperlink recovery,
title-row notes, size guards.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from buyerintel.imports.reader import SheetPart, read_file

FIXTURES = Path(__file__).parent / "fixtures" / "imports"

# the ten fixtures of s9.6; profile_links has two file variants
FIXTURE_FILES = [
    "clean_english.xlsx",
    "german_headers.csv",
    "title_and_group.xlsx",
    "two_line_headers.xlsx",
    "accented_cp1252.csv",
    "names_only.csv",
    "profile_links.xlsx",
    "profile_links.csv",
    "mixed_contact.csv",
    "hall_sections.csv",
    "multi_sheet.xlsx",
]


def _golden(stem: str) -> dict:
    return json.loads((FIXTURES / f"{stem}.expected.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("fixture_file", FIXTURE_FILES)
def test_fixture_sheets_header_row_and_columns(fixture_file):
    stem = Path(fixture_file).stem
    golden = _golden(stem)
    parts = read_file(FIXTURES / fixture_file)

    # the xlsx fixture and the csv variant of fixture 7 are separate files:
    # match the golden parts by sheet name (csv parts have sheet "")
    if fixture_file.endswith(".xlsx"):
        expected = [e for e in golden["expected_parts"] if e["sheet"]]
    else:
        expected = [e for e in golden["expected_parts"] if not e["sheet"]]

    assert len(parts) == len(expected), [p.label for p in parts]
    for part, exp in zip(parts, expected, strict=False):
        assert isinstance(part, SheetPart)
        assert part.sheet == exp["sheet"], part.label
        assert part.header_row == exp["header_row"], part.label
        assert part.header == exp["header"], part.label
        assert len(part.rows) == exp["n_rows"], part.label


def test_clean_english_content_survives():
    parts = read_file(FIXTURES / "clean_english.xlsx")
    part = parts[0]
    assert part.rows[0][0] == "Alpen Kräuter GmbH"
    assert part.notes is None  # no title rows


def test_title_rows_become_notes():
    parts = read_file(FIXTURES / "title_and_group.xlsx")
    part = parts[0]
    assert part.notes is not None
    assert "Biofach 2026" in part.notes
    golden = _golden("title_and_group")
    assert golden["notes_contains"] in part.notes
    # no title text leaked into the data rows
    assert all("Biofach 2026 Exhibitor" not in " ".join(r) for r in part.rows)


def test_two_line_headers_joined():
    parts = read_file(FIXTURES / "two_line_headers.xlsx")
    part = parts[0]
    assert part.header[0] == "Company Name"
    assert part.header[2] == "Contact Email"
    assert part.header[3] == "Contact Phone"
    assert part.header[4] == "Website"  # empty upper cell dropped
    assert part.header_row == 1


def test_accented_cp1252_decoded():
    parts = read_file(FIXTURES / "accented_cp1252.csv")
    part = parts[0]
    assert part.rows[0][0] == "Krämer & Söhne"  # cp1252 decoded via ladder
    assert part.rows[1][0] == "Café Naturel"


def test_hyperlinks_recovered_from_xlsx():
    parts = read_file(FIXTURES / "profile_links.xlsx")
    part = parts[0]
    golden = _golden("profile_links")
    assert len(part.hyperlinks) == golden["hyperlink_rows"]
    # all targets share one host (the source site) and sit next to the text
    urls = list(part.hyperlinks.values())
    assert all(u.startswith("https://expo-portal.example/") for u in urls)
    first_row, first_col = next(iter(part.hyperlinks))
    assert part.rows[first_row][first_col] == "Profilo Uno"


def test_csv_variant_has_no_hyperlinks():
    parts = read_file(FIXTURES / "profile_links.csv")
    assert parts[0].hyperlinks == {}


def test_hall_section_rows_pass_through():
    """Reader keeps section-label rows; filtering them is rows.py (M9.2.3)."""
    parts = read_file(FIXTURES / "hall_sections.csv")
    part = parts[0]
    assert ["Hall 3", ""] in part.rows
    assert ["Product group: Teas", ""] in part.rows


def test_multi_sheet_cover_and_hidden_ignored():
    parts = read_file(FIXTURES / "multi_sheet.xlsx")
    assert [p.sheet for p in parts] == ["Exhibitors"]  # Cover has no header,
    # hidden sheet ignored
    assert all("Do Not Import" not in " ".join(r) for p in parts for r in p.rows)


def test_xls_rejected_with_clear_message(tmp_path):
    path = tmp_path / "old.xls"
    path.write_bytes(b"fake")
    with pytest.raises(ValueError, match="Save the file as .xlsx"):
        read_file(path)


def test_unsupported_suffix_rejected(tmp_path):
    path = tmp_path / "data.docx"
    path.write_bytes(b"fake")
    with pytest.raises(ValueError, match="Unsupported import format"):
        read_file(path)


def test_oversized_file_rejected(tmp_path):
    path = tmp_path / "huge.csv"
    path.write_text("Name\n" + "x" * 64 + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="too large"):
        read_file(path, max_bytes=32)


def test_oversized_row_count_rejected(tmp_path):
    path = tmp_path / "many.csv"
    path.write_text("Name\nrow\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rows"):
        read_file(path, max_rows=1)


def test_label_format():
    parts = read_file(FIXTURES / "multi_sheet.xlsx")
    assert parts[0].label == "multi_sheet.xlsx#Exhibitors"
    parts = read_file(FIXTURES / "german_headers.csv")
    assert parts[0].label == "german_headers.csv"
