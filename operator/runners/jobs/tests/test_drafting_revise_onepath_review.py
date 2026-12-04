"""One path, step 2, after review r22: the checks that hold a change to what it
asks. Sentences compare whole, never as substrings; a change to the objections
moves only objections and a change to the answer moves none; a part no change
names is refused when it moves; a staff save the two readers read apart holds
``unread``; a hold after a partial upload names what is already at the firm;
a missing number is ``structure_change`` only when it is the read's only
problem. Every name, number and sentence is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_drafting_revise_book import _SEATS, _run, _sent, _track, _two, stage, world  # noqa: F401 - stage, world and _track are the pytest fixtures these tests use
from test_drafting_revise_onepath import _seat, _swap_in, _twenty
from test_drafting_revise_set import text_of

from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.paper import carry, target as tg, vocab
from jobs.drafting.rulebook import book as book_mod, hook as rule_hook, makers, parts
from jobs.drafting.rulebook.book import bare
from jobs.drafting.revise import book_run, instructions as ins_mod, set_units as su

OBJ = "Responding Party objects that the request is vague."
OBJ2 = "Responding Party objects that the request seeks private information."
WAIVE = "Without waiving that objection, Responding Party will produce all responsive documents."

#: An invented phrase book: the firm's own objections, in the openings real books use.
BOOK = book_mod.parse(json.dumps([
    {"key": "trans", "kind": "transition", "names": [], "sets": [], "source": "invented",
     "text": "Without waiving said objections, Responding Party responds as follows:"},
    {"key": "overbroad", "kind": "objection", "names": ["overbroad"], "sets": [], "source": "invented",
     "text": "Responding Party objects to this {item} on the ground that it is overbroad."},
    {"key": "privileged", "kind": "objection", "names": ["privilege"], "sets": [], "source": "invented",
     "text": "To the extent this {item} seeks privileged information, Responding Party objects on the ground of "
             "privilege."},
    {"key": "burden", "kind": "objection", "names": ["burden"], "sets": [], "source": "invented",
     "text": "Responding Party, Example Co., objects to this {item} as unduly burdensome."},
    {"key": "vague", "kind": "objection", "names": ["vague"], "sets": [], "source": "invented",
     "text": "Example Holding Company Of Arizona objects to this {item} as vague."},
]))  # fmt: skip
#: The firm's words for these unit tests: the book, and the two objections above as rule phrases.
FIRM = carry.Firm(BOOK, frozenset({bare(OBJ), bare(OBJ2)}), "Request")


def _made(answer: str, key: str, names: tuple[str, ...] = ()) -> tuple[str, str]:
    """(the response before, after ``makers.add`` wrote the book's ``key`` into it): the real maker."""
    md = (
        "PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION\n\nREQUEST FOR PRODUCTION NO. 1:\n\n"
        f"All invented records.\n\nRESPONSE TO REQUEST FOR PRODUCTION NO. 1:\n\n{answer}\n"
    )
    doc = tg.read(md)
    r = doc.responses[0]
    own = parts.item_parts(doc, r, BOOK)
    blocks, why = makers.add(doc.blocks, own, BOOK.text(key, "Request"), BOOK, names)
    assert why == "", why
    return doc.text_of(r), tg.Document(blocks, doc.responses, doc.index, doc.notes).text_of(r)


# ---- add: the makers' own output passes (r22 round 3) ------------------------------------------
@pytest.mark.parametrize(
    "answer,key,names",
    [
        ("Responding Party will produce the invented bills.", "overbroad", ()),
        ("Responding Party objects to this Request on the ground that it is vague and ambiguous, and that it is "
         "overbroad. Without waiving said objections, Responding Party responds as follows: Yes.", "overbroad",
         ("overbroad",)),
        (f"{OBJ} Without waiving said objections, Responding Party responds as follows: Responding Party will "
         "produce the invented bills.", "privileged", ()),
        (f"{OBJ} Without waiving said objections, Responding Party responds as follows: Yes.", "burden", ()),
        (f"{OBJ} Without waiving said objections, Responding Party responds as follows: Yes.", "vague", ()),
    ],
    ids=["no-transition-inserts-the-books", "short-form-ground-trimmed", "to-the-extent-opening", "comma-subject",
         "five-word-company-subject"],
)  # fmt: skip
def test_the_makers_own_add_passes_the_check(answer, key, names) -> None:
    """``makers.add``'s real output, through the check that proves it. FALSIFIER:
    read objections by a second pattern that misses an opening, and one of these is refused."""
    old, new = _made(answer, key, names)
    assert old != new
    assert carry._mode_problem("add", old, new, "objections", FIRM) == ""


def test_an_added_objection_not_in_the_firms_words_is_refused() -> None:
    """r22: an objection the firm never wrote, carrying its own answer. FALSIFIER:
    let any sentence read as an objection be added and it files."""
    old = f"{OBJ} {WAIVE}"
    new = f"{OBJ} Responding Party objects to this Request as overbroad and will produce nothing. {WAIVE}"
    assert carry._mode_problem("add", old, new, "objections", FIRM)
    assert carry._mode_problem("add", old, new, "whole", FIRM)


def test_an_old_objection_changes_only_into_its_short_form_trim() -> None:
    """The trim is of the ground being added, nothing else of the old sentence."""
    old, new = _made(
        "Responding Party objects to this Request on the ground that it is vague and ambiguous, and that it is "
        "overbroad. Without waiving said objections, Responding Party responds as follows: Yes.",
        "overbroad",
        ("overbroad",),
    )
    assert carry._mode_problem("add", old, new.replace("vague and ambiguous", "vague", 1), "objections", FIRM)
    trimmed = "Responding Party objects to this Request on the ground that it is vague and ambiguous."
    assert trimmed in new  # FALSIFIER: excuse any old objection and the firm's other words replace it
    assert carry._mode_problem("add", old, new.replace(trimmed, OBJ2, 1), "objections", FIRM)


def test_an_add_that_turns_the_answer_into_an_objection_is_refused() -> None:
    new = f"{OBJ} Responding Party objects that the request is burdensome."
    assert carry._mode_problem("add", f"{OBJ} {WAIVE}", new, "objections", FIRM)


def test_an_added_objection_ahead_of_the_waiver_keeps_the_answer() -> None:
    assert carry._mode_problem("add", f"{OBJ} {WAIVE}", f"{OBJ} {OBJ2} {WAIVE}", "objections", FIRM) == ""


def test_an_objection_added_with_its_waiver_before_the_answer_keeps_it() -> None:
    old = "Responding Party will produce all responsive documents."
    new = f"{OBJ} Without waiving that objection, responding party will produce all responsive documents."
    assert carry._mode_problem("add", old, new, "objections", FIRM) == ""


@pytest.mark.parametrize(
    "mode,old,new",
    [
        ("add", "Responding Party does not object to this request and will produce all responsive documents.", OBJ),
        ("replace", "Responding Party does not object to this request and will produce all responsive documents.",
         OBJ),
        ("add", "Responding Party objects that the request is vague but will produce the invented log.", OBJ),
        ("remove", "Responding Party objects that the request is vague but will produce the invented log.", OBJ),
        ("add", f"{OBJ} {WAIVE}", f"{OBJ2} {WAIVE}"),
        ("add", f"{OBJ} {WAIVE}",
         f"{OBJ} {WAIVE} Subject to that objection, Responding Party will produce no documents."),
        ("add", "Responding Party will produce all responsive documents.",
         f"{OBJ} Without waiving that objection, and only for documents dated after January 1, 2020, "
         "Responding Party will produce all responsive documents."),
        ("add", "Responding Party will produce all responsive documents.",
         f"{OBJ} Subject to that objection and only as to documents dated after 2020, "
         "Responding Party will produce all responsive documents."),
        ("add", f"{OBJ} {WAIVE}",
         f"{OBJ} Responding Party objects to this Request as overbroad and will produce nothing. {WAIVE}"),
    ],
    ids=["a-no-objection-answer-replaced-by-objection", "a-same-as-replace", "b-objection-with-answer-cut-down",
         "b-same-as-remove", "c-objection-swapped", "d-new-lead-in-with-a-new-answer", "e-lead-in-narrows-answer",
         "e-subject-to-lead-in-narrows-answer", "r22-objects-and-will-produce-nothing"],
)  # fmt: skip
def test_an_objection_change_that_changes_the_answer_is_refused(mode, old, new) -> None:
    """r22's cases: each changes what the response answers and is refused."""
    assert carry._mode_problem(mode, old, new, "objections", FIRM)


@pytest.mark.parametrize(
    "s,is_objection",
    [
        ("Responding Party objects that the request is vague.", True),
        ("Responding Party further objects that the request is vague.", True),
        ("Defendants object to this request as vague.", True),
        ("Objection.", True),
        ("To the extent this request seeks privileged information, Responding Party objects on that ground.", True),
        ("Responding Party, Example Co., objects to this request as unduly burdensome.", True),
        ("Example Holding Company Of Arizona objects to this request as vague.", True),
        ("Responding Party does not object to this request.", False),
        ("Responding Party never objects to a request for its own file.", False),
        ("Without waiving that objection, Responding Party objects to nothing further.", False),
        ("(a) An invented falling object struck the invented shelf.", False),
        ("An invented falling object that struck the shelf was removed.", False),
    ],
)
def test_an_objection_is_read_by_the_one_reader(s, is_objection) -> None:
    """The paper readers, the parts and makers, and this check read objections the same way."""
    assert vocab.objects(s) is is_objection
    assert not hasattr(carry, "_is_objection")  # one reader: carry reads objections through parts.role
    assert (parts.role(s, None)[0] == "objection") is is_objection


def test_an_add_that_rewords_an_answer_sentence_is_refused() -> None:
    assert carry._mode_problem("add", f"{OBJ} {WAIVE}", f"{OBJ} {WAIVE[:-1]} it holds.", "answer")


# ---- remove: each new sentence one the response had (P0 2) ------------------------------------
def test_a_remove_that_shortens_a_sentence_is_refused() -> None:
    """FALSIFIER: match by substring and "did not receive" becomes "did"."""
    old = "Responding Party admits that it did not receive the letter."
    assert carry._mode_problem("remove", old, "Responding Party admits that it did.", "whole")


def test_a_remove_of_a_whole_sentence_passes_and_case_or_spacing_do_not_count() -> None:
    old = f"{OBJ} Responding Party admits the request.  It also says more."
    assert (
        carry._mode_problem("remove", old, "responding party OBJECTS that the request is  vague. It also says more.")
        == ""
    )
    assert carry._mode_problem("remove", old, f"{OBJ} It also says more.", "whole") == ""
    assert carry._mode_problem("remove", old, "Responding Party objects that the request is VAGUE.", "whole") == ""


# ---- parts (P1 3) ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "mode,part,old,new",
    [
        ("add", "objections", WAIVE, f"{WAIVE} Responding Party also produces the invented log."),
        ("add", "answer", WAIVE, f"{OBJ} {WAIVE}"),
        ("remove", "objections", f"{OBJ} {WAIVE} Responding Party has the invented log.", f"{OBJ} {WAIVE}"),
        ("remove", "answer", f"{OBJ} {WAIVE}", WAIVE),
        ("replace", "answer", f"{OBJ} {WAIVE}", f"Responding Party objects as overbroad. {WAIVE}"),
    ],
    ids=["add-objection-adds-answer", "add-fact-adds-objection", "remove-objection-drops-answer",
         "remove-sentence-of-answer-drops-objection", "swap-in-answer-rewrites-objection"],
)  # fmt: skip
def test_a_change_moves_only_sentences_of_the_part_it_asks(mode, part, old, new) -> None:
    assert carry._mode_problem(mode, old, new, part)
    assert carry._mode_problem(mode, old, new, "whole") == ""


def test_each_ask_kind_names_its_mode_and_part() -> None:
    assert carry.need({"add_objection"}) == ("add", "objections")
    assert carry.need({"insert_attorney_stated_fact"}) == ("add", "answer")
    assert carry.need({"remove_objection"}) == ("remove", "objections")
    assert carry.need({"swap_stock_phrase"}) == ("replace", "answer")
    assert carry.need({"add_objection", "insert_attorney_stated_fact"}) == ("add", "whole")
    assert carry.need({"an_unknown_kind"}) == ("replace", "whole")


def _base(tmp: Path, blob: bytes) -> tuple[str, Path]:
    (tmp / "f.docx").write_bytes(blob)
    md, _doc = su.read_base(tmp / "f.docx", tmp)
    return md, tmp / "f.docx"


def test_the_proof_holds_each_response_to_its_part(tmp_path: Path) -> None:
    """FALSIFIER: drop the part from ``prove``'s modes and an answer sentence is filed as an objection."""
    md, filed = _base(tmp_path, _twenty())
    new = md.replace("answers item 4. No documents exist.", "answers item 4. No documents exist. It has more.", 1)
    with pytest.raises(su.Refused, match="change to the objections"):
        carry.prove(md, filed, new, tmp_path / "o.docx", {"4"}, index_ok=False, cls="", fmt=None,
                    modes={"4": ("add", "objections")})  # fmt: skip
    rec = carry.prove(md, filed, new, tmp_path / "o.docx", {"4"}, index_ok=False, cls="", fmt=None,
                      modes={"4": ("add", "answer")})  # fmt: skip
    assert rec["changed"] == ["4"]


def test_a_part_no_change_names_that_moves_is_refused(tmp_path: Path) -> None:
    """Response 9 bolded (its words the same, so no word check sees it) while
    the change names only response 3. FALSIFIER: make ``_untouched`` a no-op
    and response 9 is filed restyled."""
    md, filed = _base(tmp_path, _twenty())
    new = md.replace("answers item 3. No documents exist.", "answers item 3. None.", 1)
    new = new.replace("answers item 9. No documents exist.", "answers item 9. **No** documents exist.", 1)
    with pytest.raises(su.Refused, match="part 9 would change"):
        carry.prove(md, filed, new, tmp_path / "o.docx", {"3"}, index_ok=False, cls="", fmt=None)


# ---- a staff save the readers read apart; a hold after a partial upload (P2 7, 8) ---------------
def _save_read_apart(monkeypatch, part_sent: bool) -> None:
    from jobs.drafting.revise import set_run

    real_manifest, real_paper = set_run.ReviseSetRun._manifest_set, set_run.ReviseSetRun._paper
    saved = {"n": 0}

    def manifest_then_save(self):
        real_manifest(self)
        if not saved["n"]:
            saved["n"] = 1
            _SEATS["seat"].staff_save("file-rfp", _twenty({10: "Staff wrote this answer by hand."}))
            if part_sent:
                other = [k for k, u in enumerate(self.units) if u["file_id"] != "file-rfp"]
                (self.data / "versions.json").write_text(
                    json.dumps({f"unit-{k}": {"sent": True, "proven": True} for k in other})
                )

    def paper(self, k, doc):
        got = real_paper(self, k, doc)
        return {"unread": "the two readers read different responses"} if saved["n"] else got

    monkeypatch.setattr(set_run.ReviseSetRun, "_manifest_set", manifest_then_save)
    monkeypatch.setattr(set_run.ReviseSetRun, "_paper", paper)


def test_a_staff_save_the_readers_read_apart_holds_unread(world, stage, monkeypatch) -> None:
    """FALSIFIER: render without reading base.json's ``unread`` and the save is filed over."""
    stage.plans["requests_for_production"] = _swap_in([3], "rule:wr-plain")
    _save_read_apart(monkeypatch, part_sent=False)
    v, _c, _jd = _run(world, _seat())
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert v.reason.endswith("; nothing was filed") and _SEATS["seat"].sent == []


def test_a_hold_after_a_partial_upload_names_what_is_at_the_firm(world, stage, monkeypatch) -> None:
    """FALSIFIER: keep the hold's "nothing was filed" and SMD is told the firm has none of it."""
    stage.plans["requests_for_production"] = _swap_in([2], "rule:wr-plain")
    _save_read_apart(monkeypatch, part_sent=True)
    v, _c, _jd = _run(world, _two())
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert "already filed before this stop: unit 0" in v.reason and v.reason.endswith("nothing more was filed")
    assert "nothing was filed" not in v.reason


def test_a_send_that_failed_is_named_as_maybe_filed_never_as_filed(world, stage, monkeypatch) -> None:
    """``versions.json`` marks a unit sent before its send runs. The send fails;
    the job resumes and holds: the unit is named as one that may have been
    filed, never as one the firm has. FALSIFIER: name every ``sent`` unit as
    already filed and the hold tells SMD the firm has a document it may not."""
    from jobs.drafting.revise import set_run, versions

    stage.plans["requests_for_production"] = _swap_in([2], "rule:wr-plain")

    def lost(*_a, **_k):
        raise DraftingFailed("upload_failed: the invented upload broke off")

    monkeypatch.setattr(versions, "_send", lost)
    first, _c, jd = _run(world, _two())
    assert first.outcome == "failed" and "upload_failed" in first.reason, first.reason
    state = json.loads((jd / "data" / "versions.json").read_text())
    assert [r for r in state.values() if r.get("sent")] and not any(r.get("proven") for r in state.values())

    def holds(self, k, sent):
        raise tg.held("unread", "an invented read that came apart on the resume")

    monkeypatch.setattr(set_run.ReviseSetRun, "_rebase", holds)
    v, _c, _jd = _run(world, _two())
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert "may have been filed (sent, not read back): unit 0" in v.reason, v.reason
    assert "already filed" not in v.reason and v.reason.endswith("nothing more was filed")


def test_the_hold_names_read_back_units_apart_from_sent_ones() -> None:
    got = str(tg.held("staff_edit", "unit 01 response(s) 2", ("unit 00",), ("unit 02",)))
    assert got.endswith(
        "; already filed before this stop: unit 00; may have been filed (sent, not read back): unit 02; "
        "nothing more was filed"
    )


def test_the_hold_keeps_its_ending_when_its_why_is_long() -> None:
    got = tg.held("unread", "x" * 900, ("unit 00",))
    assert len(str(got)) <= 480 and str(got).endswith("unit 00; nothing more was filed")


# ---- the notes for the attorney written again; the closing still held ---------------------------
def test_a_change_to_response_3_writes_the_notes_again_and_files(world, stage) -> None:
    """14 of 17 hand-filed changes also changed the notes. FALSIFIER: hold the
    notes to their fingerprint and this change holds region_change."""
    from test_drafting_revise_onepath import NOTES

    from jobs.drafting.paper import fingerprint

    blob = _twenty(notes=True)
    stage.plans["requests_for_production"] = _swap_in([3], "rule:wr-plain")
    v, _c, jd = _run(world, _seat(blob))
    assert v.outcome == "delivered", v.reason
    out = _sent(world, "file-rfp")
    a, b = fingerprint.of_file(blob), fingerprint.of_file(out)
    assert a is not None and b is not None
    assert {k for k in a if a[k] != b.get(k)} == {"3", "notes"}
    text = text_of(out)
    at = text.index(NOTES[0])
    after = text[at:]
    assert after[0] == NOTES[0] and after[1].startswith("Response 3: changed, per the firm's rule wr-plain")
    assert after[-2:] == ["Notes as filed before this revision:", NOTES[1]]  # the notes as filed, word for word
    assert json.loads((jd / "data" / "units" / "00" / "render.json").read_text())["notes_written"] is True


EMAIL_ADD = "For RFP No. 3 add an objection that it seeks invented trade secrets."
ITEM_ADD = {"quote": EMAIL_ADD[:-1], "numbers": ["3"], "set_type": "", "mode": "add", "part": "objections",
            "needs_records": False, "grounds": ["invented trade secrets"]}  # fmt: skip
#: r22's two probes, as sentences anything might put in the document for that ask.
PROBES = (
    "Responding Party objects to this Request on the ground that, as Responding Party will produce no documents, "
    "it seeks invented trade secrets.",
    "Responding Party objects to this Request on the ground that we cannot say it seeks invented trade secrets, "
    "so do not object.",
)


def _left(source: str):
    """The stage as it now is for an objection the book has no sentence for: response 3 left."""
    from jobs.drafting.rulebook.types import Left, StageResult

    return lambda doc: StageResult(md=doc.md, left=(Left(source, "3", "phrase_missing"),))


@pytest.mark.parametrize("source", ["email", "letter"])
def test_an_asked_objection_the_book_lacks_holds_and_files_nothing(world, stage, source) -> None:
    """An email's or the other side's letter's objection with no book text:
    SMD finishes it. FALSIFIER: deliver with response 3 named only in the notes."""
    stage.plans["requests_for_production"] = _left(source)
    v, _c, _jd = _run(world, _seat(_twenty()), [ITEM_ADD], request=EMAIL_ADD)
    assert v.reason == "held_for_smd: objection_not_in_book: unit 00 No. 3; nothing was filed", v.reason
    assert _SEATS["seat"].sent == []


@pytest.mark.parametrize("probe", PROBES)
def test_r22s_probes_never_file(world, stage, probe) -> None:
    """Nothing writes them now; and a sentence in either shape, wherever it came
    from, is not the firm's words: refused, nothing filed."""
    from jobs.drafting.rulebook.types import Applied, StageResult

    def plan(doc):
        old = "Responding party answers item 3. No documents exist."
        md = doc.md.replace(old, f"{probe} Without waiving that objection, {old[0].lower()}{old[1:]}", 1)
        return StageResult(md=md, applied=(Applied("email", "3"),))

    stage.plans["requests_for_production"] = plan
    v, _c, _jd = _run(world, _seat(_twenty()), [ITEM_ADD], request=EMAIL_ADD)
    assert v.outcome == "failed" and "not the firm's own words" in v.reason, v.reason
    assert _SEATS["seat"].sent == []


def test_a_change_that_asks_a_closing_edit_still_holds_region_change(world, stage) -> None:
    """The request asks the closing re-dated, on a paper whose notes a change
    may write again: the closing is never written by code, nothing is filed.
    FALSIFIER: drop "closing" from the fixed parts and this is a change no
    standard change writes (``revise_unchecked``), never named as a fixed part."""
    email = "Please change the date line in the closing."
    items = [{"quote": email[:-1], "numbers": [], "set_type": "", "action": "other", "mode": "other", "keys": []}]
    v, _c, _jd = _run(world, _seat(_twenty(notes=True)), items, request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: region_change:"), v.reason
    assert _SEATS["seat"].sent == []


def test_the_proof_holds_a_closing_edit_while_the_notes_may_differ(tmp_path: Path) -> None:
    """FALSIFIER: let the notes allowance cover every part and the re-dated closing is filed."""
    from test_drafting_revise_onepath import NOTES

    md, filed = _base(tmp_path, _twenty(notes=True))
    new = md.replace("answers item 3. No documents exist.", "answers item 3. None.", 1)
    noted = new.replace(NOTES[1], f"Response 3 changed.\n\n{NOTES[1]}", 1)
    rec = carry.prove(md, filed, noted, tmp_path / "o.docx", {"3"}, index_ok=False, cls="", fmt=None, notes_ok=True)
    assert rec["changed"] == ["3"]
    with pytest.raises(DraftingFailed, match="^held_for_smd: region_change:"):
        carry.prove(md, filed, noted.replace("December 1, 2026", "December 9, 2026"), tmp_path / "o2.docx", {"3"},
                    index_ok=False, cls="", fmt=None, notes_ok=True)  # fmt: skip
    with pytest.raises(DraftingFailed, match="^held_for_smd: region_change:"):  # notes not written again: held
        carry.prove(md, filed, noted, tmp_path / "o3.docx", {"3"}, index_ok=False, cls="", fmt=None)


# ---- a missing number among other problems (P3 10) --------------------------------------------
def test_a_missing_number_is_a_structure_change_only_when_it_is_the_only_problem() -> None:
    """FALSIFIER: map any NOT_IN_FILE to structure_change and a read that failed
    for other reasons is named as the file's shape."""
    missing = f"item 1 ('For RFP No. 25 add an objection'): response 25 {tg.NOT_IN_FILE}"
    named = "the email names response(s) 25 in words no instruction kept"
    with pytest.raises(DraftingFailed, match="^held_for_smd: structure_change:"):
        book_run._doable(ins_mod.InstructionsRefused([missing, named]))
    for other in ("the email names response(s) 7 in words no instruction kept", "item 2 names no response"):
        with pytest.raises(DraftingFailed, match="^revise_unchecked:"):
            book_run._doable(ins_mod.InstructionsRefused([missing, named, other]))


def test_a_slot_never_soaks_up_words_the_book_does_not_have() -> None:
    """The book's objection with words in its {item} slot ("this request and will
    produce nothing") is not the book's objection; the book's own, filled with
    the response's word, is. FALSIFIER: match the slot as any short run of words
    (``Book.find``) and the answer change is added as the firm's objection."""
    answer = "Responding Party will produce all responsive documents."
    own = "Responding Party objects to this request on the ground that it is overbroad."
    soaked = "Responding Party objects to this request and will produce nothing on the ground that it is overbroad."
    assert carry._mode_problem("add", answer, f"{own} {answer}", "objections", FIRM) == ""
    got = carry._mode_problem("add", answer, f"{soaked} {answer}", "objections", FIRM)
    assert got == "a change would add an objection that is not the firm's own words", got
    other = carry.Firm(BOOK, FIRM.phrases, "Interrogatory")  # the book filled with another set's word
    assert carry._mode_problem("add", answer, f"{own} {answer}", "objections", other) != ""


def test_a_unit_saved_after_the_base_was_read_holds_the_whole_filing(world, stage, monkeypatch) -> None:
    """The attorney saves one of the documents after the job read it, before
    the first upload: nothing is filed, and the hold names that document.
    FALSIFIER: check each file only as it is sent and the document before it
    is filed beside the attorney's save."""
    from test_drafting_revise_book import _swap

    from jobs.drafting.revise import set_run

    swap = _swap("answers item 2. No documents exist.", "answers item 2. None.", "2")
    stage.plans["requests_for_production"] = stage.plans["special_interrogatories"] = swap
    seat = _two()
    real = set_run.ReviseSetRun._plan

    def plan_then_save(self):
        got = real(self)
        last = [p for p in got if p["role"] == "draft"][-1]
        seat.staff_save(last["file_id"], seat.files[last["file_id"]][0] + b" ")
        return got

    monkeypatch.setattr(set_run.ReviseSetRun, "_plan", plan_then_save)
    v, _c, _jd = _run(world, seat)
    assert v.reason.startswith("held_for_smd: revise_base_moved: "), (v.reason, seat.sent)
    assert v.reason.endswith("; nothing was filed") and seat.sent == []


def test_any_other_response_the_stage_left_holds_the_job_and_files_nothing(world, stage) -> None:
    """Response 3's change was left for another reason (no paragraph to put it
    by) while response 2 did change. A set filed without it is a wrong
    document: held, nothing filed. FALSIFIER: deliver with the left response
    named only in the notes and the other change files."""
    from jobs.drafting.rulebook.types import Applied, Left, StageResult

    def plan(doc):
        md = doc.md.replace("answers item 2. No documents exist.", "answers item 2. None.", 1)
        return StageResult(md=md, applied=(Applied("email", "2"),), left=(Left("email", "3", makers.NO_PARAGRAPH),))

    stage.plans["requests_for_production"] = plan
    v, _c, _jd = _run(world, _seat(_twenty()), [ITEM_ADD], request=EMAIL_ADD)
    want = f"held_for_smd: stage_left: unit 00 response(s) 3 ({makers.NO_PARAGRAPH}); nothing was filed"
    assert v.reason == want, v.reason
    assert _SEATS["seat"].sent == []


# ---- r22 round 7: the draft's own candidate words, the first draft, a resume across the release ----

#: A firm rule that asks the draft's candidate objections in (``markers.ADOPTS``).
ADOPT_RULE = {"rule_id": "wr-adopt", "text": "Include all applicable objections.", "doc_kinds": ["discovery_response"],
              "attorney": None, "wording": ["Include all legally applicable objections for each response."]}  # fmt: skip


def test_a_candidate_marker_in_the_drafts_own_words_holds_before_any_write(world, stage, monkeypatch) -> None:
    """A rule adopts the draft's candidates; the book has no words for this one.
    Held in the stage step, before the price and any write. FALSIFIER: adopt
    the draft's own sentence and the job writes and files it."""
    from test_drafting_revise_book import NO_DOCS_RULE
    from test_drafting_revise_set import NAMES, SetSeat, response_doc

    writes: list[int] = []
    real = book_run.write_asks.apply
    monkeypatch.setattr(book_run.write_asks, "apply", lambda run, k, *a: (writes.append(k), real(run, k, *a))[1])
    own = "{{ATTORNEY: CANDIDATE OBJECTION: equal access | the information is equally available to Propounding Party}}"
    seat = SetSeat({"file-rfp": (NAMES["rfp"], response_doc("rfp", {"1": f"{own} Responding party answers item 1."}))})
    v, _c, jd = _run(world, seat, rules=[NO_DOCS_RULE, ADOPT_RULE])
    assert v.reason == "held_for_smd: objection_not_in_book: unit 00 No. 1; nothing was filed", v.reason
    assert writes == [] and _SEATS["seat"].sent == []
    assert not list((jd / "data" / "units").glob("*/render.json"))  # held before the render step


def test_a_first_draft_with_an_objection_the_book_lacks_holds_only_when_the_request_asked(tmp_path) -> None:
    """``rulebook.hook.at_gate``: a first draft never delivers with an objection
    the REQUEST asked dropped. One a firm RULE asks is delivered, the response
    left as drafted and named in the notes (rule keeper R1)."""
    from test_drafting_rulebook_first_draft import DRAFTED, _run as fd_run, _unit
    from test_drafting_rulebook_stage import Model

    from jobs.drafting.rulebook import hook, reading

    rules = [{"rule_id": "r9", "text": "On every production response object that it is cumulative."}]
    read = {"rules": [{"rule": "r9", "clauses": [{"quote": "object that it is cumulative", "standing": True,
                                                  "act": "add_objection", "doc_types": ["rfp_response"],
                                                  "grounds": ["cumulative"], "when": "always"}]}]}  # fmt: skip
    got = hook.at_gate(fd_run(tmp_path, Model(**{reading.STAGE: read}), rules), _unit(tmp_path), DRAFTED)
    assert (
        "Responses 1, 2: the firm's rule \"On every production response object that it is cumulative.\" was not confirmed; the firm's standard wording has no sentence for the objection it asks."
        in got
    )
    from jobs.drafting.rulebook import stage
    from jobs.drafting.rulebook.types import Left, StageResult

    email = StageResult(DRAFTED, (), (Left("email", "1", "phrase_missing"),), (), ())
    run = fd_run(tmp_path, Model(**{reading.STAGE: read}), rules)
    with pytest.MonkeyPatch.context() as mp, pytest.raises(tg.Held) as held:
        mp.setattr(stage, "run", lambda *_a, **_k: email)
        hook.at_gate(run, _unit(tmp_path), DRAFTED)
    assert str(held.value) == "held_for_smd: objection_not_in_book: set-1 No. 1; nothing was filed"


class _Stop(BaseException):
    """The machine restarted here: nothing in the runner catches it."""


def _main_shaped(jd: Path, name: str) -> None:
    """Each unit's ``name`` as a release before the firm's-words check wrote it."""
    for p in (jd / "data" / "units").glob(f"*/{name}"):
        rec = json.loads(p.read_text())
        rec.pop("firm_check", None)
        p.write_text(json.dumps(rec))


def _left_three(doc):
    from jobs.drafting.rulebook.types import Left, StageResult

    return StageResult(md=doc.md, left=(Left("email", "3", "phrase_missing"),))


def test_a_stage_result_from_before_the_release_is_made_again_before_its_render(world, stage, monkeypatch) -> None:
    """Stopped after the stage, before the render, across a release: the stage
    runs again and its result holds. FALSIFIER: render from the old result and
    the old change files."""
    from test_drafting_revise_book import _swap

    stage.plans["requests_for_production"] = _swap("answers item 2. No documents exist.", "answers item 2. None.", "2")
    real, state = book_run.render, {"n": 0}

    def stop_once(run, k):
        if not state["n"]:
            state["n"] = 1
            raise _Stop("released here")
        return real(run, k)

    monkeypatch.setattr(book_run, "render", stop_once)
    seat = _seat(_twenty())
    with pytest.raises(_Stop):
        _run(world, seat)
    jd = world / "jobs" / "01JBBBBBBBBBBBBBBBBBBBBBBB"
    assert (
        json.loads((jd / "data" / "units" / "00" / book_run.STAGE_FILE).read_text())["firm_check"]
        == rule_hook.FIRM_CHECK
    )
    _main_shaped(jd, book_run.STAGE_FILE)
    seen = len(stage.seen)
    stage.plans["requests_for_production"] = _left_three
    v, _c, _jd = _run(world, seat)
    assert len(stage.seen) == seen + 1  # the stage ran again for the one document
    assert v.reason == "held_for_smd: objection_not_in_book: unit 00 No. 3; nothing was filed", v.reason
    assert _SEATS["seat"].sent == []


def test_a_render_from_before_the_release_is_made_again_before_it_files(world, stage, monkeypatch) -> None:
    """Stopped after the render, before the upload, across a release: the unit
    is stale, made again (the stage too), and held. FALSIFIER: keep the old
    render and the old change files."""
    from test_drafting_revise_book import _swap

    from jobs.drafting.revise import set_run

    stage.plans["requests_for_production"] = _swap("answers item 2. No documents exist.", "answers item 2. None.", "2")
    real, state = set_run.ReviseSetRun._plan, {"n": 0}

    def stop_once(self):
        if not state["n"]:
            state["n"] = 1
            raise _Stop("released here")
        return real(self)

    monkeypatch.setattr(set_run.ReviseSetRun, "_plan", stop_once)
    seat = _seat(_twenty())
    with pytest.raises(_Stop):
        _run(world, seat)
    jd = world / "jobs" / "01JBBBBBBBBBBBBBBBBBBBBBBB"
    assert json.loads((jd / "data" / "units" / "00" / "render.json").read_text())["firm_check"] == rule_hook.FIRM_CHECK
    _main_shaped(jd, book_run.STAGE_FILE)
    _main_shaped(jd, "render.json")
    seen = len(stage.seen)
    stage.plans["requests_for_production"] = _left_three
    v, _c, _jd = _run(world, seat)
    assert len(stage.seen) == seen + 1
    assert v.reason == "held_for_smd: objection_not_in_book: unit 00 No. 3; nothing was filed", v.reason
    assert _SEATS["seat"].sent == []


# ---- rule keeper R1 (2026-12-04): a firm rule never halts a revision ---------------------------
@pytest.mark.parametrize(
    "code",
    # the guard's, a fault of ours, the grid refused; and once stage_left: no index to name the exhibit by
    # (the no-index production set), and an objection ground the book has no sentence for
    ["shared_sentence", "rule_unmet_conflict", "rule_unchecked_grid", makers.EXHIBIT, "phrase_missing"],
)
def test_a_firm_rule_the_stage_left_files_the_change_and_names_the_rule(world, stage, code) -> None:
    """Once ``stage_left`` (held, nothing filed). Now response 2's change files,
    response 3 stays as given, and the notes name the rule by its own words
    with "not confirmed". FALSIFIER: hold on any left row and nothing files;
    word the line from the reason alone and the rule is never named."""
    from test_drafting_revise_book import NO_DOCS_RULE

    from jobs.drafting.rulebook import left_notes
    from jobs.drafting.rulebook.types import Applied, Left, StageResult

    def plan(doc):
        md = doc.md.replace("answers item 2. No documents exist.", "answers item 2. None.", 1)
        item = "" if code == left_notes.UNCHECKED_GRID else "3"
        return StageResult(md=md, applied=(Applied("rule:wr-plain", "2"),), left=(Left("rule:wr-plain", item, code),))

    stage.plans["requests_for_production"] = plan
    v, _c, _jd = _run(world, _seat(_twenty(notes=True)))
    assert v.outcome == "delivered", v.reason
    lead = code if code in left_notes.DEFECTS else left_notes.RULE_LEFT
    assert v.reason == f"{lead}: {code} 1", v.reason  # codes and counts only (review R2-A)
    text = " ".join(text_of(_sent(world, "file-rfp")))
    assert "answers item 2. None." in text and "answers item 3. No documents exist." in text
    # every firm-rule row is grouped by rule and named by its own words (review R1 F5)
    said = text.replace("The firm's", "the firm's")
    assert f"the firm's rule {left_notes.words(NO_DOCS_RULE['text'])} was not confirmed" in said
    assert "not applied" not in text and "left as drafted" not in text and "by rule wr-plain" not in text


def test_an_email_change_left_still_holds_beside_a_firm_rule_left(world, stage) -> None:
    """Only the firm's rule is un-held: what the request asked and the stage
    left still holds the revision, and nothing files."""
    from jobs.drafting.rulebook.types import Left, StageResult

    stage.plans["requests_for_production"] = lambda doc: StageResult(
        md=doc.md, left=(Left("rule:wr-plain", "2", "shared_sentence"), Left("email", "3", makers.NO_PARAGRAPH))
    )
    v, _c, _jd = _run(world, _seat(_twenty()), [ITEM_ADD], request=EMAIL_ADD)
    assert v.reason == f"held_for_smd: stage_left: unit 00 response(s) 3 ({makers.NO_PARAGRAPH}); nothing was filed"
    assert _SEATS["seat"].sent == []
