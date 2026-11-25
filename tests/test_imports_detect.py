"""Column role detection tests (04_M9 s9.3 + s9.6, task M9.2.2).

Golden acceptance: on the ten s9.6 fixtures at least 95 percent of columns
receive the expected role. Plus: memo use/validation (method `memo`), the
masked LLM fallback (fake LLM injected, method `llm`), contradiction checks,
confidence math and the s9.3.9 storage shape.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from buyerintel.imports.detect import (
    ROLES,
    detect_columns,
    memo_signature,
)
from buyerintel.imports.reader import SheetPart, read_file
from buyerintel.intake.config import load_intake_config

FIXTURES = Path(__file__).parent / "fixtures" / "imports"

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


def _part(fixture_file: str) -> SheetPart:
    return read_file(FIXTURES / fixture_file)[0]


def _expected_roles(fixture_file: str) -> dict[str, str]:
    golden = json.loads(
        (FIXTURES / f"{Path(fixture_file).stem}.expected.json").read_text(encoding="utf-8")
    )
    want_sheet = _part(fixture_file).sheet
    for part in golden["expected_parts"]:
        if part["sheet"] == want_sheet:
            return part["expected_roles"]
    raise AssertionError(f"no golden part for sheet {want_sheet!r}")


# ------------------------------------------------------- golden acceptance


@pytest.mark.parametrize("fixture_file", FIXTURE_FILES)
def test_fixture_expected_roles(fixture_file):
    part = _part(fixture_file)
    proposal = detect_columns(part, config=load_intake_config())
    expected = _expected_roles(fixture_file)
    wrong = {
        col: (expected[col], proposal.columns.get(col, {}).get("role"))
        for col in expected
        if proposal.columns.get(col, {}).get("role") != expected[col]
    }
    assert not wrong, wrong
    # every mapped role is from the s9.3 set and has method+score
    for entry in proposal.columns.values():
        assert entry["role"] in ROLES | {"ignore"}
        assert entry["method"] in {"evidence", "memo", "llm"}
        assert 0.0 <= entry["score"] <= 1.0


def test_golden_overall_at_least_95_percent():
    correct = total = 0
    for fixture_file in FIXTURE_FILES:
        part = _part(fixture_file)
        proposal = detect_columns(part, config=load_intake_config())
        expected = _expected_roles(fixture_file)
        for col, role in expected.items():
            total += 1
            if proposal.columns.get(col, {}).get("role") == role:
                correct += 1
    assert total >= 30
    assert correct / total >= 0.95, f"{correct}/{total}"


def test_clean_english_confidence_full():
    part = _part("clean_english.xlsx")
    proposal = detect_columns(part, config=load_intake_config())
    assert proposal.columns["Name"] == {
        "role": "name",
        "score": pytest.approx(1.0),
        "method": "evidence",
    }
    assert proposal.confidence == pytest.approx(1.0)  # name/website/email/country all 1.0
    # Booth is in the alias list: nothing unmapped here
    assert proposal.unmapped == []


def test_mixed_contact_header_person_name():
    part = _part("mixed_contact.csv")
    proposal = detect_columns(part, config=load_intake_config())
    assert proposal.columns["Contact"]["role"] == "person_name"
    # the cell contents are ambiguous per-cell: no email/phone value evidence
    assert proposal.columns["Contact"]["method"] == "evidence"


def test_names_only_profile_url_variants():
    part = _part("profile_links.csv")
    proposal = detect_columns(part, config=load_intake_config())
    assert proposal.columns["Profile URL"]["role"] == "profile_url"
    assert proposal.columns["Profile URL"]["score"] >= 0.85


# ------------------------------------------------------------------- memo


def test_memo_signature_is_sorted_normalized_sha256():
    assert memo_signature(["Website", "Name"]) == memo_signature(
        ["WEBSITE", "name"]
    )  # order/case irrelevant

    assert len(memo_signature(["a", "b"])) == 64


def test_memo_mapping_used_with_method_memo():
    part = _part("clean_english.xlsx")
    memo = {
        "Name": "name",
        "Website": "website",
        "Email": "email",
        "Phone": "phone",
        "Country": "country",
        "City": "city",
        "Booth": "booth",
    }
    proposal = detect_columns(part, config=load_intake_config(), memo_mapping=memo)
    for col in memo:
        assert proposal.columns[col]["method"] == "memo", col
        assert proposal.columns[col]["role"] == memo[col]


def test_memo_rejected_when_value_evidence_falls():
    part = _part("clean_english.xlsx")
    memo = {"Name": "name", "Website": "email"}  # Website is no email column
    proposal = detect_columns(part, config=load_intake_config(), memo_mapping=memo)
    assert proposal.columns["Website"]["method"] == "evidence"
    assert proposal.columns["Website"]["role"] == "website"
    assert "memo rejected" in " ".join(proposal.warnings).lower()


# ------------------------------------------------------------ LLM fallback


class FakeLLM:
    def __init__(self, answer: dict):
        self.answer = answer
        self.calls: list[dict] = []

    def complete_json(self, prompt, *, schema, task, data_class="public", **kwargs):
        self.calls.append(
            {"prompt": prompt, "schema": schema, "task": task, "data_class": data_class}
        )
        return self.answer


def _ambiguous_part() -> SheetPart:
    """No name column detected: 'Kolonne' holds duplicate company names
    (name value evidence needs 90 percent uniqueness) and 'Detaljer' holds
    one-host profile URLs."""
    rows = [
        ["Nord Kräuter", "https://portal.example/p/1"],
        ["Nord Kräuter", "https://portal.example/p/2"],
        ["Süd Gewürz", "https://portal.example/p/3"],
        ["Ost Tee", "https://portal.example/p/4"],
    ]
    return SheetPart(
        sheet="", label="t.csv", header_row=1, header=["Kolonne", "Detaljer"], rows=rows
    )


def test_llm_fallback_when_no_name_column():
    llm = FakeLLM({"columns": {"Kolonne": "name", "Detaljer": "ignore"}})
    proposal = detect_columns(_ambiguous_part(), config=load_intake_config(), llm=llm)
    assert len(llm.calls) == 1  # exactly ONE call
    assert llm.calls[0]["task"] == "bulk_extraction"
    assert llm.calls[0]["data_class"] == "public"
    assert proposal.columns["Kolonne"]["role"] == "name"
    assert proposal.columns["Kolonne"]["method"] == "llm"
    assert proposal.columns["Detaljer"]["role"] == "ignore"
    assert proposal.columns["Detaljer"]["method"] == "llm"


def test_llm_prompt_values_are_masked():
    llm = FakeLLM({"columns": {"Info": "email"}})
    rows = [
        ["info@alpha.example"],
        ["info@alpha-ex123.example"],
        ["office@gamma.example"],
    ]
    part = SheetPart(sheet="", label="t.csv", header_row=1, header=["Info"], rows=rows)
    detect_columns(part, config=load_intake_config(), llm=llm)
    prompt = llm.calls[0]["prompt"]
    assert "info@alpha.example" not in prompt  # local part masked
    assert "x@alpha.example" in prompt
    assert "alpha-ex123" not in prompt  # digits replaced
    assert "x@alpha-ex999.example" in prompt


def test_llm_email_role_rejected_without_at():
    llm = FakeLLM({"columns": {"Spalte1": "email"}})
    rows = [["x"], ["x"], ["x"]]  # identical values: no evidence at all
    part = SheetPart(sheet="", label="t.csv", header_row=1, header=["Spalte1"], rows=rows)
    proposal = detect_columns(part, config=load_intake_config(), llm=llm)
    assert "Spalte1" not in proposal.columns
    assert "Spalte1" in proposal.unmapped


def test_llm_unknown_role_rejected():
    llm = FakeLLM({"columns": {"Spalte1": "not_a_role"}})
    rows = [["x"], ["x"], ["x"]]
    part = SheetPart(sheet="", label="t.csv", header_row=1, header=["Spalte1"], rows=rows)
    proposal = detect_columns(part, config=load_intake_config(), llm=llm)
    assert "Spalte1" in proposal.unmapped


def test_llm_failure_recorded_as_warning():
    class BrokenLLM:
        def complete_json(self, *a, **k):
            raise RuntimeError("provider down")

    proposal = detect_columns(_ambiguous_part(), config=load_intake_config(), llm=BrokenLLM())
    assert any("llm fallback failed" in w for w in proposal.warnings)
    # the evidence assignments made before the failed call stand
    assert proposal.columns["Kolonne"]["method"] == "evidence"
    assert proposal.columns["Detaljer"]["method"] == "evidence"


def test_no_llm_call_when_name_found_and_unambiguous():
    llm = FakeLLM({"columns": {}})
    part = _part("clean_english.xlsx")
    detect_columns(part, config=load_intake_config(), llm=llm)
    assert llm.calls == []


# -------------------------------------------------------------- confidence


def test_confidence_zero_when_name_score_below_threshold():
    """A memo name with no value evidence (duplicate names) scores 0 -> 0."""
    part = SheetPart(
        sheet="",
        label="t.csv",
        header_row=1,
        header=["Kolonne"],
        rows=[["Nord Kräuter"], ["Nord Kräuter"], ["Süd Gewürz"]],
    )
    proposal = detect_columns(part, config=load_intake_config(), memo_mapping={"Kolonne": "name"})
    assert proposal.columns["Kolonne"]["method"] == "memo"
    assert proposal.columns["Kolonne"]["score"] < 0.6
    assert proposal.confidence == 0.0


def test_confidence_means_core_roles():
    part = _part("german_headers.csv")
    proposal = detect_columns(part, config=load_intake_config())
    # name/website/country exist (no email column): mean of their scores
    scores = [proposal.columns[c]["score"] for c in ("Firma", "Webseite", "Land")]
    assert proposal.confidence == pytest.approx(sum(scores) / 3)


# --------------------------------------------------------------- storage


def test_storage_shape_s939():
    part = _part("clean_english.xlsx")
    proposal = detect_columns(part, config=load_intake_config())
    stored = proposal.to_storage()
    assert stored["Name"] == {"role": "name", "score": pytest.approx(1.0), "method": "evidence"}
    assert isinstance(stored["unmapped"], list)
    assert isinstance(stored["warnings"], list)


# -------------------------------------------------------- memo persistence


def test_load_and_save_memo(session):
    from buyerintel.db.models import ColumnMappingMemo
    from buyerintel.imports.detect import load_memo, save_memo

    sig = memo_signature(["Name", "Website"])
    save_memo(session, sig, {"Name": "name", "Website": "website"})
    session.commit()
    row = load_memo(session, sig)
    assert isinstance(row, ColumnMappingMemo)
    assert row.mapping == {"Name": "name", "Website": "website"}
    assert row.times_used == 1
    save_memo(session, sig, {"Name": "name", "Website": "website"})
    session.commit()
    assert load_memo(session, sig).times_used == 2
