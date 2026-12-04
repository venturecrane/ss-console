"""The revise core's code-only parts (A2): response numbers read from words, the
attorney's email instructions checked, candidate markers settled, the Index of
Exhibits recomputed, and the block-level edit. Pure: no seat, no model.
Every name, number and sentence is invented (Example / Exampletown)."""

from __future__ import annotations

import io
from pathlib import Path

import docx
import pytest

from jobs.drafting.paper import carry
from jobs.drafting.revise import index_fix, instructions as ins, markers, numbers as num
from jobs.drafting.paper import target as rs
from jobs.drafting.revise import set_units as su
from jobs.drafting.rulebook.book import Book, Entry

PRIVACY = "Responding party objects to this {item} on the ground that it seeks private information."
RELEVANCE = "Responding party objects to this {item} on the ground that it seeks irrelevant information."
NODOCS = "No responsive documents exist."
BOOK = Book(
    {
        "privacy": Entry("privacy", "objection", PRIVACY, ("privacy", "private")),
        "relevance": Entry("relevance", "objection", RELEVANCE, ("relevance", "irrelevant")),
        "no_docs": Entry("no_docs", "disposition", NODOCS, ("no documents",)),
    }
)
DOCS = [
    ins.Doc("00", "special_interrogatories", ("1", "2", "3")),
    ins.Doc("01", "requests_for_production", ("1", "2", "3", "9")),
    ins.Doc("02", "form_interrogatories", ("1.1", "2.1")),
]


# ---- numbers ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, want",
    [
        ("For No. 9 add a relevance objection.", ("9",)),
        ("Nos. 4, 7-9 and 15 need the phrase.", ("4", "7", "8", "9", "15")),
        ("On 11, the client had no coverage.", ("11",)),
        ("Form interrogatory 12.1-12.3 should be shorter.", ("12.1", "12.2", "12.3")),
        ("Pay $2,500 by 2026 for 5 visits.", ()),
    ],
)
def test_response_numbers_are_read_only_after_a_word_that_says_so(text, want) -> None:
    """FALSIFIER: read bare figures and a dollar amount becomes response 2,500."""
    assert num.numbers_in(text) == want


# ---- email instructions -----------------------------------------------------------------------
def _item(**kw) -> dict:
    """One item as the model answers it: what the change does to which part,
    never an act or a phrase-book key (code decides those, ``ins._decide``)."""
    return {"quote": "", "numbers": [], "set_type": "", "mode": "add", "part": "objections", "needs_records": False,
            "grounds": [], **kw}  # fmt: skip


def test_a_checked_instruction_names_its_one_document() -> None:
    email = "Thanks. For RFP No. 9 add a privacy objection."
    raw = {"items": [_item(quote="For RFP No. 9 add a privacy objection", numbers=["9"])]}
    got, problems = ins.check(raw, email, DOCS, BOOK)
    assert problems == []
    (i,) = got.instructions["01"]
    assert (i.source, i.numbers, i.doc_type, i.act, i.keys) == (
        "email", ("9",), "requests_for_production", "add_objection", ("privacy",)
    )  # fmt: skip


@pytest.mark.parametrize(
    "email, item, fragment",
    [
        ("For No. 9 add a privacy objection.", _item(quote="For No. 9 add a relevance objection", numbers=["9"]), "not copied"),
        ("For No. 9 add a privacy objection.", _item(quote="For No. 9 add a privacy objection", numbers=["8"]), "the quote names responses"),
        ("For No. 2 add a privacy objection.", _item(quote="For No. 2 add a privacy objection", numbers=["2"]), "say which set"),
        ("For No. 9 add an objection.", _item(quote="For No. 9 add an objection", numbers=["9"]),
         "names no objection"),
        ("For No. 9 add a privacy objection.", _item(quote="For No. 9 add a privacy objection", numbers=["9"],
         mode="replace"), "never replaced"),
        ("For No. 9 add a privacy objection.", _item(quote="For No. 9 add a privacy objection", numbers=["9"],
         part="table"), "part is one of"),
        ("For No. 9 do not add a privacy objection.", _item(quote="For No. 9 do not add a privacy objection",
         numbers=["9"]), "says not to"),
        ("For No. 9 add the privacy objection.", _item(quote="For No. 9 add the privacy objection", numbers=["9"],
         mode="remove"), "asks to add"),
        ("For No. 9 add a privacy objection.", _item(quote="For No. 9 add a privacy objection", numbers=["9"],
         mode="redo"), "mode is one of"),
        ("For special rog No. 9 add a privacy objection.", _item(quote="For special rog No. 9 add a privacy objection",
         numbers=["9"]), "no document in scope"),
    ],
)  # fmt: skip
def test_an_instruction_code_cannot_verify_is_refused(email, item, fragment) -> None:
    """Each refusal path. FALSIFIER: keep any of these and a response changes on a model's guess."""
    got, problems = ins.check({"items": [item]}, email, DOCS, BOOK)
    assert not got.instructions and any(fragment in p for p in problems), problems


def test_a_response_number_no_kept_quote_covers_is_refused() -> None:
    """FALSIFIER: drop the omission guard and "also fix No. 3" is silently ignored."""
    email = "For RFP No. 9 add a privacy objection. Also fix RFP No. 3."
    raw = {"items": [_item(quote="For RFP No. 9 add a privacy objection", numbers=["9"])]}
    _got, problems = ins.check(raw, email, DOCS, BOOK)
    assert problems == ["the email names response(s) 3 in words no instruction kept"]


def test_an_attorney_fact_carries_only_his_words() -> None:
    email = "On special rog No. 2, the client did not have UM coverage with Example Mutual."
    quote = "On special rog No. 2, the client did not have UM coverage with Example Mutual"
    ok = _item(
        quote=quote,
        numbers=["2"],
        part="answer",
        text="Responding party did not have UM coverage with Example Mutual.",
    )
    got, problems = ins.check({"items": [ok]}, email, DOCS, BOOK)
    assert problems == [] and got.facts[0].unit == "00" and got.facts[0].number == "2"
    bad = {**ok, "text": "Responding party had coverage with Example Casualty until 2025."}
    _got, problems = ins.check({"items": [bad]}, email, DOCS, BOOK)
    assert problems and "is not in the attorney's words" in problems[0]


def test_an_email_with_no_words_of_its_own_makes_no_call() -> None:
    def never(*_a):
        raise AssertionError("no call")

    assert ins.read("  \n ", DOCS, BOOK, never) == ins.Read({})
    assert ins.plan_chars("", DOCS, BOOK) == 0


def test_an_email_naming_no_response_is_still_read() -> None:
    """A rules-only email reads to nothing, in one call.
    FALSIFIER: skip the call when no number is named and a change with no
    number is never seen (the 12-01 confirmed fact)."""
    import json

    calls = []

    def ask(stage, system, user, max_tokens):
        calls.append(user)
        return json.dumps({"items": []})

    assert ins.read("Please apply all new rules to the responses.", DOCS, BOOK, ask) == ins.Read({})
    assert len(calls) == 1 and ins.plan_chars("Please apply all new rules.", DOCS, BOOK) > 0


def test_a_refused_answer_is_asked_once_more_then_refused() -> None:
    import json

    calls = []

    def ask(stage, system, user, max_tokens):
        calls.append(user)
        return json.dumps({"items": []})

    with pytest.raises(ins.InstructionsRefused):
        ins.read("For RFP No. 9 add a privacy objection.", DOCS, BOOK, ask)
    assert len(calls) == 2 and "REFUSED BY CODE" in calls[1]


# ---- candidate markers ------------------------------------------------------------------------
def test_a_named_candidate_objection_becomes_the_firms_words_and_nothing_else_moves() -> None:
    body = [
        "{{ATTORNEY: CANDIDATE OBJECTION: privacy | it asks for tax returns}} Responding party will comply.",
        "{{ATTORNEY: confirm the date}}",
        "{{CANDIDATE OBJECTION: relevance | the period}}",
        "{{CANDIDATE OBJECTION: compound | two questions}}",
    ]
    new, done = markers.settle("4", body, BOOK, "requests_for_production", {"privacy"})
    assert new[0] == PRIVACY.replace("{item}", "request") + " Responding party will comply."
    assert new[1] == "{{ATTORNEY: confirm the date}}"  # never touched
    assert new[2:] == body[2:]  # not named by a rule: left
    assert [(s.key, s.left) for s in done] == [
        ("privacy", ""),
        ("relevance", "ground_not_named"),
        ("", "phrase_missing"),
    ]


def test_a_marker_whose_objection_is_already_stated_is_only_removed() -> None:
    stated = PRIVACY.replace("{item}", "Interrogatory")
    new, _ = markers.settle(
        "1", [stated, "{{CANDIDATE OBJECTION: privacy | why}}"], BOOK, "special_interrogatories", {"privacy"}
    )
    assert new == [stated]  # the emptied paragraph goes


# ---- the index --------------------------------------------------------------------------------
INDEX_MD = (
    "\n\n".join(
        [
            "RESPONSE TO REQUEST FOR PRODUCTION NO. 1:",
            "Responsive documents can be found at Exhibit A.",
            "RESPONSE TO REQUEST FOR PRODUCTION NO. 2:",
            "Responsive documents can be found at Exhibits A and B.",
            "INDEX OF EXHIBITS",
            "EXHIBIT A: SAMPLE RECORDS",
            "1. Records of Example Clinic (Request Nos. 1, 2)",
            "EXHIBIT B: SAMPLE BILLS",
            "1. Bills of Example Clinic (Request No. 2)",
            "2. Bills of Example Lab (Request No. 2)",
        ]
    )
    + "\n"
)


def test_the_index_follows_what_the_revision_changed() -> None:
    """Response 1 moves from Exhibit A to B. FALSIFIER: leave the lines and the
    index lists a request that no longer produces the file."""
    doc = rs.read(INDEX_MD)
    after = rs.read(carry.build(doc, {"1": ["Responsive documents can be found at Exhibit B."]}))
    ch = index_fix.recompute(doc, index_fix.produced(doc), index_fix.produced(after))
    lines = [ch.edits.get(i, doc.blocks[i]) for i in doc.index.blocks]
    assert lines[1] == "1. Records of Example Clinic (Request No. 2)"
    # Exhibit B holds two files: which answer Request 1 is the attorney's call, so its lines stay and are named.
    # FALSIFIER: tag every line and a 96-file exhibit gets 96 numbers where the firm's final put one (2026-11-24).
    assert lines[3:] == [
        "1. Bills of Example Clinic (Request No. 2)",
        "2. Bills of Example Lab (Request No. 2)",
    ]
    assert ("1", "index_which_files", "Exhibit B") in ch.left
    one = rs.read(INDEX_MD.replace("2. Bills of Example Lab (Request No. 2)\n", ""))
    after = rs.read(carry.build(one, {"1": ["Responsive documents can be found at Exhibit B."]}))
    ch = index_fix.recompute(one, index_fix.produced(one), index_fix.produced(after))
    assert [ch.edits.get(i, one.blocks[i]) for i in one.index.blocks][
        3
    ] == "1. Bills of Example Clinic (Request Nos. 1, 2)"


def test_a_line_left_with_no_request_and_an_unlisted_letter_are_named_not_written() -> None:
    doc = rs.read(INDEX_MD)
    after = rs.read(carry.build(doc, {"1": ["Found at Exhibit C."], "2": ["Found at Exhibit B."]}))
    ch = index_fix.recompute(doc, index_fix.produced(doc), index_fix.produced(after))
    codes = sorted(c for _n, c, _w in ch.left)
    assert codes == ["exhibit_unresolved", "index_line_kept"] and doc.index.exhibits[0].lines[0] not in ch.edits


def test_an_index_file_pairs_with_one_production_document() -> None:
    idx = {"index": True}
    prod = {"set_type": "requests_for_production"}
    assert index_fix.pair([prod, idx], 1) == (0, "")
    assert index_fix.pair([{"set_type": "special_interrogatories"}, idx], 1)[1].startswith("index_unpaired")
    assert index_fix.pair([prod, prod, idx], 2)[1].startswith("index_unpaired")


# ---- the block-level edit ---------------------------------------------------------------------
def _filed(paragraphs: list[str], tmp: Path) -> Path:
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    (tmp / "f.docx").write_bytes(buf.getvalue())
    return tmp / "f.docx"


PARAS = [
    "RESPONSE TO SPECIAL INTERROGATORY NO. 1:",
    "Responding party answers item 1.",
    "RESPONSE TO SPECIAL INTERROGATORY NO. 2:",
    "Responding party answers item 2.",
    "DATED: December 1, 2026",
]


def test_a_paragraph_is_added_and_removed_in_the_filed_file_and_proven(tmp_path) -> None:
    filed = _filed(PARAS, tmp_path)
    md, doc = su.read_base(filed, tmp_path, None)
    new = carry.build(doc, {"2": ["An objection of its own.", "Responding party answers item 2."]})
    rec = carry.prove(md, filed, new, tmp_path / "out.docx", {"2"}, index_ok=False, cls="discovery_response", fmt=None)
    assert rec["changed"] == ["2"] and rec["added"] == 1
    got = [p.text for p in docx.Document(str(tmp_path / "out.docx")).paragraphs]
    assert got == [*PARAS[:3], "An objection of its own.", *PARAS[3:]]


def test_a_change_to_a_response_the_plan_does_not_name_is_refused(tmp_path) -> None:
    """FALSIFIER: drop the subset check and a stage drift rewrites response 1 unnoticed."""
    filed = _filed(PARAS, tmp_path)
    md, doc = su.read_base(filed, tmp_path, None)
    new = carry.build(doc, {"1": ["Changed."], "2": ["Also changed."]})
    with pytest.raises(su.Refused, match="revise_layout_lost"):
        carry.prove(md, filed, new, tmp_path / "o.docx", {"2"}, index_ok=False, cls="discovery_response", fmt=None)
    from jobs.drafting.outcome import DraftingFailed

    with pytest.raises(DraftingFailed, match="^held_for_smd: region_change:"):  # a fixed part's words: the hold
        carry.prove(md, filed, md.replace("DATED", "Signed"), tmp_path / "o.docx", {"2"}, index_ok=False,
                     cls="discovery_response", fmt=None)  # fmt: skip


# ---- scoring per kind, and the $0 rehearsal of this path -------------------------------------
def test_a_change_is_scored_by_its_kind() -> None:
    from jobs.drafting.revise import score

    pr = PRIVACY.replace("{item}", "Request")
    assert score.change_kinds("Answer.", f"{pr} Answer.", BOOK) == {"objection_added"}
    assert score.change_kinds("Some documents exist.", NODOCS, BOOK) == {"disposition", "sentence_removed"}
    assert score.change_kinds("{{ATTORNEY: CANDIDATE OBJECTION: privacy}} Answer.", "Answer.", BOOK) == {
        "marker_cleared"
    }
    base, key = rs.read(INDEX_MD), rs.read(INDEX_MD.replace("at Exhibit A.", f"at Exhibit A. {pr}"))
    got = score.kinds(base, key, key, BOOK)
    assert got["objection_added"] == {"correct": 1, "missed": 0, "extra": 0}
    assert score.kinds(base, base, key, BOOK)["objection_added"] == {"correct": 0, "missed": 1, "extra": 0}


def test_the_rehearsal_runs_the_jobs_own_functions_and_scores_against_the_key(tmp_path, monkeypatch) -> None:
    """FALSIFIER: a rehearsal with its own copy of the logic proves nothing about the job."""
    import json

    from jobs.drafting.revise import book_rehearse, book_run
    from jobs.drafting.rulebook.types import Applied, StageResult

    def stage(job, doc):
        md = doc.md.replace("Responding party answers item 2.", NODOCS, 1)
        return StageResult(md=md, applied=(Applied("rule:wr-x", "2"),))

    def read(text, docs, bk, _ask, real=ins.read):  # the email read, answered "no changes" with no recording
        return real(text, docs, bk, lambda *_a: json.dumps({"items": []}))

    monkeypatch.setattr(book_run.rule_stage, "run", stage)
    monkeypatch.setattr(book_run.ins_mod, "read", read)
    unit = tmp_path / "units" / "special"
    unit.mkdir(parents=True)
    _filed(PARAS, unit).rename(unit / "base.docx")
    key = [p if p != "Responding party answers item 2." else NODOCS for p in PARAS]
    _filed(key, unit).rename(unit / "key.docx")
    book = tmp_path / "book.json"
    book.write_text(json.dumps([{"key": "no_docs", "kind": "disposition", "text": NODOCS, "names": ["no documents"],
                                 "sets": [], "source": "x"}]))  # fmt: skip
    rules = [{"rule_id": "wr-x", "wording": ["Say no documents plainly."], "doc_kinds": ["discovery_response"]}]
    rep = book_rehearse.rehearse(tmp_path / "units", "Apply the new rules.", rules, {}, book, tmp_path / "w")
    assert rep["request"]["outcome"] == "delivered", rep["request"]
    assert rep["totals"]["responses"]["correct"] == 1 and rep["totals"]["responses"]["extra"] == 0
    assert rep["totals"]["kinds"]["disposition"]["correct"] == 1


def test_a_rehearsal_held_at_the_base_check_reports_the_hold_and_scores_nothing(tmp_path, monkeypatch) -> None:
    """A filed document that does not read back holds at the base check, before
    any ``base.md`` is written. FALSIFIER: score regardless and the rehearsal
    crashes on the missing base (FileNotFoundError) instead of reporting the hold."""
    import json

    from jobs.drafting.revise import book_rehearse

    unit = tmp_path / "units" / "special"
    unit.mkdir(parents=True)
    _filed(["An invented paragraph that names no request."], unit).rename(unit / "base.docx")
    _filed(["An invented paragraph that names no request."], unit).rename(unit / "key.docx")
    book = tmp_path / "book.json"
    book.write_text(json.dumps([]))
    rep = book_rehearse.rehearse(tmp_path / "units", "Apply the new rules.", [], {}, book, tmp_path / "w")
    assert rep["request"]["outcome"] == "held" and rep["request"]["reason"], rep["request"]
    assert rep["documents"] == [] and rep["totals"]["responses"]["correct"] == 0


def test_every_left_reason_is_worded_from_a_table_never_model_text() -> None:
    """The stage's own codes in its own words; ours from ``notes_book.REASONS``;
    an email instruction is "your request", never "rule email"."""
    from jobs.drafting import wording
    from jobs.drafting.revise import notes_book as nb

    lines = [
        nb.left_line("3", "no_paragraph", "rule:wr-x"),
        nb.left_line("4", "phrase_missing", "rule:email"),
        nb.left_line("5", "ground_not_named", "privacy"),
        nb.left_line("1,2", "index_line_kept", "Exhibit A: 1. Records"),
        nb.source_label("rule:email", {}),
        nb.source_label("rule:wr-x", {"wr-x": {"at": "2026-11-20T10:00Z"}}),
    ]
    assert lines[0].startswith("Response 3: ") and "wr-x" in lines[0] and "{" not in lines[0]
    assert lines[4] == "your request" and lines[5] == "the firm's rule wr-x of 2026-11-20"
    assert all(wording.notes_findings(x) == [] for x in lines) and "rule email" not in " ".join(lines)


def test_an_email_that_opens_with_a_hash_number_is_covered_by_its_own_quote() -> None:
    from jobs.drafting.revise.instructions import uncovered

    text = "#22: always give the full date.\nThanks"
    assert uncovered(text, ["#22: always give the full date."]) == []
    assert uncovered(text, ["22: always give the full date."]) == []
    assert uncovered(text, []) != []


def test_an_emailed_objection_may_name_a_ground_the_book_lacks_but_only_in_his_words() -> None:
    email = "For RFP No. 9 add a cumulative objection."
    ok = _item(quote="For RFP No. 9 add a cumulative objection", numbers=["9"], grounds=["cumulative"])
    got, problems = ins.check({"items": [ok]}, email, DOCS, BOOK)
    assert problems == [] and got.instructions["01"][0].grounds == ("cumulative",)
    assert ins.Read.from_dict(got.to_dict()) == got
    for item, frag in [
        (_item(quote="For RFP No. 9 add a cumulative objection", numbers=["9"], grounds=["harassing"]), "not named"),
        (_item(quote="For RFP No. 9 add a cumulative objection", numbers=["9"]), "names no objection"),
        (_item(quote="For RFP No. 9 add a cumulative objection", numbers=["9"], mode="replace", part="answer",
               grounds=["cumulative"]), "only for an objection"),
    ]:  # fmt: skip
        _got, problems = ins.check({"items": [item]}, email, DOCS, BOOK)
        assert any(frag in p for p in problems), problems
    # A ground the book already names is that entry: the firm's own sentence, never a written one.
    email2 = "For RFP No. 9 add a privacy objection."
    item = _item(quote="For RFP No. 9 add a privacy objection", numbers=["9"], grounds=["privacy"])
    got, problems = ins.check({"items": [item]}, email2, DOCS, BOOK)
    assert problems == [] and (got.instructions["01"][0].keys, got.instructions["01"][0].grounds) == (("privacy",), ())
    old = {"instructions": {"01": [{"source": "email", "quote": "q", "numbers": ["9"], "doc_type": "",
                                    "act": "add_objection", "keys": ["privacy"]}]}}  # fmt: skip
    assert ins.Read.from_dict(old).instructions["01"][0].grounds == ()


# ---- a matter number, a series, two sets in one sentence (2026-12-01) ---------------------------
@pytest.mark.parametrize(
    "text, want",
    [
        ("Matter No. 482913", ()),
        ("Case No. 24-01877", ()),
        ("Our File No. 482913, please add relevance to No. 4", ("4",)),
        ("Claim #12/3: for RFP 6 add privacy.", ("6",)),
        ("No. 9", ("9",)),
        ("No.4 needs it.", ("4",)),
        ("Form interrogatory 10.1 and 12.1-12.3 should be shorter.", ("10.1", "12.1", "12.2", "12.3")),
        ("Fill in the 8 series. Also, 10.1 should say more.", ("8.*", "10.1")),
        ("Nos. 8.x and all of No. 9 need it.", ("8.*", "9.*")),
        ("He worked 3.5 hours on RFP 6.", ("6",)),
    ],
)
def test_a_number_is_read_whole_and_a_matter_number_is_no_response(text, want) -> None:
    """FALSIFIER: drop the digit boundary and "No. 482913" reads as response 482,
    and the email is refused as naming a response no instruction covers."""
    assert num.numbers_in(text) == want


@pytest.mark.parametrize(
    "text, want",
    [
        ("Fix the 8 series. Also, see Section 12.1", ("8.*",)),
        ("8.x: add privacy. Per § 17.2 we object", ("8.*",)),
        ("Fix 8.x; hearing at 3.30 pm", ("8.*",)),
        ("Fix 8.x; the deadline is 12.15 per the stip", ("8.*",)),
        ("Fix the 8 series; 12.1 needs privacy too", ("8.*", "12.1")),
    ],
)
def test_a_bare_dotted_citation_page_or_time_is_no_response(text, want) -> None:
    """Review 2026-12-02. FALSIFIER: read bare dotted numbers with no look at
    the words around them and "Per § 17.2" puts an objection on response 17.2."""
    assert num.numbers_in(text) == want


def test_an_email_headed_with_its_matter_number_is_not_refused_for_it() -> None:
    email = "Re: Example v. Example, Matter No. 482913\nFor RFP No. 9 add a privacy objection."
    raw = {"items": [_item(quote="For RFP No. 9 add a privacy objection", numbers=["9"])]}
    got, problems = ins.check(raw, email, DOCS, BOOK)
    assert problems == [] and got.instructions["01"][0].numbers == ("9",)


SERIES_DOCS = [
    ins.Doc("00", "special_interrogatories", ("1", "2", "3")),
    ins.Doc("02", "form_interrogatories", ("1.1", "8.1", "8.2", "8.3", "10.1")),
]
SERIES_EMAIL = (
    "Thanks. For the responses to form interrogatories, add a relevance objection to the 8 series. "
    "Also, 10.1 should include a relevance objection. For the special interrogatory responses, "
    "Answer #2 should include a privacy objection.\nExample"
)


@pytest.mark.parametrize("eight", [["8"], ["8.x"], ["8.1", "8.2", "8.3"]])
def test_a_series_and_a_bare_dotted_number_after_it_are_read(eight) -> None:
    """The model may name a series as its head or as its responses.
    FALSIFIER: read no series, or no bare 10.1, and the email is refused."""
    raw = {"items": [
        _item(quote="add a relevance objection to the 8 series", numbers=eight, set_type="form_interrogatories"),
        _item(quote="Also, 10.1 should include a relevance objection", numbers=["10.1"]),
        _item(quote="Answer #2 should include a privacy objection", numbers=["2"],
              set_type="special_interrogatories"),
    ]}  # fmt: skip
    got, problems = ins.check(raw, SERIES_EMAIL, SERIES_DOCS, BOOK)
    assert problems == []
    assert [i.numbers for i in got.instructions["02"]] == [("8.1", "8.2", "8.3"), ("10.1",)]
    assert got.instructions["00"][0].numbers == ("2",)


def test_a_quote_naming_two_sets_is_split_by_code() -> None:
    """FALSIFIER: keep one instruction per quote and this is refused as numbers
    in different documents."""
    email = (
        "For the form interrogatories, add a relevance objection to the 8 series and 10.1, "
        "and for the special interrogatories to #2."
    )
    quote = email[:-1]
    raw = {"items": [_item(quote=quote, numbers=["8", "10.1", "2"])]}
    got, problems = ins.check(raw, email, SERIES_DOCS, BOOK)
    assert problems == []
    (form,), (special,) = got.instructions["02"], got.instructions["00"]
    assert (form.numbers, form.doc_type, form.quote) == (("8.1", "8.2", "8.3", "10.1"), "form_interrogatories", quote)
    assert (special.numbers, special.doc_type) == (("2",), "special_interrogatories")


@pytest.mark.parametrize(
    "email, item, fragment",
    [
        # A series the model returns only part of: not his instruction.
        (SERIES_EMAIL, _item(quote="add a relevance objection to the 8 series", numbers=["8.1"],
                             set_type="form_interrogatories"), "the quote names responses"),
        # A series no document in scope has.
        ("For form interrogatories, add a relevance objection to the 9 series.",
         _item(quote="For form interrogatories, add a relevance objection to the 9 series", numbers=["9"]), "the 9 series is in no document in scope"),
        # A number before any set is named: not split, and its numbers span two documents.
        ("For #2 and 10.1 in the special interrogatories and the form interrogatories, add a relevance objection.",
         _item(quote="For #2 and 10.1 in the special interrogatories and the form interrogatories, add a relevance "
                     "objection", numbers=["2", "10.1"]), "different documents"),
    ],
)  # fmt: skip
def test_a_series_or_split_code_cannot_place_is_still_refused(email, item, fragment) -> None:
    got, problems = ins.check({"items": [item]}, email, SERIES_DOCS, BOOK)
    assert not got.instructions and any(fragment in p for p in problems), problems


def test_a_refused_read_is_saved_and_replays_at_no_cost(tmp_path, capsys) -> None:
    import json

    from jobs.drafting.revise import instructions_replay as rp

    def ask(stage, system, user, max_tokens):
        return json.dumps({"items": []})

    with pytest.raises(ins.InstructionsRefused) as exc:
        ins.read("For RFP No. 9 add a privacy objection.", DOCS, BOOK, ask)
    assert exc.value.answers == ['{"items": []}'] * 2
    saved = tmp_path / rp.REFUSED
    rp.keep(saved, "For RFP No. 9 add a privacy objection.", DOCS, exc.value)
    book = tmp_path / "book.json"
    rows = [
        {"key": k, "kind": e.kind, "text": e.text, "names": list(e.names), "sets": [], "source": "invented"}
        for k, e in BOOK.entries.items()
    ]
    book.write_text(json.dumps(rows), encoding="utf-8")
    assert rp.main(["--refused", str(saved), "--book", str(book)]) == 1
    assert "REPLAY REFUSED" in capsys.readouterr().out
    answer = tmp_path / "answer.json"
    item = _item(quote="For RFP No. 9 add a privacy objection", numbers=["9"])
    answer.write_text(json.dumps({"items": [item]}), encoding="utf-8")
    email, docs = tmp_path / "email.txt", tmp_path / "docs.json"
    email.write_text("For RFP No. 9 add a privacy objection.", encoding="utf-8")
    docs.write_text(json.dumps(json.loads(saved.read_text(encoding="utf-8"))["docs"]), encoding="utf-8")
    argv = ["--email", str(email), "--answer", str(answer), "--docs", str(docs), "--book", str(book)]
    assert rp.main(argv) == 0
    assert "KEPT 01 requests_for_production 9 add_objection" in capsys.readouterr().out


# ---- every change is an item, in his order (2026-12-02) -----------------------------------------
#: The 12-01 shape, invented: two paragraphs, four changes over two sets, in
#: four styles (a series, a bare dotted number after "Also,", no number, a hash).
MULTI_EMAIL = (
    "For the responses to form interrogatories, are you able to fill in the 8 series regarding the "
    "Example Topic based on the records now in the file?\u00a0 Also, 10.1 should include the earlier "
    "condition as documented in the records.\n\n"
    "For the responses to special interrogatories, we have confirmed client never went to Example Clinic "
    "and only went to Sample Care.\u00a0 Answer #2 regarding the manager \u2013 it should be one or both of "
    "the people listed.\nExample Attorney\nExample Law Office"
)
MULTI_ANSWER = {
    "items": [
        _item(quote="are you able to fill in the 8 series regarding the Example Topic based on the records now "
              "in the file", numbers=["8"], set_type="form_interrogatories", part="answer", needs_records=True),
        _item(quote="Also, 10.1 should include the earlier condition as documented in the records",
              numbers=["10.1"], part="answer", needs_records=True),
        _item(quote="we have confirmed client never went to Example Clinic and only went to Sample Care",
              part="answer", text="Responding party never went to Example Clinic."),
        _item(quote="Answer #2 regarding the manager \u2013 it should be one or both of the people listed",
              numbers=["2"], set_type="special_interrogatories", mode="replace", part="answer", needs_records=True),
    ]
}  # fmt: skip


def test_every_change_of_a_multi_item_email_is_an_item_in_his_order() -> None:
    """Nothing refused, nothing dropped: the three answers to write from the
    records are the writer's (step 3b), the fact with no number is ``Left``,
    and every number he named is accounted for.
    FALSIFIER: refuse a change with no number and the read is refused twice
    and filed nothing (the 12-01 stop); drop it and a fact he confirmed is
    silently not made; keep them ``other`` and SMD writes them by hand."""
    got, problems = ins.check(MULTI_ANSWER, MULTI_EMAIL, SERIES_DOCS, BOOK)
    assert problems == [] and got.facts == ()
    form, special = got.instructions["02"], got.instructions["00"]
    assert [(i.act, i.numbers, i.keys) for i in form] == [
        ("answer_from_records", ("8.1", "8.2", "8.3"), (ins.RECORDS,)),
        ("answer_from_records", ("10.1",), (ins.RECORDS,)),
    ]  # fmt: skip
    assert [(i.act, i.numbers, i.keys) for i in special] == [("rewrite_answer", ("2",), (ins.RECORDS,))]
    assert [(x.why, x.numbers) for x in got.left] == [("no_response_named", ())]
    assert ins.Read.from_dict(got.to_dict()) == got


def test_a_change_code_cannot_write_stops_the_read_in_one_call_and_files_nothing() -> None:
    """A writable change beside one code cannot write: nothing is kept, the
    stop names each change in order, and the model is asked once.
    FALSIFIER: return the kept change and the revision files half of what he
    asked as if it were all of it."""
    import json

    email = "For RFP No. 9 add a privacy objection. We have confirmed the client had no other visits."
    answer = {"items": [
        _item(quote="We have confirmed the client had no other visits", part="answer",
              text="Responding party had no other visits."),
        _item(quote="For RFP No. 9 add a privacy objection", numbers=["9"]),
    ]}  # fmt: skip
    calls = []

    def ask(stage, system, user, max_tokens):
        calls.append(user)
        return json.dumps(answer)

    with pytest.raises(ins.InstructionsLeft) as exc:
        ins.read(email, DOCS, BOOK, ask)
    assert len(calls) == 1
    assert exc.value.problems == [
        "change 1 ('We have confirmed the client had no other visits'): code reads no response it names"
    ]
    assert exc.value.read.instructions["01"][0].numbers == ("9",)
    assert isinstance(exc.value, ins.InstructionsRefused)  # the job's existing stop catches it


def test_a_fact_for_several_responses_is_left_not_refused() -> None:
    """FALSIFIER: refuse it and the read is asked again for nothing, then refused."""
    email = "On special rog Nos. 1 and 2, the client did not have UM coverage."
    item = _item(quote="On special rog Nos. 1 and 2, the client did not have UM coverage", numbers=["1", "2"],
                 part="answer", text="Responding party did not have UM coverage.")  # fmt: skip
    got, problems = ins.check({"items": [item]}, email, DOCS, BOOK)
    assert problems == [] and [(x.why, x.numbers) for x in got.left] == [("fact_spans_responses", ("1", "2"))]


def test_changes_to_one_document_are_kept_in_the_order_he_wrote_them() -> None:
    """FALSIFIER: keep the model's order and a later change to a response is
    applied before an earlier one."""
    email = "For RFP No. 9 add a privacy objection. Then for RFP No. 3 add a relevance objection."
    raw = {"items": [
        _item(quote="for RFP No. 3 add a relevance objection", numbers=["3"]),
        _item(quote="For RFP No. 9 add a privacy objection", numbers=["9"]),
    ]}  # fmt: skip
    got, problems = ins.check(raw, email, DOCS, BOOK)
    assert problems == [] and [i.numbers for i in got.instructions["01"]] == [("9",), ("3",)]


def test_the_model_is_told_to_list_every_change_and_may_answer_other() -> None:
    """FALSIFIER: tell it to leave out what names no number and it does."""
    assert "List EVERY change" in ins.SYSTEM and '"other"' in ins.SYSTEM
    assert "leave out general rules that name none" not in ins.SYSTEM
    assert ins.MODES == ("add", "replace", "remove", "other") and ins.PARTS == ("objections", "answer", "whole")


# ---- a bare run of filed form interrogatory numbers (2026-12-01) -------------------------------
BARE_DOCS = [
    ins.Doc("00", "special_interrogatories", ("1", "2", "3")),
    ins.Doc("02", "form_interrogatories", ("1.1", "8.1", "8.2", "8.3", "10.1")),
]


@pytest.mark.parametrize(
    "text, want",
    [
        ("Please fill in 8.1 through 8.3 from the records.", ("8.1", "8.2", "8.3")),
        ("Add the earlier condition to 10.1.", ("10.1",)),
        ("8.1 and 8.2 need the employer.", ("8.1", "8.2")),
        # A figure that is no filed response is never read.
        ("He missed 1.5 days and 3.25 hours.", ()),
        # One number of a run that no document has: the run is not read.
        ("Update 8.1 through 8.9 please.", ()),
        ("See section 8.1 of the policy.", ()),
        # A filed number followed by a unit is a quantity (review, 2026-12-03).
        *(
            (f"Note that he lost {n} {unit} after the fall.", ())
            for n, unit in (
                ("8.2", "days"),
                ("8.3", "weeks"),
                ("1.1", "months"),
                ("10.1", "years"),
                ("8.1", "hours"),
                ("8.2", "minutes"),
                ("8.3", "feet"),
                ("8.1", "inches"),
                ("8.2", "pounds"),
                ("8.3", "miles"),
                ("8.1", "percent"),
                ("8.2", "times"),
                ("8.3", "x"),
                ("8.1", "ft"),
                ("8.2", "hrs"),
                ("8.3", "mins"),
                ("1.1", "lbs"),
            )
        ),
        ("Wages fell 8.2% after the fall.", ()),
        ("The bill was $8.3 thousand.", ()),
        ("He missed 8.2 weeks of work, please update 8.3.", ("8.3",)),
    ],
)
def test_a_bare_run_of_filed_dotted_responses_is_read(text, want) -> None:
    """FALSIFIER: read bare dotted numbers only after a lead word, a series or
    a dotted number, and "8.1 through 8.3" names nothing."""
    known = ins.dotted_responses(BARE_DOCS)
    assert num.numbers_in(text) == ()  # without the filed numbers, nothing (as before)
    assert tuple(n for _s, _e, ns in num.mentions(text, known=known) for n in ns) == want


def test_an_email_naming_filed_form_numbers_bare_is_read_not_refused() -> None:
    """2026-12-01: quotes naming 8.1 to 8.8 and 10.1 with no lead word read no
    number, so the items were refused and the request stopped (revise_unchecked).
    FALSIFIER: drop ``dotted_responses`` from ``_marks`` and both are refused."""
    email = (
        "Please add a relevance objection to 8.1 through 8.3.\n"
        "And 10.1 should include a relevance objection too.\nExample Attorney"
    )
    raw = {"items": [
        _item(quote="add a relevance objection to 8.1 through 8.3", numbers=["8.1", "8.2", "8.3"]),
        _item(quote="10.1 should include a relevance objection", numbers=["10.1"]),
    ]}  # fmt: skip
    got, problems = ins.check(raw, email, BARE_DOCS, BOOK)
    assert problems == []
    assert [i.numbers for i in got.instructions["02"]] == [("8.1", "8.2", "8.3"), ("10.1",)]


def test_a_bare_filed_dotted_number_no_item_keeps_is_still_named() -> None:
    """Read anywhere means it must be covered too: never dropped."""
    email = "Please add a relevance objection to 8.1. Also 10.1 needs work.\nExample Attorney"
    raw = {"items": [_item(quote="Please add a relevance objection to 8.1", numbers=["8.1"])]}
    _got, problems = ins.check(raw, email, BARE_DOCS, BOOK)
    assert any("response(s) 10.1" in p for p in problems), problems


@pytest.mark.parametrize(
    "text, want",
    [
        # 2026-12-01: "number 200xxx," (a six-figure claim number) read as response 200.
        ("Our claim number 204517, please update response 3.", ("3",)),
        ("Re number 204517, revise response 3.", ("3",)),
        ("Reference number 2045173: revise No. 3.", ("3",)),
        ("Number 20451 is the claim; fix request 12.", ("12",)),
        ("number 204517", ()),
    ],
)
def test_a_longer_number_is_never_read_as_a_response(text, want) -> None:
    """FALSIFIER: a response number with no boundary after it (the code the
    12-01 job ran) reads "200" out of "number 200xxx"; a number of more than
    four figures is never a response."""
    assert tuple(n for _s, _e, ns in num.mentions(text) for n in ns) == want
