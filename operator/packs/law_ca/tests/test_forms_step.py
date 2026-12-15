"""Form interrogatories in the discovery-set kind (packs/law_ca/documents/forms_step.py), with invented parties.

The kind declares every stop the forms can end on; a job planned before the form existed passes the ``forms``
step untouched; a revision that would change a filed form stops for SMD, and where it fires; the answering
party's kind; the library step's question. The end-to-end runs on a fake seat are in
workrunner_adapters/tests/test_seat_job_forms.py.
"""

from __future__ import annotations

import json

import importlib.util
import tomllib
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import forms_step, planned, propounded
from workrunner.api import Done, NeedHelp

KIND = Path(__file__).resolve().parents[1] / "kinds" / "discovery_set"


def _plugin() -> Any:
    spec = importlib.util.spec_from_file_location("forms_discovery_set", KIND / "plugin.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Ctx:
    """A step's Ctx with only what these steps read; a result the job never saved is refused, as the runner's is."""

    def __init__(self, ask: str, results: dict[str, Any] | None = None, revise: bool = False,
                 reads: dict[str, Any] | None = None) -> None:  # fmt: skip
        self.given = {"matter": "M-1", "ask": ask, **({"revise": True} if revise else {})}
        self.results = results or {}
        self.reads = reads or {}
        self.asked_reads: list[str] = []

    def inputs(self) -> dict[str, Any]:
        return self.given

    def result_of(self, step: str) -> Any:
        if step not in self.results:
            raise RuntimeError(f"step {step!r} has no saved result")  # the runner's own refusal is not a KeyError
        return self.results[step]

    def answer(self, code: str) -> str | None:
        return None

    def read(self, target: str, query: dict[str, Any]) -> Any:
        self.asked_reads.append(target)
        if target not in self.reads:
            raise KeyError(target)
        return self.reads[target]

    def should_pause(self) -> bool:
        return False


def test_every_stop_the_forms_can_end_on_is_declared_and_the_kind_is_version_7() -> None:
    raw = tomllib.loads((KIND / "kind.toml").read_text(encoding="utf-8"))
    assert set(forms_step.STOPS) <= set(raw["stops"]), sorted(set(forms_step.STOPS) - set(raw["stops"]))
    assert raw["version"] == 7 and raw["resumes_from"] == [1, 2, 3, 4, 5, 6]
    # We never ask the firm to send us files: no question for a served form copy (form_not_stocked is SMD's).
    assert "form_example_needed" not in raw["questions"] and forms_step.NOT_STOCKED in raw["stops"]
    # The one question takes the firm's reply in its own words ("Jane Doe", "both"), never a pick from a list.
    assert raw["questions"]["set_unclear"]["answer"] == "text" and "choices" not in raw["questions"]["set_unclear"]
    assert "does not prepare" not in raw["questions"]["set_unclear"]["text"]
    assert planned.STILL_UNCLEAR in raw["stops"] and "order_sets_differ" not in raw["stops"]
    assert not next(s for s in raw["step"] if s["id"] == "order_index").get("asks")  # the index asks nothing
    steps = [s["id"] for s in raw["step"]]
    assert steps.index("order") < steps.index("forms") < steps.index("draft")
    assert next(s for s in raw["step"] if s["id"] == "forms")["asks"] == ["example_needed"]
    assert "set_unclear" in next(s for s in raw["step"] if s["id"] == "order")["asks"]
    # Every sentence a form's note can carry is the kind's own (notes.toml), and none is a code name.
    job = _plugin().JOB
    assert set(forms_step.NOTE_CODES) <= set(job.notes)
    assert forms_step.lead(KIND)


def test_a_job_planned_before_the_form_existed_passes_the_forms_step_untouched() -> None:
    """A version 4 order has no form line, and its index recorded nothing of the form: nothing filed, nothing said."""
    v4 = {"ending": "not_planned", "parties": [{"id": "p1", "name_as_printed": "ALPHA EXAMPLE CORP", "role": None}],
          "lines": [{"n": 1, "to_party": "p1", "set_type": propounded.SROGS}]}  # fmt: skip
    ctx = _Ctx("Special interrogatories to Alpha.", {planned.ORDER: v4, planned.INDEX: {"request": "kept earlier"}})
    assert forms_step.step(ctx) == Done({"documents": [], "notes": []})  # type: ignore[arg-type]
    assert ctx.asked_reads == []  # the Doorway is never asked
    assert forms_step.of(_Ctx("x")) == {"documents": [], "notes": []}  # type: ignore[arg-type]  # never ran


@pytest.mark.parametrize(
    ("party", "kind"),
    [
        ({"name_as_printed": "SAM DRIVER", "kind": "person"}, "person"),  # the planner's, checked on its page
        ({"name_as_printed": "ACME HAULING, INC.", "kind": None}, "company"),
        ({"name_as_printed": "Beta Example, L.L.C.", "kind": None}, "company"),
        ({"name_as_printed": "Gamma Example, LLP", "kind": None}, "company"),
        ({"name_as_printed": "Delta Example, P.C.", "kind": None}, "company"),
        ({"name_as_printed": "LEE OTHER", "kind": None}, None),  # never guessed to be a person
        # People whose names hold a word a looser rule took for a company (bug review of #4611).
        ({"name_as_printed": "KEVIN NA", "kind": None}, None),
        ({"name_as_printed": "MICHAEL CO", "kind": None}, None),
        ({"name_as_printed": "MELISSA BANK", "kind": None}, None),
        ({"name_as_printed": "JOHN TRUST", "kind": None}, None),
        ({"name_as_printed": "JOHN DOE, individually and as trustee of the DOE FAMILY TRUST", "kind": None}, None),
        ({"name_as_printed": "COUNTY OF EXAMPLE", "kind": None}, None),  # not a designator: unknown
        ({"name_as_printed": "Beta Example L.L.C.", "kind": None}, None),  # no comma closing the name: unknown
        ({"name_as_printed": "ACME INC", "kind": "person"}, "person"),  # the planner's quote wins
    ],
)
def test_the_answering_partys_kind_is_the_planners_else_a_designator_else_unknown(
    party: dict[str, Any], kind: str | None
) -> None:
    assert forms_step.answering_kind(party) == kind


def test_the_library_step_never_decides_a_mentioned_form_and_leaves_the_word_check_to_the_plan() -> None:
    """Mentioned is not wanted: the library step asks nothing about the form (the forms step asks, after the
    plan says the form is wanted), and a request that mentions the form and names no Word set leaves the Word
    check to the plan ("discovery, but no form rogs" wants Word sets; "FROGs to Lee" wants none)."""

    def library(ask: str, ready: bool) -> tuple[bool, bool]:
        return forms_step.library(_Ctx(ask), {"base": 1, "examples": 1, "forms_ready": ready})  # type: ignore[arg-type]

    assert library("FROGs to Lee Other.", False) == (False, False)
    assert library("Send discovery to Acme but no form rogs.", True) == (False, True)
    assert library("Send discovery to the driver.", False) == (True, False)
    assert library("RFAs and form rogs to the driver.", True) == (True, True)


def _revision(ask: str, deliveries: dict[str, Any]) -> Any:
    job = _plugin().JOB
    return job.run_step("draft", _Ctx(ask, revise=True, reads={"deliveries": deliveries}))


def test_a_revision_naming_the_form_or_of_a_form_only_delivery_stops_before_any_run() -> None:
    """Where it fires: the revision's draft step, before the delivered documents are read or any run is paid."""
    with_form = {"Form Interrogatories, Set One - SAM DRIVER.pdf": {"delivery": "j1", "role": "form"},
                 "Set 1 - SAM DRIVER.docx": {"delivery": "j1", "role": "draft"}}  # fmt: skip
    held = _revision("In the form rogs, uncheck 17.1 please.", with_form)
    assert isinstance(held, NeedHelp) and held.stop_code == forms_step.REVISE_BY_HAND
    form_only = {"Form Interrogatories, Set One - SAM DRIVER.pdf": {"delivery": "j1", "role": "form"},
                 "Check before serving.docx": {"delivery": "j1", "role": "attorney_notes"}}  # fmt: skip
    held = _revision("Please fix the caption.", form_only)  # names no set; all it could mean is the form
    assert isinstance(held, NeedHelp) and held.stop_code == forms_step.REVISE_BY_HAND


@pytest.mark.parametrize(
    "ask",
    [
        # The second review's phrasings: each mentions the form, whatever its verbs (served, done, sent, out).
        "The form rogs served on Acme have the wrong set number, please fix.",
        "Form interrogatories done for Acme should check 17.1, please change.",
        "Please fix the form interrogatories, wrong set number.",
        "FROGs sent to Smith need box 4.1 checked.",
        # It also names a Word set: the whole revision is SMD's, never half applied.
        "The special rogs are fine, but the form rogs out to Smith need the case number fixed.",
        # Variations not from the review.
        "On the F. rogs to Acme, the short title is off.",
        "Swap the attorney block on the DISC-001 we sent and fix RFA 3.",
    ],
)
def test_a_reply_that_mentions_the_form_on_a_delivery_with_one_stops_whole(ask: str) -> None:
    with_form = {"Form Interrogatories, Set One - ACME.pdf": {"delivery": "j1", "role": "form"},
                 "Set 1 - ACME.docx": {"delivery": "j1", "role": "draft"}}  # fmt: skip
    held = _revision(ask, with_form)
    assert isinstance(held, NeedHelp) and held.stop_code == forms_step.REVISE_BY_HAND
    # Not built from: the form named by its number, in a delivery the Doorway says nothing about.
    held = _revision("Change the DISC-001 short title.", {})
    assert isinstance(held, NeedHelp) and held.stop_code == forms_step.REVISE_BY_HAND


def test_a_revision_naming_a_word_set_goes_on_to_the_word_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    from packs.law_ca.documents import job as job_mod

    seen: list[str] = []
    monkeypatch.setattr(job_mod.revise_flow, "draft", lambda ctx, kind_dir, exhibits: seen.append("word") or Done({}))
    with_form = {"Form Interrogatories, Set One - SAM DRIVER.pdf": {"delivery": "j1", "role": "form"},
                 "Set 2 - SAM DRIVER.docx": {"delivery": "j1", "role": "draft"}}  # fmt: skip
    assert _revision("In the RFAs, change request 4 to say Tuesday.", with_form) == Done({})
    assert _revision("Shorten request 2 of the special interrogatories.", {}) == Done({})
    # The bug review's case: "fix request 5" about the RFAs, in a delivery that also filed a form.
    assert _revision("Please fix request 5.", with_form) == Done({})
    assert seen == ["word", "word", "word"]


def test_a_word_set_revision_keeps_every_forms_section_of_the_note() -> None:
    """The note is carried forward line by line (revise/flow.py ``carry_note``): a change to a Word set's request
    drops that request's line only, never a form's section."""
    from packs.law_ca.discovery import companion
    from packs.law_ca.documents.revise import flow
    from packs.law_ca.wordxml import read_xml, text_of

    form = "Form Interrogatories, Set One - SAM DRIVER.pdf"
    findings = [
        {"file": "Set 1 - SAM DRIVER.docx", "request": "5", "code": "count_short", "rule": None},
        {"file": form, "request": None, "code": forms_step.BOXES, "rule": None, "detail": "1.1, 2.1."},
        {"file": form, "request": None, "code": forms_step.FOR_ATTORNEY, "rule": None},
    ]
    note = companion.docx(findings, _plugin().JOB.notes, {})
    carried = flow.carry_note(note, {"Set 1 - SAM DRIVER.docx": {"5"}})
    assert carried is not None
    text = text_of(read_xml(carried))
    assert form in text and "most of your firm's own served sets check" in text and "sign and date" in text
    assert "fewer requests" not in text


# -- a version 4 job past `order` resumes on version 5 (bug review of #4611) ----------------------------------


@pytest.mark.parametrize("cursor", ["draft", "check", "file"])
def test_a_version_4_job_past_order_resumes_on_version_5_at_its_cursor(tmp_path: Path, cursor: str) -> None:
    """``forms`` is declared ``since = 5``: a job saved on version 4 never ran it and goes on at its cursor.
    FALSIFIER: drop ``since`` and the runner refuses it, kind_version_incompatible, "never ran ['forms']"."""
    import json as _json

    from workrunner.core import versions
    from workrunner.core.registry import Registry
    from workrunner.core.store import Store

    decl = Registry([KIND.parent]).get("discovery_set").decl  # type: ignore[union-attr]
    st = Store(tmp_path / "state.db")
    order = list(decl.order)
    ran = [s for s in order[: order.index(cursor)] if s != "forms"]
    st.conn.execute(
        "INSERT INTO jobs (kind, kind_version, routine_id, inputs_json, inputs_hash, state, cursor_step, max_attempts,"
        " created_at, updated_at) VALUES ('discovery_set', 4, 'r', ?, 'h', 'queued', ?, 2, 0, 0)",
        (_json.dumps({"matter": "M-1", "ask": "RFAs to the driver."}), cursor),
    )
    for step in ran:
        st.conn.execute(
            "INSERT INTO step_results (job_id, step, input_hash, generation, result_json, result_hash, source,"
            " committed_at) VALUES (1, ?, 'i', 1, '{}', 'r', 'step', 0)",
            (step,),
        )
    assert versions.incompatibility(st.conn, 1, 1, 4, decl) is None
    # A job saved on version 5 that somehow lacks the step is still refused: ``since`` excuses older jobs only.
    assert "never ran" in str(versions._unrun_before_cursor(st.conn, 1, decl, 5))


# -- a revision never stops on a set the delivery never filed  ------------------------
# A reply that names a set the delivery never filed is routed by the broker as it is on main; a revision only ever
# stops on a filed form.

WORD_ONLY = {"Special Interrogatories - DOE.docx": {"delivery": "j1", "role": "draft"},
             "RFA - DOE.docx": {"delivery": "j1", "role": "draft"}}  # fmt: skip
WITH_FORM = {**WORD_ONLY, "Form Interrogatories - DOE.pdf": {"delivery": "j1", "role": "form"}}


@pytest.mark.parametrize(
    ("ask", "word_only", "with_form"),
    [
        ("Fix RFA 5 and add FROGs.", None, forms_step.REVISE_BY_HAND),
        ("Fix RFA 5 and add F-ROGs.", None, forms_step.REVISE_BY_HAND),
        ("Fix RFA 5; also the form interrogs.", None, forms_step.REVISE_BY_HAND),
        # Not built from: a Word set the delivery never filed, by its abbreviation, beside a change to one it did.
        ("Shorten RFA 2 and add RFPs to Doe.", None, None),
        ("In the SROGs, fix number 4.", None, None),
        # A form named on a delivery that filed one is SMD's by hand, whatever the sentence says of it.
        ("Please fix RFA 3; we already served form interrogatories.", None, forms_step.REVISE_BY_HAND),
        ("Fix RFA 2. No RFPs this time.", None, None),
    ],
)
def test_revise_stop_stops_only_on_a_filed_form(ask: str, word_only: str | None, with_form: str | None) -> None:
    for deliveries, want in ((WORD_ONLY, word_only), (WITH_FORM, with_form)):
        got = forms_step.revise_stop(_Ctx(ask, revise=True), deliveries)  # type: ignore[arg-type]
        assert (got.stop_code if isinstance(got, NeedHelp) else None) == want, (ask, sorted(deliveries))
    assert "revise_asks_new_set" not in forms_step.STOPS


@pytest.mark.parametrize(
    "library",
    [
        {"base": 1, "forms_ready": False, "forms_state": "none_current"},
        {"base": 1, "forms_ready": False, "forms_state": "none_for_attorney"},
        {"base": 1, "forms_ready": False},
        {"base": 1},
        {"base": 1, "forms_ready": True, "forms_state": "ready"},
        None,  # the library could not be read at all
    ],
)
def test_a_request_naming_no_set_says_nothing_of_the_form_while_the_library_is_unstocked(
    library: dict[str, Any] | None,
) -> None:
    """ "Send discovery" while the library holds no served form set: the usual Word sets and no line about the form,
    the note as it was before forms existed. A line asking the firm to stock the form would ask it to do what SMD
    does itself (a client loop). FALSIFIER: the old step's "add one and ask again" line for none_current."""
    made = {"ending": "not_planned", "parties": [{"id": "p1", "name_as_printed": "SAM DRIVER", "role": None}],
            "lines": [{"n": 1, "to_party": "p1", "set_type": propounded.RFAS, "source": "general"}],
            planned.FORM_SKIPPED_KEY: True}  # fmt: skip
    ctx = _Ctx("Send discovery to the driver.", {planned.ORDER: made, "library": {}},
               reads={"library": library} if library is not None else {})  # fmt: skip
    got = forms_step.step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, Done) and got.result == {"documents": [], "notes": []}


@pytest.mark.parametrize("state", ["none_current", "none_for_attorney", None])
def test_a_named_form_with_word_sets_never_holds_them_while_the_library_is_unstocked(state: str | None) -> None:
    """Form rogs asked together with Word sets, the library holding no copy that fits: the Word sets go on and the
    note carries one fixed line, no question. The form alone stops form_not_stocked, asking nothing (SMD's
    hand work). FALSIFIER: the old step
    asked the firm for both and the Word sets waited on it."""
    parties = [{"id": "p1", "name_as_printed": "SAM DRIVER", "role": None}]
    lines = [{"n": 1, "to_party": "p1", "set_type": propounded.RFAS, "source": "named"},
             {"n": 2, "to_party": "p1", "set_type": propounded.FROGS, "source": "named"}]  # fmt: skip
    made = {"ending": "planned", "parties": parties, "lines": lines}
    library = {"base": 1, "forms_ready": False, **({"forms_state": state} if state else {})}
    ctx = _Ctx("Form rogs and RFAs to the driver.", {planned.ORDER: made, planned.INDEX: {}, "library": {}},
               reads={"library": library})  # fmt: skip
    got = forms_step.step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, Done) and got.result["documents"] == []
    assert got.result["notes"] == [{"file": None, "request": None, "code": forms_step.NOT_PREPARED, "rule": None}]
    made["lines"] = lines[1:]
    got = forms_step.step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, NeedHelp) and got.stop_code == forms_step.NOT_STOCKED and got.tried == "lines 2"


def test_current_copies_for_another_attorney_are_their_own_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer's p_not_prepared.py: three current-form copies, all another attorney's. The library read says
    none_for_attorney (never none_current), and the note says so. FALSIFIER: fold the two facts into one bool and
    the note claims the library holds none of the firm's served sets."""
    from workrunner_adapters import form_sets

    rows = [{"file": f"{c}.pdf", "form": form_sets.FORM, "revision": form_sets.CURRENT, "attorney": "Other Partner"}
            for c in "abc"]  # fmt: skip
    (tmp_path / form_sets.INDEX).write_text(json.dumps(rows))
    monkeypatch.setattr(form_sets, "attorney_has_copy", lambda folder, attorney: False)
    held = form_sets.counts(tmp_path, "Jane Associate")
    assert held["forms_state"] == form_sets.NONE_FOR_ATTORNEY and held["forms_ready"] is False
    assert form_sets.counts(tmp_path / "empty", "Jane Associate")["forms_state"] == form_sets.NONE_CURRENT
    assert form_sets.counts(tmp_path, None)["forms_state"] == form_sets.READY


def test_a_filled_forms_name_keeps_a_dba_whole(tmp_path: Path) -> None:
    """A party "ROE d/b/a ROE HAULING": the filled form's file name keeps the whole name, never folders."""
    import hashlib

    pdf = b"%PDF-1.7 a filled form"
    path = tmp_path / "line-1.pdf"
    path.write_bytes(pdf)
    got = {"path": str(path), "sha256": hashlib.sha256(pdf).hexdigest(), "boxes": ["1.1"],
           "name": "Form Interrogatories, Set One - ROE d/b/a ROE HAULING.pdf"}  # fmt: skip

    class Keeping(_Ctx):
        def keep(self, name: str, data: bytes) -> dict[str, Any]:
            return {"name": name, "sha256": hashlib.sha256(data).hexdigest()}

    line = planned.Line(1, propounded.FROGS, "ROE d/b/a ROE HAULING", None, "named")
    doc, _ = forms_step._filled(Keeping("x"), line, got, False)  # type: ignore[arg-type,misc]
    assert doc["name"] == "Form Interrogatories, Set One - ROE d-b-a ROE HAULING.pdf"
    assert isinstance(forms_step._filled(Keeping("x"), line, {**got, "name": "form.docx"}, False), NeedHelp)  # type: ignore[arg-type]


def test_a_delivery_whose_file_names_name_no_set_is_never_held_as_a_new_set() -> None:
    unnamed = {"Set 1 - DOE.docx": {"delivery": "j1", "role": "draft"}}
    assert forms_step.revise_stop(_Ctx("Fix request 5 and add RFAs.", revise=True), unnamed) is None  # type: ignore[arg-type]


def test_a_form_line_holds_or_drops_by_its_own_source() -> None:
    """The firm's words or answer asked for this form: a fill that fails holds. The usual sets brought it in:
    dropped with the note line, the Word sets go on. FALSIFIER: read one flag for the whole order and the two
    lines below end alike."""
    parties = [{"id": "p1", "name_as_printed": "SAM DRIVER", "role": None},
               {"id": "p2", "name_as_printed": "ACME HAULING, INC.", "role": None}]  # fmt: skip
    lines = [{"n": 1, "to_party": "p1", "set_type": propounded.RFAS, "source": "named"},
             {"n": 2, "to_party": "p1", "set_type": propounded.FROGS, "source": "default"},
             {"n": 3, "to_party": "p2", "set_type": propounded.FROGS, "source": "named"}]  # fmt: skip
    made = {"ending": "planned", "parties": parties, "lines": lines}
    held = {"lines": [{"n": 2, "hold": "form_pattern_unsettled"}, {"n": 3, "hold": "form_pattern_unsettled"}]}
    ctx = _Ctx("x", {planned.ORDER: made, planned.INDEX: {}, "library": {}},
               reads={"library": {"forms_ready": True}, forms_step.TARGET: held})  # fmt: skip
    got = forms_step.step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, NeedHelp) and got.stop_code == "form_pattern_unsettled" and "line 3" in got.tried
    made["lines"] = lines[:2]
    got = forms_step.step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, Done) and got.result["documents"] == []
    assert [n["code"] for n in got.result["notes"]] == [forms_step.NOT_PREPARED_FOR]
