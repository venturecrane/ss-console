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

from jobs.drafting.paper import blocks, catalog, draft, learn, ops, read, rebuild
from jobs.drafting.paper.model import Paper
from jobs.drafting.paper.profile import StyleProfile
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
    doc.add_paragraph(f"(A) The complexity of the invented issues: Nos. {_lst([1, 2, 3], f)}.")
    doc.add_paragraph("(C) The expedience of this method: No. 2 asks about the invented scene.")
    doc.add_paragraph(f"(E) The need for invented facts: Nos. {_lst(list(range(4, n + 1)), f)}.")
    doc.add_paragraph("I declare under penalty of perjury that the foregoing is true and correct.")


def filed(path: Path, f: Filing) -> Path:
    doc = docx.Document()
    doc.add_paragraph("Alex Example, Esq. (SBN 000001)")
    kit.bold(doc, "SUPERIOR COURT OF THE STATE OF CALIFORNIA", align_center=True)
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "INVENTED CASE"
    t.cell(0, 1).text = "Case No. 00CV000000"
    kit.bold(doc, f"PLAINTIFF'S {_KIND[f.type][1]}, SET {f.set_no}", align_center=True)
    first, second = _parties(f)
    doc.add_paragraph(f"PROPOUNDING PARTY: {first}")
    doc.add_paragraph(f"RESPONDING PARTY: {second}")
    doc.add_paragraph(f"SET NO.: {f.set_no}")
    _defs(doc, f)
    _items(doc, f)
    kit.closing(doc, kit.SetSpec(signature="table"))
    if f.declaration:
        _declaration(doc, f)
    doc.save(str(path))
    return path


def _corpus(folder: Path, f: Filing, sizes: tuple[int, ...] = (38, 40, 41)) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    sets = ("ONE", "TWO", "THREE", "FOUR")
    return [
        filed(folder / f"filing{k}.docx", replace(f, n=n, seed=k + 1, set_no=sets[k], prior=_prior(f, k)))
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
                {"reason": "A", "numbers": [1, 2, 3]},
                {"reason": "C", "numbers": [2]},
                {"reason": "E", "numbers": list(range(4, n + 1))},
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
}


@pytest.mark.parametrize("name", list(LAYOUTS))
def test_a_filing_rebuilt_in_another_filings_frame_matches_region_by_region(tmp_path: Path, name: str) -> None:
    f = LAYOUTS[name]
    paths = _corpus(tmp_path / "corpus", f)
    prof = _profile(paths, f.type)
    lines, code = rebuild.run(tmp_path / "corpus", f.type, prof)
    assert code == 0, "\n".join(lines)
    assert not [ln for ln in lines if ln.startswith("  ") and not ln.endswith(": same")], "\n".join(lines)
    assert lines[-1] == "3 of 3 filed sets rebuild the same in every region the draft writes"
    assert "filing1.docx (frame filing2.docx, template t1):" in lines


def test_the_rebuild_reports_only_the_words_that_differ(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    paths = _corpus(tmp_path / "corpus", Filing())
    path = tmp_path / "profile.json"
    _profile(paths, SROG).save(path)
    odd = filed(tmp_path / "corpus" / "filing3.docx", Filing(n=39, seed=9, set_no="FOUR"))
    doc = docx.Document(str(odd))
    para = next(p for p in doc.paragraphs if p.text.startswith("(C)"))
    para.runs[0].text = "(C) The expedience of this method: No. 2 concerns the invented scene."
    doc.save(str(odd))
    assert rebuild.main([str(tmp_path / "corpus"), "--type", SROG, "--profile", str(path)]) == 1
    out = capsys.readouterr().out
    # The frame's reason wording is the firm's: the filing rebuilt in the odd
    # frame, and the odd one rebuilt in a plain frame, each show only those words.
    assert "declaration: differ, block 6, word 9: 'concerns' for 'asks about' (ours, then the firm's)" in out
    assert "declaration: differ, block 6, word 9: 'asks about' for 'concerns' (ours, then the firm's)" in out
    assert "items: differ" not in out and "definitions: differ" not in out
    assert "2 of 4 filed sets" in out


def test_a_filing_with_no_other_of_its_template_is_not_proven(tmp_path: Path) -> None:
    paths = _corpus(tmp_path / "corpus", Filing(), sizes=(40,))
    lines, code = rebuild.run(tmp_path / "corpus", SROG, _profile(paths, SROG))
    assert code == 2 and lines[0] == "filing0.docx: no other filed set of its template to frame it"


# ---- the declaration -------------------------------------------------------------------------------------------------
def _frame(tmp_path: Path, f: Filing) -> tuple[Path, StyleProfile]:
    paths = _corpus(tmp_path / f"corpus-{f.type}-{f.declaration}", f)
    return paths[1], _profile(paths, f.type)


def _decl_text(p: Paper) -> list[str]:
    assert p.declaration is not None
    return _texts(p, p.declaration.ids)


def test_the_declaration_only_for_36_or_more_special_interrogatories(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    over = draft.new_set(SROG, frame, prof, _values(36))
    assert over.paper.declaration is not None
    assert [c.value for c in over.paper.declaration.count_mentions] == [36, 36]
    assert "(E) The need for invented facts: Nos. " + ", ".join(map(str, range(4, 37))) + "." in _decl_text(over.paper)
    assert "I am propounding to Defendant HILL INVENTED LLC the attached set of 36 special interrogatories." in (
        _decl_text(over.paper)
    )
    under = draft.new_set(SROG, frame, prof, _values(35))
    assert under.paper.declaration is None and len(under.paper.items) == 35
    prior = _values(30, declaration={**_values(30)["declaration"], "prior_propounded": 6})
    assert draft.new_set(SROG, frame, prof, prior).paper.declaration is not None


def test_the_declaration_only_for_36_or_more_admissions(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(type=RFA))
    over = draft.new_set(RFA, frame, prof, _values(36, RFA))
    assert any("36 requests for admission" in t for t in _decl_text(over.paper))
    assert any(t == "Code of Civil Procedure section 2033.050: 36" for t in _decl_text(over.paper))
    assert draft.new_set(RFA, frame, prof, _values(30, RFA)).paper.declaration is None


def test_never_a_declaration_for_production_requests(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(type=RFP, declaration=False))
    got = draft.new_set(RFP, frame, prof, _values(60, RFP))
    assert got.paper.declaration is None and len(got.paper.items) == 60
    assert not any("DECLARATION" in b.text for b in got.paper.blocks)


def test_a_draft_that_needs_a_declaration_from_a_frame_without_one_holds(tmp_path: Path) -> None:
    folder = tmp_path / "small"
    folder.mkdir()
    paths = [filed(folder / f"s{k}.docx", Filing(n=20 + k, seed=k, declaration=False)) for k in range(2)]
    with pytest.raises(ops.Refused, match="draft_declaration"):
        draft.new_set(SROG, paths[0], _profile(paths, SROG), _values(40))


def test_the_draft_writes_the_facts_and_drops_the_frames(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    got = draft.new_set(SROG, frame, prof, _values(40)).paper
    assert _texts(got, got.ident.ids) == [
        "PROPOUNDING PARTY: Plaintiff LEE INVENTED",
        "RESPONDING PARTY: Defendant HILL INVENTED LLC",
        "SET NO.: TWO",
    ]
    assert _texts(got, got.title.ids) == ["PLAINTIFF'S SPECIAL INTERROGATORIES, SET TWO"]
    words = " ".join(b.text for b in got.blocks)
    assert "matter 2" not in words and "RIVER2" not in words and "road 2" not in words
    assert _texts(got, got.items[0].ids) == [
        "SPECIAL INTERROGATORY NO. 1: Identify each WITNESS to the INCIDENT (Special Interrogatory wording invented)."
    ]


# ---- the profile's template decides the definition layout ------------------------------------------------------------
def _def_lines(p: Paper) -> list[str]:
    return [_texts(p, d.ids)[0] for d in p.definitions]


def test_the_template_decides_definition_numbering_and_quoting(tmp_path: Path) -> None:
    plain, plain_prof = _frame(tmp_path, Filing())
    got = draft.new_set(SROG, plain, plain_prof, _values(40)).paper
    assert _def_lines(got) == [
        "“INCIDENT,” means the invented fall at the invented store.",
        "“WITNESS” or “WITNESSES,” means any invented person who saw the INCIDENT.",
    ]
    numbered, num_prof = _frame(tmp_path, Filing(defs="numbered"))
    got = draft.new_set(SROG, numbered, num_prof, _values(40)).paper
    assert _def_lines(got) == [
        '1. "INCIDENT", means the invented fall at the invented store.',
        '2. "WITNESS(ES)", means any invented person who saw the INCIDENT.',
    ]
    assert [d.number for d in got.definitions] == [1, 2]


def test_the_template_decides_where_the_frames_own_definitions_show_nothing(tmp_path: Path) -> None:
    folder = tmp_path / "mixed"
    paths = _corpus(folder, Filing(defs="numbered"), sizes=(40, 41))
    bare = filed(folder / "filing9.docx", Filing(defs="numbered", plural=False, n=39, seed=9))
    prof = _profile([*paths, bare], SROG)
    assert len(prof.templates) == 1
    with_profile = draft.new_set(SROG, bare, prof, _values(40)).paper
    assert _def_lines(with_profile)[1] == '2. "WITNESS(ES)", means any invented person who saw the INCIDENT.'
    without = draft.new_set(SROG, bare, None, _values(40)).paper
    assert _def_lines(without)[1] == '2. "WITNESS" or "WITNESSES", means any invented person who saw the INCIDENT.'


def test_the_frames_plural_join_is_kept(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing(join="and"))
    got = draft.new_set(SROG, frame, prof, _values(40)).paper
    assert _def_lines(got)[1] == "“WITNESS” and “WITNESSES,” means any invented person who saw the INCIDENT."


def test_a_term_is_defined_before_its_first_use_and_a_sense_follows_its_term(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    defs = [
        {"term": "INCIDENT", "text": "means the invented fall seen by a witness."},
        {"term": "IDENTIFY", "text": "means to state an invented name."},
        {"term": "WITNESS", "text": "means any invented person."},
        {"term": "IDENTIFY", "text": "when used of a WITNESS, means to state an invented address."},
    ]
    got = draft.new_set(SROG, frame, prof, _values(40, definitions=defs)).paper
    assert _def_lines(got) == [
        "“WITNESS,” means any invented person.",
        "“INCIDENT,” means the invented fall seen by a WITNESS.",
        "“IDENTIFY,” means to state an invented name.",
        "“IDENTIFY,” when used of a WITNESS, means to state an invented address.",
    ]
    assert [t.term for t in draft.placed(draft.parse_values(_values(40, definitions=defs)).definitions)] == [
        "WITNESS",
        "INCIDENT",
        "IDENTIFY",
        "IDENTIFY",
    ]


# ---- every result re-reads, or it is refused ------------------------------------------------------------------------
def test_a_result_that_does_not_re_read_is_refused(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    values = _values(40)
    values["items"][5] = (
        "Describe invented subject 6.\nSPECIAL INTERROGATORY NO. 99: Describe another invented subject."
    )
    with pytest.raises(ops.Refused, match="draft_unread"):
        draft.new_set(SROG, frame, prof, values)


def test_values_and_frames_that_cannot_make_the_set_hold(tmp_path: Path) -> None:
    frame, prof = _frame(tmp_path, Filing())
    with pytest.raises(ops.Refused, match="draft_frame"):
        draft.new_set(RFA, frame, None, _values(40, RFA))
    with pytest.raises(ops.Refused, match="draft_unsupported"):
        draft.new_set(f"responses_to_{SROG}", frame, prof, _values(40))
    with pytest.raises(ops.Refused, match="draft_values"):
        draft.new_set(SROG, frame, prof, _values(40, items=[]))
    no_reasons = _values(40)
    del no_reasons["declaration"]
    with pytest.raises(ops.Refused, match="reason \\(A\\)"):
        draft.new_set(SROG, frame, prof, no_reasons)
