"""A propounded set's three reviewed faults (2026-12-07), each with an invented request and invented parties.

1. "Propound discovery to <one party>" named no kind of set and the job asked; none named means all three,
   decided by code and told to the drafter, and code confirms each was made.
2. A request for 125 to 150, or one that waived the limit, got the firm's recorded caps; the stated count
   and the waiver are code's, the made count is read from the Word file, and over 35 the declaration for
   additional discovery must be there.
3. Admissions about fault asked an insurance carrier to admit its own negligence; they name the tortfeasor.
"""

from __future__ import annotations

import io
import zipfile
from html import escape
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import companion
from packs.law_ca.documents import propounded
from packs.law_ca.tests.test_document_job import KINDS, Ctx, _runs, _through
from workrunner.core.registry import load_plugin

PLUGIN = load_plugin(KINDS / "discovery_set" / "plugin.py", "_propounded_probe")
SPEC = PLUGIN.JOB.spec


class Asking(Ctx):
    """The test Ctx with the firm's request in its own words."""

    def __init__(self, ask: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.ask = ask

    def inputs(self) -> dict[str, Any]:
        return {**super().inputs(), "ask": self.ask}


def _docx(paras: list[str]) -> bytes:
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in paras)
    xml = f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def _set(label: str, n: int, tail: tuple[str, ...] = ()) -> bytes:
    return _docx(["DEFINITIONS", *(f"{label} NO. {i}: State all facts." for i in range(1, n + 1)), *tail])


def _requests(label: str, texts: list[str]) -> bytes:
    paras = [p for i, t in enumerate(texts, 1) for p in (f"{label} NO. {i}:", t)]
    return _docx(paras)


def _brief(ask: str) -> str:
    return SPEC.draft_brief(ask=ask, answers={}, findings=[])


def _codes(checked: Any) -> list[str]:
    return [f["code"] for f in checked.result["noted"]]


CLEAN = {"documents": [{"file": "SROG.docx", "document_findings": []}]}


def _declaration(n: int) -> tuple[str, ...]:
    """The declaration for additional discovery, stating the set's count as the statute's form does."""
    return (
        "DECLARATION FOR ADDITIONAL DISCOVERY (CODE CIV. PROC. § 2030.050)",
        f"I am propounding to the responding party the attached set of {n} interrogatories.",
    )


# -- fault 1: which sets -------------------------------------------------------------------------------


def test_propound_discovery_naming_no_set_means_all_three_and_code_tells_the_drafter() -> None:
    said = _brief("Propound discovery to the defendant Dana Roe.")
    assert "special interrogatories; requests for admission; requests for production" in said
    assert "no kind of set means all three" in said
    # The stop stays for a request that names more than one party without saying which gets the set.
    assert 'do not choose: stop with "set_unclear"' in said


def test_a_named_set_is_the_only_set_and_form_interrogatories_alone_make_no_word_set() -> None:
    # A job with no order (the stand-in here plans nothing) reads its named sets by the one grammar.
    assert propounded._legacy_sets("Please serve SROGs on Dana Roe")[0] == (propounded.SROGS,)
    assert propounded._legacy_sets("RFAs and document requests to Roe")[0] == (propounded.RFAS, propounded.RFPS)
    both = propounded._legacy_sets("form interrogatories and special interrogatories")[0]
    assert both == (propounded.SROGS, propounded.FROGS)
    assert "make no document" in _brief("Form interrogatories to Dana Roe, please.")


def test_a_set_the_request_asked_for_and_never_made_is_noted(tmp_path: Path) -> None:
    drafted = {"SROG.docx": _set("SPECIAL INTERROGATORY", 20), "result.json": {"documents": [{"file": "SROG.docx"}]}}
    ctx = Asking("Propound discovery to the defendant Dana Roe.", runs=_runs(drafted, CLEAN), tmp=tmp_path)
    checked = _through(SPEC, ctx, "discovery_set")
    assert sorted(_codes(checked)) == ["set_missing", "set_missing"]


# -- fault 2: the stated count and the waiver --------------------------------------------------------


def test_a_stated_range_and_a_waiver_are_read_and_override_the_recorded_caps() -> None:
    asked = propounded.read("Propound 125 to 150 special interrogatories to Acme Mutual; exceed the 35 limit.")
    assert asked.counts[propounded.SROGS] == propounded.Bounds(125, 150, "125 to 150") and asked.waived
    said = _brief("Propound 125 to 150 special interrogatories to Acme Mutual; exceed the 35 limit.")
    assert '"125 to 150". That is the firm\'s word for this job and overrides any limit in rules.txt' in said
    assert "no cap in rules.txt applies" in said
    assert "the limits in rules.txt apply" in _brief("Special interrogatories to Dana Roe.")
    assert propounded.read("at least 100 RFAs").counts[propounded.RFAS] == propounded.Bounds(100, None, "at least 100")
    assert propounded.read("no more than 35 rogs").counts[propounded.SROGS].high == 35
    assert propounded.read("add 10 more RFAs").counts == {}  # an increment, not the set's count


def test_the_made_count_is_read_from_the_word_file_not_the_drafters_own_count(tmp_path: Path) -> None:
    listed = {"documents": [{"file": "SROG.docx", "count_asked": 125, "count_written": 150}]}
    drafted = {"SROG.docx": _set("SPECIAL INTERROGATORY", 75, tail=_declaration(75)), "result.json": listed}
    ask = "Propound 125 to 150 special interrogatories to Acme Mutual; a declaration for additional discovery is attached."
    ctx = Asking(ask, runs=_runs(drafted, CLEAN), tmp=tmp_path)
    checked = _through(SPEC, ctx, "discovery_set")
    assert _codes(checked) == ["count_short"] and checked.result["revised"] is True
    assert '"125 to 150"' in ctx.saved["findings"][0]["say"] and "75 special" in ctx.saved["findings"][0]["say"]


def test_a_set_over_35_without_the_declaration_is_noted(tmp_path: Path) -> None:
    drafted = {"SROG.docx": _set("SPECIAL INTERROGATORY", 60), "result.json": {"documents": [{"file": "SROG.docx"}]}}
    ctx = Asking("Special interrogatories to Dana Roe, no limit.", runs=_runs(drafted, CLEAN), tmp=tmp_path)
    assert _codes(_through(SPEC, ctx, "discovery_set")) == ["declaration_missing"]
    with_it = {**drafted, "SROG.docx": _set("SPECIAL INTERROGATORY", 60, tail=_declaration(60))}
    ctx = Asking("Special interrogatories to Dana Roe, no limit.", runs=_runs(with_it, CLEAN), tmp=tmp_path)
    assert _codes(_through(SPEC, ctx, "discovery_set")) == []


# -- fault 3: admissions about fault name the tortfeasor ------------------------------------------------


def test_the_brief_points_admissions_about_fault_at_the_tortfeasor() -> None:
    said = _brief("Requests for admission to Acme Mutual.")
    assert "ask about the conduct of the tortfeasor the pleadings name" in said
    assert "the carrier is asked to admit the at-fault driver's negligence, never its own" in said
    assert "never the responding party's own" in SPEC.check_brief(documents=[])


def test_an_admission_asking_the_carrier_to_admit_its_own_negligence_is_noted(tmp_path: Path) -> None:
    texts = ["Admit that DRIVER was negligent.", "Admit that YOU were negligent.", "Admit that YOU insured DRIVER."]
    entry = {
        "file": "RFA.docx",
        "tortfeasor": "Dana Roe",
        "responding_party": "Acme Mutual Insurance Company",
        "tortfeasor_words": ["DRIVER", "YOU"],
    }
    drafted = {"RFA.docx": _requests("REQUEST FOR ADMISSION", texts), "result.json": {"documents": [entry]}}
    clean = {"documents": [{"file": "RFA.docx", "document_findings": []}]}
    ctx = Asking("Requests for admission to Acme Mutual.", runs=_runs(drafted, clean), tmp=tmp_path)
    checked = _through(SPEC, ctx, "discovery_set")
    assert [(f["code"], f["request"]) for f in checked.result["noted"]] == [("fault_misdirected", "2")]
    assert companion.NAME in [p["name"] for p in ctx.effects]


def test_you_names_the_tortfeasor_when_the_tortfeasor_responds(tmp_path: Path) -> None:
    entry = {"file": "RFA.docx", "tortfeasor": "Dana Roe", "responding_party": "Dana Roe", "tortfeasor_words": ["YOU"]}
    drafted = {
        "RFA.docx": _requests("REQUEST FOR ADMISSION", ["Admit that YOU were negligent."]),
        "result.json": {"documents": [entry]},
    }
    clean = {"documents": [{"file": "RFA.docx", "document_findings": []}]}
    ctx = Asking("Requests for admission to Dana Roe.", runs=_runs(drafted, clean), tmp=tmp_path)
    assert _codes(_through(SPEC, ctx, "discovery_set")) == []


# -- the firm's example each set says it was made from (Builder D's call-ins, design of #4611) -----------------


def test_a_set_is_checked_against_the_example_it_names_its_role_noted_its_parts_held() -> None:
    from packs.law_ca.documents import planned

    line = planned.Line(1, propounded.SROGS, "ROE HAULING, INC.", "owner", "named", ("owner", "employer"))
    made = _set("SPECIAL INTERROGATORY", 3, ("PROOF OF SERVICE", *_declaration(3)))
    example = "\n".join(["DEFENDANT ROE, the owner of the vehicle", *_declaration(3), "PROOF OF SERVICE"])
    docs = [{"name": "SROG.docx"}]
    entry = {
        "file": "SROG.docx",
        "line": 1,
        "example": "Owner SROGs.docx",
        "example_role_quote": "the owner of the vehicle",
    }

    def codes(entry: dict[str, Any], body: bytes) -> list[str]:
        found = propounded.findings(
            "SROGs to Roe.", {}, [line], [entry], docs, lambda d: body, {"Owner SROGs.docx": example}
        )
        return [f["code"] for f in found]

    # The role is confirmed in the named example; the parts are out of its order: held for the fix round.
    assert codes(entry, made) == ["parts_out_of_order"]
    in_order = _set("SPECIAL INTERROGATORY", 3, (*_declaration(3), "PROOF OF SERVICE"))
    assert codes(entry, in_order) == []
    # A quote the example does not hold, or no example named: a note line, never a hold.
    assert codes({**entry, "example_role_quote": "the driver"}, in_order) == ["role_example_unconfirmed"]
    assert codes({"file": "SROG.docx", "line": 1}, in_order) == ["role_example_unconfirmed"]
    assert "parts_out_of_order" in SPEC.held and "role_example_unconfirmed" not in SPEC.held
    # The briefs name the party with every verified role.
    assert "Line 1: special interrogatories to ROE HAULING, INC. (the owner and employer)." in planned.brief([line])
