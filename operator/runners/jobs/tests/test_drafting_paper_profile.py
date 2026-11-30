"""The style profile (design.md section 2, slice 2): learned at $0 from a
firm's filed papers, every measured value an expectation when reading.

Every name, party and fact is invented. Template A is one firm's layout: a
bold DEFINITIONS title over unnumbered definitions with curly quotes and the
comma inside, "X" or "XS" plurals, the count stated four times, lists written
out after "No."/"Nos.", a signature table, and a plain notes page. Template B
is the same firm's second template of the type: capitals titles, straight
quotes with the comma outside, "X(S)" plurals, ranges, signature lines.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import paper_testkit as kit
import pytest
from docx import Document

from jobs.drafting.paper import blocks, learn, read, rehearse
from jobs.drafting.paper.model import Paper, Unread
from jobs.drafting.paper.profile import StyleProfile, Template, check, measure


@dataclass
class Firm:
    n: int = 12  # the statute line's count is read at two or three figures
    template: str = "A"
    numbered_defs: bool = False
    quote: str = "curly"  # "curly" | "straight"
    counts: int = 4
    definitions: bool = True
    #: The signature form; "" for the template's own (a table in A, lines in B).
    signature: str = ""


def _title(doc, text: str, template: str) -> None:
    if template == "A":
        kit.bold(doc, text)
    else:
        doc.add_paragraph(text.upper())


def _term(t: str, f: Firm) -> str:
    if f.template == "B":
        return f'"{t}",'
    return f"“{t},”" if f.quote == "curly" else f'"{t},"'


def _definitions(doc, f: Firm) -> None:
    _title(doc, "DEFINITIONS", f.template)
    doc.add_paragraph("The following definitions apply to each interrogatory below.")
    lines = [f"{_term('YOU', f)} means Defendant RIVER CO. and its invented agents."]
    if f.template == "A":
        o, c = ("“", "”") if f.quote == "curly" else ('"', '"')
        lines.append(f"{o}VEHICLE{c} or {_term('VEHICLES', f)} means the invented truck.")
    else:
        lines.append('"PERSON(S)" means any invented natural person or entity.')
    lines.append(f"{_term('INCIDENT', f)} means the invented event.")
    for k, line in enumerate(lines, 1):
        doc.add_paragraph(f"{k}. {line}" if f.numbered_defs else line)


def _declaration(doc, f: Firm) -> None:
    n = f.n
    _title(doc, "DECLARATION FOR ADDITIONAL DISCOVERY", f.template)
    doc.add_paragraph("I, Alex Example, declare: I am an attorney for Plaintiff.")
    said = [
        f"I am propounding to Defendant RIVER CO. the attached set of {n} special interrogatories.",
        f"Code of Civil Procedure section 2030.050: {n}",
        f"This set consists of {n} interrogatories.",
        f"I have a total of {n} interrogatories in this set for these reasons:",
    ]
    for line in said[: f.counts]:
        doc.add_paragraph(line)
    if f.template == "A":
        doc.add_paragraph("(A) The complexity of the invented issues: Nos. " + ", ".join(map(str, range(1, 4))) + ".")
        doc.add_paragraph("(C) The expedience of this method: No. 1.")
        doc.add_paragraph("(E) The need for invented facts: Nos. " + ", ".join(map(str, range(4, n + 1))) + ".")
    else:
        doc.add_paragraph("(A) The complexity of the invented issues: Nos. 1-3.")
        doc.add_paragraph(f"(E) The need for invented facts: Nos. 4 through {n}.")
    # longer than a closing line, so only a reading that finds the declaration title can place it
    doc.add_paragraph(
        "I declare under penalty of perjury that the foregoing is true and correct, executed on an invented date."
    )


def firm_set(path: Path, f: Firm | None = None) -> Path:
    f = f or Firm()
    doc = Document()
    kit.caption(doc, "PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE", "ONE")
    if f.definitions:
        _definitions(doc, f)
    for k in range(1, f.n + 1):
        doc.add_paragraph(f"SPECIAL INTERROGATORY NO. {k}: State each fact about invented topic {k}.")
    kit.closing(doc, kit.SetSpec(signature=f.signature or ("table" if f.template == "A" else "lines")))
    _declaration(doc, f)
    if f.template == "A":
        doc.add_paragraph("Notes for the Attorney")
        doc.add_paragraph("Confirm the invented date with the client before this set is served.")
    doc.save(str(path))
    return path


def _corpus(folder: Path, firms: list[Firm]) -> list[Path]:
    folder.mkdir(exist_ok=True)
    return [firm_set(folder / f"{k}.docx", f) for k, f in enumerate(firms)]


def _profile(tmp_path: Path) -> StyleProfile:
    paths = _corpus(tmp_path / "corpus", [Firm(n=10), Firm(n=11), Firm(n=12)])
    return learn.learn("special_interrogatories", paths)


def _read(path: Path, profile: StyleProfile | None = None) -> Paper | Unread:
    return read.read(blocks.read_docx(path), profile)


NUMBERED_CURLY = Firm(numbered_defs=True, quote="curly")
PLAIN_STRAIGHT = Firm(quote="straight")
CORE_WHY = "profile: fits no template on definitions.present, definitions.numbered, term_quote.mark; nearest"


def test_learned_profile_has_the_firms_measured_values(tmp_path: Path) -> None:
    prof = _profile(tmp_path)
    assert prof.documents == 3 and prof.type == "special_interrogatories"
    assert prof.detectors == {"title": ["bold"], "items": ["label"]}
    assert [t.name for t in prof.templates] == ["t1"] and prof.templates[0].documents == 3
    assert prof.templates[0].values == {
        "type": ["special_interrogatories"],
        "definitions.present": [True],
        "definitions.numbered": [False],
        "definitions.marker": ["bold"],
        "declaration.marker": ["bold"],
        "notes.marker": ["plain"],
        "notes.title": ["NOTES FOR THE ATTORNEY"],
        "term_quote.mark": ["curly"],
        "term_quote.punct": ["inside", "none"],
        "plural_form": ["none", "or"],
        "plural_join": ["or"],
        "declaration.count_mentions": [4],
        "declaration.reason_lists": ["lettered"],
        "declaration.list_style": ["written"],
        "declaration.list_noun_one": ["No."],
        "declaration.list_noun_many": ["Nos."],
        "signature.form": ["table"],
        "signature.position": ["after_last_item"],
    }


def test_profile_json_round_trip_writes_one_value_as_a_scalar(tmp_path: Path) -> None:
    prof = _profile(tmp_path)
    prof.save(tmp_path / "p.json")
    data = json.loads((tmp_path / "p.json").read_text())
    values = data["templates"][0]["values"]
    assert values["declaration.count_mentions"] == 4
    assert values["term_quote.punct"] == ["inside", "none"]
    assert data["detectors"] == {"title": "bold", "items": "label"}
    assert StyleProfile.load(tmp_path / "p.json") == prof


def test_unknown_field_or_schema_is_refused() -> None:
    bad = {"schema": 3, "type": "x", "templates": [{"name": "t1", "values": {"definitions.colour": "red"}}]}
    with pytest.raises(ValueError, match="unknown fields"):
        StyleProfile.from_json(bad)
    with pytest.raises(ValueError, match="schema"):
        StyleProfile.from_json({"schema": 1, "type": "x"})


def test_a_paper_in_the_firms_style_reads_under_the_profile(tmp_path: Path) -> None:
    prof = _profile(tmp_path)
    got = _read(firm_set(tmp_path / "new.docx", Firm(n=14)), prof)
    assert isinstance(got, Paper) and len(got.items) == 14


@pytest.mark.parametrize(
    "altered,region,why",
    [
        (Firm(numbered_defs=True), "definitions", f"{CORE_WHY} t1: definitions.numbered expected false got true"),
        (Firm(quote="straight"), "definitions", f"{CORE_WHY} t1: term_quote.mark expected curly got straight"),
        (Firm(counts=2), "declaration", "profile: declaration.count_mentions expected 4 got 2 (template t1)"),
    ],
)
def test_an_altered_paper_is_unread_under_the_profile_and_reads_without(
    tmp_path: Path, altered: Firm, region: str, why: str
) -> None:
    prof = _profile(tmp_path)
    path = firm_set(tmp_path / "altered.docx", altered)
    assert isinstance(_read(path), Paper)  # today's reader, no profile: reads
    got = _read(path, prof)
    assert isinstance(got, Unread), "expected the profile to fail the paper closed"
    assert got.region == region and got.why == why and got.block_id


def test_a_paper_of_another_type_is_unread_under_the_profile(tmp_path: Path) -> None:
    prof = _profile(tmp_path)
    got = _read(kit.response_docx(tmp_path / "r.docx"), prof)
    assert isinstance(got, Unread) and got.region == "type"
    assert got.why == "profile: type expected special_interrogatories got responses_to_special_interrogatories"


def _two_templates(tmp_path: Path, extra: list[Firm] | None = None) -> StyleProfile:
    firms = [NUMBERED_CURLY, PLAIN_STRAIGHT, NUMBERED_CURLY, PLAIN_STRAIGHT, *(extra or [])]
    return learn.learn("special_interrogatories", _corpus(tmp_path / "corpus", firms))


def test_two_template_corpus_learns_two_templates_each_with_single_core_values(tmp_path: Path) -> None:
    prof = _two_templates(tmp_path)
    assert [(t.name, t.documents) for t in prof.templates] == [("t1", 2), ("t2", 2)]
    t1, t2 = prof.templates
    assert t1.variants("definitions.numbered") == [True] and t1.variants("term_quote.mark") == ["curly"]
    assert t2.variants("definitions.numbered") == [False] and t2.variants("term_quote.mark") == ["straight"]
    for k, f in enumerate((NUMBERED_CURLY, PLAIN_STRAIGHT)):
        got = _read(firm_set(tmp_path / f"t{k}.docx", Firm(n=10, numbered_defs=f.numbered_defs, quote=f.quote)), prof)
        assert isinstance(got, Paper), got


@pytest.mark.parametrize(
    "mixed,why",
    [
        # numbered (template t1) with straight quotes (template t2): fits neither
        (Firm(numbered_defs=True, quote="straight"), "t1: term_quote.mark expected curly got straight"),
        (Firm(numbered_defs=False, quote="curly"), "t1: definitions.numbered expected true got false"),
    ],
)
def test_a_paper_mixing_two_templates_is_unread_naming_the_nearest(tmp_path: Path, mixed: Firm, why: str) -> None:
    """Against one whole-type profile both values of each core field are
    variants and the mix passes; against templates it fits neither."""
    prof = _two_templates(tmp_path)
    got = _read(firm_set(tmp_path / "mixed.docx", mixed), prof)
    assert isinstance(got, Unread), "a paper mixing two templates must not read"
    assert got.region == "definitions" and got.why == f"{CORE_WHY} {why}" and got.block_id


def test_a_departure_is_reported_against_the_matching_template_only(tmp_path: Path) -> None:
    prof = _two_templates(tmp_path)
    got = _read(firm_set(tmp_path / "c.docx", Firm(quote="straight", counts=3)), prof)
    assert isinstance(got, Unread)
    assert got.why == "profile: declaration.count_mentions expected 4 got 3 (template t2)"


NO_DEFINITIONS = Firm(definitions=False, signature="lines")


def test_a_template_without_definitions_never_explains_a_paper_with_them(tmp_path: Path) -> None:
    """The firm also files the type with no definitions at all. A paper WITH
    definitions that fits neither definitions template is explained by the
    definitions template it differs from least, never held for some unrelated
    field (its signature) against the template that has no definitions."""
    prof = _two_templates(tmp_path, extra=[NO_DEFINITIONS, NO_DEFINITIONS])
    assert [t.variants("definitions.present") for t in prof.templates] == [[True], [True], [False]]
    got = _read(firm_set(tmp_path / "mixed.docx", Firm(numbered_defs=True, quote="straight")), prof)
    assert isinstance(got, Unread)
    assert got.region == "definitions" and got.why == f"{CORE_WHY} t1: term_quote.mark expected curly got straight"
    plain = _read(firm_set(tmp_path / "none.docx", Firm(n=10, definitions=False, signature="lines")), prof)
    assert isinstance(plain, Paper), plain


def test_a_paper_without_definitions_never_fits_a_definitions_template(tmp_path: Path) -> None:
    prof = _two_templates(tmp_path)
    got = _read(firm_set(tmp_path / "none.docx", NO_DEFINITIONS), prof)
    assert isinstance(got, Unread) and got.region == "definitions"
    assert got.why.startswith(f"{CORE_WHY} t1: definitions.present expected true got false")


def test_a_layout_only_one_firm_paper_shows_is_a_template(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Every corpus paper is the firm's own, so a variant is learned by adding
    its paper and relearning: one paper makes a template, shown with its count."""
    variant = Firm(numbered_defs=True, quote="straight")
    prof = _two_templates(tmp_path, extra=[variant])
    assert [(t.name, t.documents) for t in prof.templates] == [("t1", 2), ("t2", 2), ("t3", 1)]
    got = _read(firm_set(tmp_path / "like-variant.docx", Firm(n=10, numbered_defs=True, quote="straight")), prof)
    assert isinstance(got, Paper), got
    out = tmp_path / "p.json"
    assert learn.main([str(tmp_path / "corpus"), "--type", "special_interrogatories", "--out", str(out)]) == 0
    assert "template t3: 1 papers" in capsys.readouterr().out


def test_a_corpus_of_distinct_layouts_learns_one_template_each(tmp_path: Path) -> None:
    prof = learn.learn("special_interrogatories", _corpus(tmp_path / "corpus", [NUMBERED_CURLY, PLAIN_STRAIGHT]))
    assert [(t.name, t.documents) for t in prof.templates] == [("t1", 1), ("t2", 1)]


def test_an_unread_caused_by_the_detector_pin_names_the_pin(tmp_path: Path) -> None:
    """Template B marks its titles in capitals; a profile pinned to bold
    cannot read it, and must say so rather than cite a later region."""
    path = firm_set(tmp_path / "b.docx", Firm(template="B"))
    plain = _read(path)
    assert isinstance(plain, Paper) and plain.detectors["title"] == "caps"
    prof = learn.learn("special_interrogatories", _corpus(tmp_path / "corpus", [Firm(n=10), Firm(n=11)]))
    got = _read(path, prof)
    assert isinstance(got, Unread)
    assert got.region == "title" and got.why == "profile: title detector caps not among [bold]"


def _two_readings(path: Path, quote: str) -> Path:
    """A paper two pinned title detectors read differently: under bold its
    title is a bold line saying RESPONSES (yet no item has a response), under
    caps its title is the caption cell naming the set, which agrees."""
    o, c = ("“", "”") if quote == "curly" else ('"', '"')
    doc = Document()
    doc.add_paragraph("Alex Example, Esq. (SBN 000001)")
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "PAT SAMPLE, Plaintiff, v. RIVER CO., Defendant."
    t.cell(0, 1).text = "PLAINTIFF'S SPECIAL INTERROGATORIES"
    doc.add_paragraph("DEFINITIONS")  # capitals, not bold
    doc.add_paragraph(f"{o}YOU,{c} means Defendant RIVER CO.")
    doc.add_paragraph(f"{o}INCIDENT,{c} means the invented event.")
    kit.bold(doc, "Responses to Special Interrogatories, Set One")
    for k in range(1, 4):
        doc.add_paragraph(f"SPECIAL INTERROGATORY NO. {k}: State invented fact {k}.")
    doc.add_paragraph("Dated: a day")
    doc.save(str(path))
    return path


def test_the_reading_kept_is_the_one_whose_type_agrees_whatever_the_wording(tmp_path: Path) -> None:
    """Both pairs read; the kept one is chosen by a fixed rule (type agrees
    with the items, then the profile's order), so a quote edit to the body
    changes the departure reported, never which reading is held."""
    prof = StyleProfile(
        type="special_interrogatories",
        documents=2,
        detectors={"title": ["bold", "caps"], "items": ["label"]},
        templates=[
            Template(
                "t1",
                2,
                {"type": ["special_interrogatories"], "definitions.numbered": [False], "term_quote.mark": ["curly"]},
            )
        ],
    )
    curly = _read(_two_readings(tmp_path / "curly.docx", "curly"), prof)
    assert isinstance(curly, Paper) and curly.type == "special_interrogatories" and curly.detectors["title"] == "caps"
    straight = _read(_two_readings(tmp_path / "straight.docx", "straight"), prof)
    assert isinstance(straight, Unread)
    assert straight.why == f"{CORE_WHY} t1: term_quote.mark expected curly got straight"


def test_no_profile_and_empty_profile_read_alike(tmp_path: Path) -> None:
    path = firm_set(tmp_path / "x.docx", Firm(numbered_defs=True, quote="straight", counts=2))
    plain = _read(path)
    empty = _read(path, StyleProfile(type="special_interrogatories"))
    assert isinstance(plain, Paper) and isinstance(empty, Paper)
    assert plain.detectors == empty.detectors and len(plain.items) == len(empty.items)
    assert check(StyleProfile(type="special_interrogatories"), plain) is None
    assert measure(plain)["definitions.numbered"][0][0] is True


def test_learn_stops_on_an_unread_or_other_type_paper(tmp_path: Path) -> None:
    gap = kit.set_docx(tmp_path / "gap.docx", kit.SetSpec(skip=(3,)))
    with pytest.raises(learn.LearnError, match="gap.docx: unread region=items"):
        learn.learn("special_interrogatories", [gap])
    resp = kit.response_docx(tmp_path / "r.docx")
    with pytest.raises(learn.LearnError, match="reads as responses_to_special_interrogatories"):
        learn.learn("special_interrogatories", [resp])


def test_learn_and_rehearse_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _corpus(tmp_path / "corpus", [Firm(n=10), Firm(n=11), Firm(n=12)])
    out = tmp_path / "profile.json"
    assert learn.main([str(tmp_path / "corpus"), "--type", "special_interrogatories", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "special_interrogatories: 3 papers, 1 templates" in printed
    assert "term_quote.punct: VARIANTS inside, none" in printed
    assert "invented topic" not in printed
    check_dir = tmp_path / "check"
    _corpus(check_dir, [Firm(n=13), Firm(n=13, counts=2)])
    assert rehearse.main([str(check_dir)]) == 0
    capsys.readouterr()
    assert rehearse.main([str(check_dir), "--profile", str(out)]) == 1
    printed = capsys.readouterr().out
    assert "1.docx: UNREAD region=declaration" in printed
    assert "profile: declaration.count_mentions expected 4 got 2 (template t1)" in printed
    assert "2 files, 1 read, 1 not" in printed
