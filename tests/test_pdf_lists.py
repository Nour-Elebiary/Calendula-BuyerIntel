"""The PDF-list harvester (M10.9.11.3, the owner's adoption).

The fixture: tests/fixtures/pdf/pdf-test.pdf - the captured PDF (live
fetch 2026-12-04). A7: no network - the fixture is local; the fetch is
faked in the harvest tests.
"""

from __future__ import annotations

from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "pdf" / "pdf-test.pdf"


def _fixture_bytes() -> bytes:
    return FIXTURE.read_bytes()


def test_extract_pdf_on_the_captured_fixture():
    from buyerintel.sources.pdf_lists import extract_pdf

    out = extract_pdf(_fixture_bytes())
    assert out["pages"] == 1
    assert "PDF" in out["text"]
    assert not out["errors"]


def test_extract_pdf_honest_on_corrupt_data():
    from buyerintel.sources.pdf_lists import extract_pdf

    out = extract_pdf(b"not a pdf at all")
    assert out["errors"] and "extract" in out["errors"][0]
    assert out["pages"] == 0


def test_extract_pdf_without_the_package(monkeypatch):
    import buyerintel.sources.pdf_lists as mod

    def boom():
        raise ModuleNotFoundError("No module named 'pdfplumber'")

    monkeypatch.setattr(mod, "_import_pdfplumber", boom)
    out = mod.extract_pdf(b"%PDF-anything")
    assert out["errors"] == ["pdfplumber not installed (the pdf-lists "
                             "extra)"]
    assert out["pages"] == 0


def _harvest(session, monkeypatch, url="https://acme.example/catalog.pdf"):
    from buyerintel.sources import pdf_lists as mod

    monkeypatch.setattr(mod, "_default_fetch",
                        lambda u: _fixture_bytes())
    from buyerintel.sources.pdf_lists import harvest_pdf_list

    return harvest_pdf_list(session, url, fetch=None)


def test_harvest_reports_the_extraction(session, monkeypatch):
    out = _harvest(session, monkeypatch)
    assert out["pages"] == 1
    assert not out["errors"]
    # the text PDF has no tables - the honest extraction report
    assert out["rows_seen"] == 0


def test_harvest_from_a_table_fixture(session, monkeypatch):
    """A table-shaped PDF: the company column's rows become Companies
    (match-or-create); a second run dedupes."""
    from buyerintel.sources import pdf_lists as mod

    tables = [[["Company A", "contact@a.example"],
               ["Company B", "contact@b.example"],
               [None, None],
               ["1234", "not a name"]]]

    class _FakePage:
        def extract_text(self):
            return ""

        def extract_tables(self):
            return tables

    class _FakePdf:
        pages = [_FakePage()]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _FakePlumber:
        @staticmethod
        def open(data):
            return _FakePdf()

    monkeypatch.setattr(mod, "_import_pdfplumber", lambda: _FakePlumber)
    monkeypatch.setattr(mod, "_default_fetch", lambda u: b"%PDF")
    from buyerintel.sources.pdf_lists import harvest_pdf_list

    out = harvest_pdf_list(session, "https://acme.example/list.pdf",
                           column=0, fetch=None)
    assert out["rows_seen"] == 2
    assert out["created"] == 2
    from buyerintel.db.models import Company

    names = sorted(c.canonical_name for c in session.query(Company).all())
    assert names == ["Company A", "Company B"]
    # the second run: the match-or-create dedupes
    out2 = harvest_pdf_list(session, "https://acme.example/list.pdf",
                            column=0, fetch=None)
    assert out2["created"] == 0 and out2["matched"] == 2


def test_harvest_a_fetch_failure_is_honest(session, monkeypatch):
    from buyerintel.sources import pdf_lists as mod

    def boom(url):
        raise RuntimeError("refused")

    monkeypatch.setattr(mod, "_default_fetch", boom)
    from buyerintel.sources.pdf_lists import harvest_pdf_list

    out = harvest_pdf_list(session, "https://acme.example/x.pdf",
                           fetch=None)
    assert out["created"] == 0
    assert out["errors"] and "fetch" in out["errors"][0]
