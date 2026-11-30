"""The PI catalog, the first-draft set writer and the onboarding proof
(design.md slice 5).

Every name, party and fact is invented. A "filing" here is an invented filed
set; several filings of one layout stand for a firm's corpus of one template,
each from a different invented matter (its own parties, set number, requests
and definitions), so a rebuild of one in another's frame is a real test of
what the draft writes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import docx
import paper_testkit as kit
import pytest

from jobs.drafting.paper import blocks, catalog, draft, learn, ops, read, rebuild, write
from jobs.drafting.paper.model import Paper
from jobs.drafting.paper.profile import StyleProfile
from jobs.drafting.paper.style import Style, majority, style_of
from jobs.drafting.revise import propounded

SROG, RFP, RFA = "special_interrogatories", "requests_for_production", "requests_for_admission"
_KIND = {
    SROG: ("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", "special interrogatories", "2030.050"),
    RFP: ("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", "requests for production", ""),
    RFA: ("REQUEST FOR ADMISSION", "REQUESTS FOR ADMISSION", "requests for admission", "2033.050"),
}


@dataclass
class Filing:
    type: str = SROG
    n: int = 40
    seed: int = 1
    set_no: str = "ONE"
    #: "plain": unnumbered, curly quotes, comma inside; "numbered": "1. ", straight quotes, comma outside.
    defs: str = "plain"
    #: Give the frame's definitions a plural (the plain "or" form, the numbered "(S)" form).
    plural: bool = True
    inline: bool = True
    lists: str = "written"  # "written" | "ranges"
    declaration: bool = True
    prior: int | None = None
    #: A paragraph of the set's own after the last request.
    trailer: bool = False
    #: The word joining an "or"-form plural's two forms.
    join: str = "or"
    #: The title names both parties ("PLAINTIFF X'S ... TO DEFENDANT Y, SET ONE").
    title_parties: bool = False
    #: The title is a cell of a caption table row beside the parties line.
    title_row: bool = False
    #: A definition of three terms ("A," "B," and "C" mean).
    multi: bool = False
    #: Filler lines ("/ / /") after the last request.
    filler: int = 0
    #: A notes page for the attorney after everything.
    notes: bool = False
    #: The identification lines in a two-cell table.
    ident_table: bool = False


def _parties(f: Filing) -> tuple[str, str]:
    return f"Plaintiff PAT SAMPLE{f.seed}", f"Defendant RIVER{f.seed} CO."


def _defs(doc: Any, f: Filing) -> None:
    kit.bold(doc, "DEFINITIONS")
    doc.add_paragraph("The following definitions apply to each request below.")
    s = f.seed
    if f.defs == "plain":
        doc.add_paragraph(f"“INCIDENT,” means the invented collision on invented road {s}.")
        doc.add_paragraph("This includes its invented aftermath.")
        if f.plural:
            doc.add_paragraph(f"“VEHICLE” {f.join} “VEHICLES,” means any invented car of model {s}.")
        doc.add_paragraph(f"“YOU,” means the invented defendant number {s}.")
        if f.multi:
            doc.add_paragraph(f"“DRIVER,” “OWNER,” and “RIDER” mean the invented persons of group {s}.")
    else:
        doc.add_paragraph(f'1. "INCIDENT", means the invented collision on invented road {s}.')
        doc.add_paragraph(
            f'2. "PERSON(S)", means any invented individual of group {s}.' if f.plural else '2. "PLACE", means here.'
        )
        doc.add_paragraph(f'3. "YOU", means the invented defendant number {s}.')


def _items(doc: Any, f: Filing) -> None:
    label = _KIND[f.type][0]
    for k in range(1, f.n + 1):
        words = f"State each fact about invented topic {k} of matter {f.seed}."
        if f.inline:
            doc.add_paragraph(f"{label} NO. {k}: {words}")
        else:
            kit.bold(doc, f"{label} NO. {k}:")
            doc.add_paragraph(words)
    if f.trailer:
        doc.add_paragraph("Produce each invented document at the invented office on the invented date.")
    for _ in range(f.filler):
        doc.add_paragraph("/ / /")


def _lst(nums: list[int], f: Filing) -> str:
    return f"{nums[0]}-{nums[-1]}" if f.lists == "ranges" and len(nums) >= 3 else ", ".join(map(str, nums))


def _declaration(doc: Any, f: Filing) -> None:
    n, (_, _, noun, statute) = f.n, _KIND[f.type]
    kit.bold(doc, "DECLARATION FOR ADDITIONAL DISCOVERY")
    doc.add_paragraph("I, Alex Example, declare: I am an attorney for Plaintiff.")
    doc.add_paragraph(f"I am propounding to {_parties(f)[1]} the attached set of {n} {noun}.")
    if f.prior is not None:
        doc.add_paragraph(
            f"I have previously propounded a total of {f.prior} {noun} to this party, of which {f.prior} were "
            "not form discovery."
        )
    doc.add_paragraph(f"Code of Civil Procedure section {statute}: {n}")
    s = f.seed
    doc.add_paragraph(f"(A) The complaint names invented road {s}: Nos. {_lst([1, 2, 3], f)}.")
    doc.add_paragraph(f"(C) The expedience of this method: No. 2 asks about invented scene {s}.")
    doc.add_paragraph(f"(E) The issues include invented claim {s}: Nos. {_lst(list(range(4, n + 1)), f)}.")
    doc.add_paragraph("I declare under penalty of perjury that the foregoing is true and correct.")


def filed(path: Path, f: Filing) -> Path:
    doc = docx.Document()
    doc.add_paragraph("Alex Example, Esq. (SBN 000001)")
    kit.bold(doc, "SUPERIOR COURT OF THE STATE OF CALIFORNIA", align_center=True)
    _caption(doc, f)
    first, second = _parties(f)
    title = f"PLAINTIFF'S {_KIND[f.type][1]}, SET {f.set_no}"
    if f.title_parties:
        title = f"{first.upper()}'S {_KIND[f.type][1]} TO {second.upper()}, SET {f.set_no}"
    if f.title_row:
        row = doc.add_table(rows=1, cols=2)
        row.cell(0, 0).text = f"PAT SAMPLE{f.seed}, Plaintiff, v. RIVER{f.seed} CO., Defendant."
        row.cell(0, 1).text = title
    else:
        kit.bold(doc, title, align_center=True)
    _ident(doc, f, [("PROPOUNDING PARTY:", first), ("RESPONDING PARTY:", second), ("SET NO.:", f.set_no)])
    _defs(doc, f)
    _items(doc, f)
    kit.closing(doc, kit.SetSpec(signature="table"))
    if f.declaration:
        _declaration(doc, f)
    if f.notes:
        doc.add_paragraph("Notes for the Attorney")
        doc.add_paragraph(f"Confirm invented fact {f.seed} with the client before serving these {f.n} requests.")
    doc.save(str(path))
    return path


def _caption(doc: Any, f: Filing) -> None:
    """The matter's caption table: its party block one paragraph a line, and
    its case number and judge, each its own matter's."""
    s = f.seed
    t = doc.add_table(rows=1, cols=2)
    party, case = t.cell(0, 0), t.cell(0, 1)
    party.text = f"PAT SAMPLE{s},"
    for line in ("Plaintiff,", "v.", f"RIVER{s} CO.,", "Defendant."):
        party.add_paragraph(line)
    case.text = f"Case No. {s:02d}CV0000{s}"
    case.add_paragraph(f"Judge: Hon. Invented Judge {s}")


def _ident(doc: Any, f: Filing, lines: list[tuple[str, str]]) -> None:
    if not f.ident_table:
        for head, value in lines:
            doc.add_paragraph(f"{head} {value}")
        return
    t = doc.add_table(rows=len(lines), cols=2)
    for k, (head, value) in enumerate(lines):
        t.cell(k, 0).text, t.cell(k, 1).text = head, value


def _corpus(folder: Path, f: Filing, sizes: tuple[int, ...] = (38, 40, 41)) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    sets = ("ONE", "TWO", "THREE", "FOUR")
    return [
        filed(
            folder / f"filing{k}.docx",
            replace(f, n=n, seed=k + 1, set_no=sets[k], prior=_prior(f, k), filler=f.filler * (k % 2)),
        )
        for k, n in enumerate(sizes)
    ]


def _prior(f: Filing, k: int) -> int | None:
    return None if f.prior is None else f.prior + k


def _profile(paths: list[Path], doc_type: str) -> StyleProfile:
    return learn.learn(doc_type, paths)


def _read(path: Path | bytes, profile: StyleProfile | None = None) -> Paper:
    blk = blocks.read_docx(path) if isinstance(path, Path) else blocks.from_document(docx.Document(_bio(path)))
    got = read.read(blk, profile)
    assert isinstance(got, Paper), got
    return got


def _bio(blob: bytes) -> Any:
    import io

    return io.BytesIO(blob)


def _texts(p: Paper, ids: list[str]) -> list[str]:
    by = {b.id: b.text for b in p.blocks}
    return [by[i] for i in ids]


def _style(frame: Path) -> Style:
    """The style a test drafts in: the frame corpus's own (every filing of a
    test corpus shares one layout)."""
    return style_of(_read(frame))


def _draft(frame: Path, prof: StyleProfile | None, values: dict[str, Any], doc_type: str = SROG) -> Paper:
    return draft.new_set(doc_type, frame, prof, values, _style(frame)).paper


def _values(n: int, doc_type: str = SROG, **over: Any) -> dict[str, Any]:
    label = _KIND[doc_type][0].title()
    values: dict[str, Any] = {
        "parties": {"propounding": "Plaintiff LEE INVENTED", "responding": "Defendant HILL INVENTED LLC"},
        "set_number": 2,
        "definitions": [
            {"term": "INCIDENT", "text": "means the invented fall at the invented store."},
            {"term": "WITNESS(ES)", "text": "means any invented person who saw the incident."},
        ],
        "items": [f"Describe invented subject {k}." for k in range(1, n + 1)],
        "declaration": {
            "reasons": [
                {"reason": "A", "numbers": [1, 2, 3], "text": "(A) The complaint names the invented store: Nos. 1."},
                {"reason": "C", "numbers": [2], "text": "(C) The expedience of this method: No. 2 is short."},
                {"reason": "E", "numbers": list(range(4, n + 1)), "text": "(E) The issues include falls: Nos. 4."},
            ]
        },
    }
    values["items"][0] = f"Identify each witness to the incident ({label} wording invented)."
    values.update(over)
    return values


# ---- the catalog --------------------------------------------------------------------------------------------------
def test_catalog_has_one_recipe_per_type_with_its_proof_keys() -> None:
    assert set(catalog.RECIPES) == {
        SROG,
        RFP,
        RFA,
        f"responses_to_{SROG}",
        f"responses_to_{RFP}",
        f"responses_to_{RFA}",
        "responses_to_form_interrogatories",
        "amended_responses",
    }
    srog = catalog.recipe(SROG)
    assert srog.proof_key("first_draft") == "document-drafter.special_interrogatories.first_draft"
    assert srog.limit_statute == "2030.030" and srog.declaration_statute == "2030.050"
    assert catalog.recipe(RFA).limit_statute == "2033.030"
    assert not catalog.recipe(RFP).limited and not catalog.recipe(RFP).allows("first_draft", "attach_declaration")
    assert catalog.recipe(f"responses_to_{RFP}").allows("first_draft", "build_index")
    with pytest.raises(KeyError):
        srog.proof_key("amended")
    with pytest.raises(KeyError):
        catalog.recipe("memo")


def test_the_revise_lane_reads_its_limits_from_the_catalog() -> None:
    assert propounded.LIMITED is catalog.LIMITED == frozenset({SROG, RFA})
    assert propounded.ADD_TYPES is catalog.ADDABLE == frozenset({SROG})
    assert ops.LIMITED is catalog.LIMITED


def test_needs_declaration_counts_what_was_already_propounded() -> None:
    srog, rfp = catalog.recipe(SROG), catalog.recipe(RFP)
    assert not srog.needs_declaration(35) and srog.needs_declaration(36)
    assert srog.needs_declaration(30, prior=6) and not srog.needs_declaration(30, prior=5)
    assert not rfp.needs_declaration(200)


# ---- the onboarding proof: a filing rebuilt in another filing's frame ----------------------------------------------
LAYOUTS = {
    "plain-inline": Filing(),
    "numbered-two-block-ranges": Filing(defs="numbered", inline=False, lists="ranges"),
    "prior-sets": Filing(prior=12),
    "rfa": Filing(type=RFA),
    "rfp-trailer": Filing(type=RFP, declaration=False, inline=False, trailer=True),
    # Each of these fails the proof without its fix: the title's party wording
    # in capitals, a definition of three terms, the frame's filler lines, a notes
    # page the draft never writes, identification lines in table cells, and a
    # title in a caption row beside another matter's parties line.
    "parties-in-the-title": Filing(title_parties=True),
    "a-definition-of-three-terms": Filing(multi=True),
    "filler-lines-in-one-frame": Filing(filler=3),
    "a-notes-page": Filing(notes=True),
    "identification-in-a-table": Filing(ident_table=True),
    "title-in-a-caption-row": Filing(title_row=True),
}


@pytest.mark.parametrize("name", list(LAYOUTS))
def test_a_filing_rebuilt_in_another_filings_frame_matches_region_by_region(tmp_path: Path, name: str) -> None:
    f = LAYOUTS[name]
    paths = _corpus(tmp_path / "corpus", f)
    prof = _profile(paths, f.type)
    lines, code = rebuild.run(tmp_path / "corpus", f.type, prof)
    assert code == 0, "\n".join(lines)
    scored = [ln for ln in lines if ln.startswith("  ") and "(kept from the frame)" not in ln]
    assert all(ln.endswith(": same") for ln in scored), "\n".join(lines)
    assert lines[-1] == "3 of 3 filed sets rebuild the same in every region the draft writes"
    assert "filing1.docx (frame filing2.docx, template t1):" in lines
    assert not any(ln.strip().startswith("notes:") for ln in lines)


def test_the_caption_and_the_title_rows_parties_line_are_written_and_scored(tmp_path: Path) -> None:
    paths = _corpus(tmp_path / "corpus", Filing(title_row=True))
    lines, code = rebuild.run(tmp_path / "corpus", SROG, _profile(paths, SROG))
    assert code == 0 and "  caption: same" in lines and "  title: same" in lines, "\n".join(lines)
    assert not any("kept from the frame" in ln and ln.strip().startswith(("caption", "title")) for ln in lines)
    values = rebuild.recorded(_read(paths[0]), paths[0])
    assert values["caption"] == {
        "party": ["PAT SAMPLE1,", "Plaintiff,", "v.", "RIVER1 CO.,", "Defendant."],
        "case": ["Case No. 01CV00001", "Judge: Hon. Invented Judge 1"],
    }


def test_a_caption_kept_from_the_frame_fails_the_proof(tmp_path: Path) -> None:
    paths = _corpus(tmp_path / "corpus", Filing())
    prof = _profile(paths, SROG)
    values = rebuild.recorded(_read(paths[0]))  # no file: no caption facts
    lines, ok = rebuild.rebuild_one(SROG, _read(paths[0], prof), paths[1], prof, values)
    assert not ok and any(ln.startswith("caption: differ") for ln in lines), "\n".join(lines)


def test_the_caption_gains_and_loses_lines_with_the_values(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    party = ["LEE INVENTED,", "an invented person,", "Plaintiff,", "v.", "HILL INVENTED LLC,", "Defendant."]
    values = _values(40, caption={"party": party, "case": ["Case No. 99CV99999", "Dept. 7"]})
    got = draft.new_set(SROG, frame, prof, values, _style(frame))
    doc = docx.Document(_bio(got.written.blob))
    cells = [[p.text for p in c.paragraphs if p.text] for c in doc.tables[0].rows[0].cells]
    # the judge line has no value: it goes; the department line is new: it follows the case number
    assert cells == [party, ["Case No. 99CV99999", "Dept. 7"]]


def test_the_rebuild_reports_only_the_words_that_differ(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    paths = _corpus(tmp_path / "corpus", Filing())
    path = tmp_path / "profile.json"
    _profile(paths, SROG).save(path)
    odd = filed(tmp_path / "corpus" / "filing3.docx", Filing(n=39, seed=9, set_no="FOUR"))
    doc = docx.Document(str(odd))
    para = next(p for p in doc.paragraphs if p.text.startswith("“YOU"))
    para.runs[0].text = "“YOU”, means the invented defendant number 9."
    doc.save(str(odd))
    assert rebuild.main([str(tmp_path / "corpus"), "--type", SROG, "--profile", str(path)]) == 1
    out = capsys.readouterr().out
    # The odd filing's own style is what most of it shows (the comma inside):
    # its one odd definition differs, by that word only.
    assert "definitions: differ, block 6, word 1: '“YOU,”' for '“YOU”,' (ours, then the firm's)" in out
    assert "items: differ" not in out and "declaration: differ" not in out
    assert "3 of 4 filed sets" in out


def test_a_filing_with_no_other_of_its_template_is_not_proven(tmp_path: Path) -> None:
    paths = _corpus(tmp_path / "corpus", Filing(), sizes=(40,))
    lines, code = rebuild.run(tmp_path / "corpus", SROG, _profile(paths, SROG))
    assert code == 2 and lines[0] == (
        f"filing0.docx: no other filed {SROG} set of its template, with its regions, to frame it"
    )


def test_a_frame_is_chosen_for_the_regions_the_rebuild_needs(tmp_path: Path) -> None:
    folder = tmp_path / "corpus"
    folder.mkdir()
    paths = [
        filed(folder / "filing0.docx", Filing(n=40, seed=1)),
        filed(folder / "filing1.docx", Filing(n=30, seed=2, set_no="TWO", declaration=False)),
        filed(folder / "filing2.docx", Filing(n=41, seed=3, set_no="THREE")),
    ]
    lines, code = rebuild.run(folder, SROG, _profile(paths, SROG))
    # The next file has no declaration, so the 40 are framed in the one after it.
    assert "filing0.docx (frame filing2.docx, template t1):" in lines, "\n".join(lines)
    assert code == 0, "\n".join(lines)


# ---- the declaration -------------------------------------------------------------------------------------------------
def _frame(tmp_path: Path, f: Filing) -> tuple[Path, StyleProfile]:
    paths = _corpus(tmp_path / f"corpus-{f.type}-{f.declaration}-{f.defs}-{f.join}", f)
    return paths[1], _profile(paths, f.type)


def _decl_text(p: Paper) -> list[str]:
    assert p.declaration is not None
    return _texts(p, p.declaration.ids)


def test_the_declaration_only_for_36_or_more_special_interrogatories(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    over = _draft(frame, prof, _values(36))
    assert over.declaration is not None
    assert [c.value for c in over.declaration.count_mentions] == [36, 36]
    assert "(E) The issues include falls: Nos. " + ", ".join(map(str, range(4, 37))) + "." in _decl_text(over)
    assert "I am propounding to Defendant HILL INVENTED LLC the attached set of 36 special interrogatories." in (
        _decl_text(over)
    )
    under = _draft(frame, prof, _values(35))
    assert under.declaration is None and len(under.items) == 35
    prior = _values(30, declaration={**_values(30)["declaration"], "prior_propounded": 6})
    assert _draft(frame, prof, prior).declaration is not None


def test_the_declaration_only_for_36_or_more_admissions(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(type=RFA))
    over = _draft(frame, prof, _values(36, RFA), RFA)
    assert any("36 requests for admission" in t for t in _decl_text(over))
    assert any(t == "Code of Civil Procedure section 2033.050: 36" for t in _decl_text(over))
    assert _draft(frame, prof, _values(30, RFA), RFA).declaration is None


def test_never_a_declaration_for_production_requests(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(type=RFP, declaration=False))
    got = _draft(frame, prof, _values(60, RFP), RFP)
    assert got.declaration is None and len(got.items) == 60
    assert not any("DECLARATION" in b.text for b in got.blocks)


def test_a_draft_that_needs_a_declaration_from_a_frame_without_one_holds(tmp_path: Path) -> None:
    folder = tmp_path / "small"
    folder.mkdir()
    paths = [filed(folder / f"s{k}.docx", Filing(n=20 + k, seed=k, declaration=False)) for k in range(2)]
    with pytest.raises(ops.Refused, match="draft_declaration"):
        _draft(paths[0], _profile(paths, SROG), _values(40))


def test_the_reason_sentences_are_the_values_never_the_frames(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    got = _decl_text(_draft(frame, prof, _values(40)))
    assert "(A) The complaint names the invented store: Nos. 1, 2, 3." in got
    assert "(C) The expedience of this method: No. 2 is short." in got
    assert not any("invented road 2" in t or "invented scene 2" in t for t in got)
    bare_reasons = _values(40)
    for r in bare_reasons["declaration"]["reasons"]:
        del r["text"]
    with pytest.raises(ops.Refused, match="draft_values: the values give no sentence for reason"):
        _draft(frame, prof, bare_reasons)


# ---- the facts --------------------------------------------------------------------------------------------------------
def test_the_draft_writes_the_facts_and_drops_the_frames(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    got = _draft(frame, prof, _values(40))
    assert _texts(got, got.ident.ids) == [
        "PROPOUNDING PARTY: Plaintiff LEE INVENTED",
        "RESPONDING PARTY: Defendant HILL INVENTED LLC",
        "SET NO.: TWO",
    ]
    assert _texts(got, got.title.ids) == ["PLAINTIFF'S SPECIAL INTERROGATORIES, SET TWO"]
    words = " ".join(b.text for b in got.blocks)
    assert "matter 2" not in words and "RIVER2" not in words and "road 2" not in words


def test_value_text_is_written_as_authored_never_re_cased(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    defs = [
        {"term": "INCIDENT", "text": "means the invented fall during the school year."},
        {"term": "SCHOOL YEAR", "text": "means the invented term at Middle School."},
        {"term": "PLAINTIFF", "text": "means the invented Plaintiff, a natural person."},
    ]
    values = _values(40, definitions=defs)
    values["items"][1] = "State what the incident cost the plaintiff in the school year."
    got = _draft(frame, prof, values)
    assert _def_lines(got) == [
        "“INCIDENT,” means the invented fall during the school year.",
        "“SCHOOL YEAR,” means the invented term at Middle School.",
        "“PLAINTIFF,” means the invented Plaintiff, a natural person.",
    ]
    assert _texts(got, got.items[0].ids) == [
        "SPECIAL INTERROGATORY NO. 1: Identify each witness to the incident (Special Interrogatory wording invented)."
    ]
    assert _texts(got, got.items[1].ids) == [
        "SPECIAL INTERROGATORY NO. 2: State what the incident cost the plaintiff in the school year."
    ]


def test_the_title_and_declaration_parties_come_from_the_values(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(title_parties=True))
    named = {
        "title.propounding": "PLAINTIFF LEE INVENTED",
        "title.responding": "DEFENDANT HILL INVENTED, LLC",
        "declaration.responding": "Defendant HILL INVENTED, LLC",
    }
    got = _draft(frame, prof, _values(40, named=named))
    assert _texts(got, got.title.ids) == [
        "PLAINTIFF LEE INVENTED'S SPECIAL INTERROGATORIES TO DEFENDANT HILL INVENTED, LLC, SET TWO"
    ]
    assert "I am propounding to Defendant HILL INVENTED, LLC the attached set of 40 special interrogatories." in (
        _decl_text(got)
    )


def test_a_frame_naming_a_party_the_draft_cannot_replace_holds(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(title_parties=True))
    doc = docx.Document(str(frame))
    title = next(p for p in doc.paragraphs if "SPECIAL INTERROGATORIES TO" in p.text)
    title.runs[0].text = title.text.replace("DEFENDANT RIVER2 CO.", "RIVERCORP HOLDINGS")
    doc.save(str(frame))
    with pytest.raises(ops.Refused, match="draft_party: the frame's title.responding names 'RIVERCORP HOLDINGS'"):
        _draft(frame, None, _values(40))
    named = _values(40, named={"title.responding": "HILL INVENTED LLC"})
    got = _draft(frame, None, named)
    assert _texts(got, got.title.ids) == [
        "PLAINTIFF LEE INVENTED'S SPECIAL INTERROGATORIES TO HILL INVENTED LLC, SET TWO"
    ]


def test_the_frames_filler_lines_go_and_the_values_filler_is_written(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(filler=3))
    assert sum(b.text == "/ / /" for b in _read(frame).blocks) == 3
    got = _draft(frame, prof, _values(40))
    assert not any(b.text == "/ / /" for b in got.blocks)
    some = _draft(frame, prof, _values(40, filler=[{"after": 40, "text": "/ / /"}]))
    assert _texts(some, some.items[-1].ids)[-1] == "/ / /"
    assert sum(b.text == "/ / /" for b in some.blocks) == 1


# ---- the style: the template's, then the style given; never the frame's ---------------------------------------------
def _def_lines(p: Paper) -> list[str]:
    return [_texts(p, d.ids)[0] for d in p.definitions]


def test_the_style_decides_definition_numbering_and_quoting(tmp_path: Path) -> None:
    plain, plain_prof = _frame(tmp_path, Filing())
    got = _draft(plain, plain_prof, _values(40))
    assert _def_lines(got) == [
        "“INCIDENT,” means the invented fall at the invented store.",
        "“WITNESS” or “WITNESSES,” means any invented person who saw the incident.",
    ]
    numbered, _ = _frame(tmp_path, Filing(defs="numbered"))
    got = draft.new_set(SROG, plain, None, _values(40), _style(numbered)).paper
    assert _def_lines(got) == [
        '1. "INCIDENT", means the invented fall at the invented store.',
        '2. "WITNESS(ES)", means any invented person who saw the incident.',
    ]
    assert [d.number for d in got.definitions] == [1, 2]


def test_the_set_number_and_label_forms_come_from_the_style_never_the_frame(tmp_path: Path) -> None:
    frame, _ = _frame(tmp_path, Filing())
    style = replace(_style(frame), set_head="SET NUMBER: ", set_word="ONE (1)", title_set="ONE (1)", label_after=".")
    got = draft.new_set(SROG, frame, None, _values(40), style).paper
    assert _texts(got, got.ident.ids)[-1] == "SET NUMBER: TWO (2)"
    assert _texts(got, got.title.ids) == ["PLAINTIFF'S SPECIAL INTERROGATORIES, SET TWO (2)"]
    assert _texts(got, got.items[1].ids) == ["SPECIAL INTERROGATORY NO. 2. Describe invented subject 2."]
    with pytest.raises(ops.Refused, match="draft_style: no set_head"):
        draft.new_set(SROG, frame, None, _values(40))


def test_the_firms_majority_style_is_each_fields_most_shown_value() -> None:
    a, b = Style(quote="curly", punct="inside"), Style(quote="straight", punct="inside", join="and")
    assert majority([a, b, Style(quote="curly")]) == Style(quote="curly", punct="inside", join="and")


def test_the_template_fills_what_the_style_leaves_open(tmp_path: Path) -> None:
    folder = tmp_path / "mixed"
    paths = _corpus(folder, Filing(defs="numbered"), sizes=(40, 41))
    bare = filed(folder / "filing9.docx", Filing(defs="numbered", plural=False, n=39, seed=9))
    prof = _profile([*paths, bare], SROG)
    assert len(prof.templates) == 1
    style = _style(bare)
    assert style.plural is None
    got = draft.new_set(SROG, bare, prof, _values(40), style).paper
    assert _def_lines(got)[1] == '2. "WITNESS(ES)", means any invented person who saw the incident.'
    with pytest.raises(ops.Refused, match="draft_style: no plural"):
        draft.new_set(SROG, bare, None, _values(40), style)


def test_the_styles_plural_join_is_written(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(join="and"))
    got = _draft(frame, prof, _values(40))
    assert _def_lines(got)[1] == "“WITNESS” and “WITNESSES,” means any invented person who saw the incident."


def test_the_definitions_are_written_in_the_values_order(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    defs = [
        {"term": "INCIDENT", "text": "means the invented fall seen by a WITNESS."},
        {"term": "IDENTIFY", "text": "means to state an invented name."},
        {"term": "WITNESS", "text": "means any invented person."},
        {"term": "IDENTIFY", "text": "when used of a WITNESS, means to state an invented address."},
    ]
    got = _draft(frame, prof, _values(40, definitions=defs))
    assert _def_lines(got) == [
        "“INCIDENT,” means the invented fall seen by a WITNESS.",
        "“IDENTIFY,” means to state an invented name.",
        "“WITNESS,” means any invented person.",
        "“IDENTIFY,” when used of a WITNESS, means to state an invented address.",
    ]


def test_a_definition_of_several_terms_keeps_them_all(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    defs = [{"term": "DRIVER", "also": ["OWNER", "RIDER"], "text": "mean the invented persons of the fall."}]
    got = _draft(frame, prof, _values(40, definitions=defs))
    assert _def_lines(got) == ["“DRIVER,” “OWNER,” and “RIDER” mean the invented persons of the fall."]


# ---- the writer sets a paragraph inside a table cell -------------------------------------------------------------------
def test_the_writer_sets_the_words_of_a_table_cell(tmp_path: Path) -> None:
    path = filed(tmp_path / "t.docx", Filing(ident_table=True))
    paper = _read(path)
    row = next(b for b in paper.blocks if b.text.startswith("RESPONDING PARTY:"))
    assert row.in_table
    out = write.write(paper, [write.SetText(row.id, "RESPONDING PARTY: | Defendant HILL INVENTED LLC")], path)
    assert out.problems == []
    got = _read(out.blob)
    assert next(b.text for b in got.blocks if b.id == row.id) == "RESPONDING PARTY: | Defendant HILL INVENTED LLC"
    with pytest.raises(write.WriteRefused, match="gives 1 cells for its 2"):
        write.write(paper, [write.SetText(row.id, "RESPONDING PARTY: Defendant HILL")], path)


# ---- every result re-reads, or it is refused ------------------------------------------------------------------------
def test_a_result_that_does_not_re_read_is_refused(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    values = _values(40)
    values["items"][5] = (
        "Describe invented subject 6.\nSPECIAL INTERROGATORY NO. 99: Describe another invented subject."
    )
    with pytest.raises(ops.Refused, match="draft_unread"):
        _draft(frame, prof, values)


def test_values_and_frames_that_cannot_make_the_set_hold(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    with pytest.raises(ops.Refused, match="draft_frame"):
        _draft(frame, None, _values(40, RFA), RFA)
    with pytest.raises(ops.Refused, match="draft_unsupported"):
        draft.new_set(f"responses_to_{SROG}", frame, prof, _values(40))
    with pytest.raises(ops.Refused, match="draft_values"):
        _draft(frame, prof, _values(40, items=[]))
    no_reasons = _values(40)
    del no_reasons["declaration"]
    with pytest.raises(ops.Refused, match="reason \\(A\\)"):
        _draft(frame, prof, no_reasons)
