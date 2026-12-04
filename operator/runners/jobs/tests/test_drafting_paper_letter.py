"""The letter reader, the letterhead module and the letter learner, on
invented .docx letters built here (``letter_testkit``)."""

from __future__ import annotations

import hashlib
import io
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from letter_testkit import COUNSEL, FIRM, INSURER, STREET, LetterSpec, build, save
from smokeball_connector.docx_format import render_document
from smokeball_connector.docx_format_types import STARTER_MARKER
from smokeball_connector.letterhead import FirmIdentity, apply_letterhead, is_starter_derived

from jobs.drafting import paper_profiles
from jobs.drafting.paper import learn, letter, letter_forms as forms, letter_profile, letterhead as lh_mod

M = lh_mod.Margins(1440, 1440, 1440, 1440)


def _read(spec: LetterSpec | None = None) -> tuple[object, letter.Letter]:
    doc = build(spec)
    got = letter.read(letter.blocks_of(doc))
    assert isinstance(got, letter.Letter), got
    return doc, got


def _texts(lt: letter.Letter, ids: list[str]) -> list[str]:
    return [lt.block(i).text for i in ids]


# --- the reader --------------------------------------------------------------------------


def test_letterhead_in_the_header_is_read_as_the_letterhead() -> None:
    doc, lt = _read(LetterSpec(head="header"))
    assert lt.letterhead and all(i.startswith("h.") for i in lt.letterhead)
    assert _texts(lt, lt.letterhead)[0] == FIRM
    assert lh_mod.find(doc).place == "header"


def test_letterhead_as_a_body_table_is_read_as_the_letterhead() -> None:
    doc, lt = _read(LetterSpec(head="table"))
    assert lt.letterhead == ["t0.r0"]
    assert lh_mod.find(doc).place == "body_table"


def test_letterhead_as_paragraphs_above_the_date() -> None:
    doc, lt = _read(LetterSpec(head="paras"))
    assert _texts(lt, lt.letterhead)[0] == FIRM
    assert lh_mod.find(doc).place == "body_paragraphs"


def test_each_part_is_read_and_every_block_has_one_part() -> None:
    _, lt = _read()
    assert lt.block(lt.date).text == "December 3, 2026"
    assert _texts(lt, lt.delivery) == ["VIA EMAIL ONLY"]
    assert _texts(lt, lt.addressee) == [
        "Pat Example, Esq.",
        "Example Defense LLP",
        "200 Sample Road",
        "Testville, AZ 85001",
    ]
    assert len(lt.re) == 2
    assert lt.block(lt.salutation).text == "Dear Counsel:"
    assert len(lt.body) == 2
    assert lt.block(lt.closing).text == "Very truly yours,"
    assert lt.firm_line is not None and lt.block(lt.firm_line).text == FIRM
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]
    assert _texts(lt, lt.initials) == ["AS/rt"]
    assert _texts(lt, lt.enc) == ["Enclosures"]
    assert _texts(lt, lt.cc) == ["cc: Test Client (via email)"]
    ids = [i for i, _ in lt.assignment()]
    assert Counter(ids) == Counter(b.id for b in lt.blocks)


def test_a_signer_without_a_firm_line_or_title() -> None:
    _, lt = _read(LetterSpec(firm_line=False, title=False, tail=False))
    assert lt.firm_line is None
    assert _texts(lt, lt.signer) == ["Alex Sample"]
    assert lt.cc == lt.enc == lt.initials == []


def test_re_with_a_tab_and_re_as_a_table() -> None:
    doc, tab = _read(LetterSpec(re="tab"))
    seen = letter_profile.measure(doc, tab)
    assert seen["re.form"][0][0] == "label+tab"
    assert seen["re.label"][0][0] == "Re:"
    assert seen["re.emphasis"][0][0] == "bold"
    doc, tbl = _read(LetterSpec(re="table"))
    seen = letter_profile.measure(doc, tbl)
    assert seen["re.form"][0][0] == "table"
    assert seen["re.label"][0][0] == "Re:"
    assert len(tbl.re) == 2 and {i.split(".")[0] for i in tbl.re} == {tbl.re[0].split(".")[0]}
    assert tbl.re[0].startswith("t") and tbl.addressee[-1] not in tbl.re
    doc, none = _read(LetterSpec(re="none"))
    assert none.re == []
    assert letter_profile.measure(doc, none)["re.form"][0][0] == "none"


@pytest.mark.parametrize(("salutation", "punct"), [("Dear Counsel:", ":"), ("Dear Pat,", ",")])
def test_colon_and_comma_salutations(salutation: str, punct: str) -> None:
    doc, lt = _read(LetterSpec(salutation=salutation))
    assert lt.block(lt.salutation).text == salutation
    assert letter_profile.measure(doc, lt)["salutation.punct"][0][0] == punct


def test_cc_and_enclosure_lines_and_their_labels() -> None:
    doc, lt = _read()
    seen = letter_profile.measure(doc, lt)
    assert seen["cc.label"][0][0] == "cc:"
    assert seen["enc.label"][0][0] == "Enclosures"
    assert seen["signature.gap_lines"][0][0] == 3
    assert seen["closing.firm_line"][0][0] is True
    assert seen["delivery.present"][0][0] is True


@pytest.mark.parametrize(
    ("spec", "code"),
    [
        (LetterSpec(date="sometime soon"), "no_date"),
        (LetterSpec(closing="Until then"), "no_closing"),
    ],
)
def test_an_unread_letter_names_a_code_never_words(spec: LetterSpec, code: str) -> None:
    got = letter.read(letter.blocks_of(build(spec)))
    assert isinstance(got, letter.Unread)
    assert got.code == code and got.code in letter.CODES


def test_body_measures_are_resolved_as_word_resolves_them() -> None:
    doc, lt = _read()
    seen = letter_profile.measure(doc, lt)
    assert seen["font.family"][0][0] == "Book Antiqua"
    assert seen["font.size_pt"][0][0] == 12.0
    assert seen["body.first_line_indent_in"][0][0] == 0.5
    assert seen["body.line_spacing"][0][0] == 1.0
    assert seen["body.space_after_pt"][0][0] == 12.0
    assert seen["date.format"][0][0] == "month_d_yyyy"
    assert seen["page2.header"][0][0] == "own"


# --- holding the letterhead --------------------------------------------------------------


def _moved(m: lh_mod.Margins, left: int = 0, right: int = 0, top: int = 0) -> lh_mod.Margins:
    return lh_mod.Margins(m.top + top, m.right + right, m.bottom, m.left + left)


@pytest.mark.parametrize("head", ["header", "table", "floating", "paras"])
@pytest.mark.parametrize("left_in", [0.6, -0.4])
def test_hold_keeps_the_letterhead_where_it_was(head: str, left_in: float) -> None:
    doc = build(LetterSpec(head=head))
    lh = lh_mod.find(doc)
    edges, anchor, printed = lh_mod.edges(doc, lh), lh_mod.anchor_in(doc, lh), lh_mod.print_of(lh)
    after = _moved(M, left=round(left_in * 1440), right=-360, top=720)
    lh_mod.set_margins(doc, after)
    lh_mod.hold(doc, M, after)
    again = lh_mod.find(doc)
    assert lh_mod.anchor_in(doc, again) == anchor
    assert lh_mod.edges(doc, again) == edges
    assert lh_mod.print_of(again) == printed


def test_hold_moves_a_floating_table_by_minus_the_change() -> None:
    doc = build(LetterSpec(head="floating"))
    after = _moved(M, left=864, top=720)
    lh_mod.set_margins(doc, after)
    lh_mod.hold(doc, M, after)
    fl = lh_mod.find(doc).pieces[0].el.tblPr.find(f"{lh_mod._W}tblpPr")
    assert fl.get(f"{lh_mod._W}tblpX") == str(250 - 864)
    assert fl.get(f"{lh_mod._W}tblpY") == str(120 - 720)


def test_without_hold_the_letterhead_moves_with_the_margin() -> None:
    """The falsifier: the measure sees a margin change that nothing held."""
    for head in ("header", "table", "floating"):
        doc = build(LetterSpec(head=head))
        before = lh_mod.anchor_in(doc, lh_mod.find(doc))
        lh_mod.set_margins(doc, _moved(M, left=864))
        assert lh_mod.anchor_in(doc, lh_mod.find(doc)) == (before or 0) + 864


@pytest.mark.parametrize(
    ("spec", "code"),
    [
        (LetterSpec(head="table", table_jc="center"), "table_centred"),
        (LetterSpec(head="table", table_w_type="pct"), "table_width_share"),
    ],
)
def test_hold_refuses_a_letterhead_it_cannot_place_and_changes_nothing(spec: LetterSpec, code: str) -> None:
    doc = build(spec)
    before = lh_mod.print_of(lh_mod.find(doc)), lh_mod.find(doc).pieces[0].el.xml
    after = _moved(M, left=864)
    with pytest.raises(lh_mod.Unplaced) as e:
        lh_mod.hold(doc, M, after)
    assert e.value.code == code
    assert (lh_mod.print_of(lh_mod.find(doc)), lh_mod.find(doc).pieces[0].el.xml) == before


def test_print_of_sees_a_change_to_what_the_letterhead_prints() -> None:
    doc = build(LetterSpec(head="header"))
    lh = lh_mod.find(doc)
    printed = lh_mod.print_of(lh)
    lh.pieces[0].el.findall(f".//{lh_mod._W}t")[0].text = "ANOTHER INVENTED FIRM"
    assert lh_mod.print_of(lh) != printed


# --- the learner ---------------------------------------------------------------------------


def _corpus(tmp_path: Path, specs: list[LetterSpec]) -> Path:
    d = tmp_path / "letters"
    d.mkdir()
    for k, s in enumerate(specs):
        save(d / f"letter-{k:02d}.docx", s)
    return d


def test_learner_groups_two_templates_and_keeps_disagreeing_values(tmp_path: Path) -> None:
    d = _corpus(
        tmp_path,
        [
            LetterSpec(head="header", salutation="Dear Counsel:"),
            LetterSpec(head="header", salutation="Dear Pat,"),
            LetterSpec(head="table"),
        ],
    )
    prof = learn.learn_letters(sorted(d.glob("*.docx")), "invented")
    assert [t.documents for t in prof.templates] == [2, 1]
    first, second = prof.templates
    assert first.variants("letterhead.place") == ["header"]
    assert first.variants("salutation.punct") == [":", ","]
    assert second.variants("letterhead.place") == ["body_table"]
    assert first.variants("letterhead.anchor_in") == [0.625]
    out = tmp_path / "letter.json"
    assert learn.main([str(d), "--type", "letter", "--out", str(out)]) == 0
    loaded = letter_profile.LetterProfile.load(out)
    assert loaded.to_json() == prof.to_json() | {"firm": ""}
    assert json.loads(out.read_text())["templates"][0]["values"]["salutation.punct"] == [":", ","]


def test_an_unread_letter_is_left_out_and_counted(tmp_path: Path) -> None:
    d = _corpus(tmp_path, [LetterSpec(), LetterSpec(closing="Until then")])
    prof = learn.learn_letters(sorted(d.glob("*.docx")), identity=NOT_AUTHORED)
    assert prof.documents == 1
    assert prof.unread == {"no_closing": 1}


def test_fewer_than_half_read_refuses_the_learn_naming_no_file(tmp_path: Path) -> None:
    d = _corpus(tmp_path, [LetterSpec(), LetterSpec(closing="Until then"), LetterSpec(date="sometime soon")])
    with pytest.raises(learn.LearnError, match=r"1 of 3 letters read.*#2 no_closing, #3 no_date") as e:
        learn.learn_letters(sorted(d.glob("*.docx")), identity=NOT_AUTHORED)
    assert "letter-" not in str(e.value)
    assert learn.main([str(d), "--type", "letter", "--out", str(tmp_path / "x.json")]) == 1
    assert not (tmp_path / "x.json").exists()


def test_report_prints_counts_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    d = _corpus(tmp_path, [LetterSpec(), LetterSpec(head="table"), LetterSpec(date="sometime soon")])
    assert learn.main([str(d), "--type", "letter", "--report"]) == 0
    out = capsys.readouterr().out
    assert "letter: 2 read, 1 unread" in out
    assert "unread no_date: 1" in out
    assert "template t1: 1 letters" in out
    assert "salutation.punct: 1 values" in out
    for words in ("letter-0", "INVENTED", "Dear", "Very truly", "Counsel", "Example", "Re:"):
        assert words not in out
    assert not list(tmp_path.glob("*.json"))


def test_a_letter_profile_may_be_pinned() -> None:
    assert paper_profiles.validate({"letter": {"path": "profiles/letter.json"}}) == []
    assert paper_profiles.validate({"letters": {"path": "profiles/letter.json"}})


# --- the variable lines' patterns, counts, signers and sources ---------------------------


IDENT = FirmIdentity(
    authored=True,
    name=FIRM,
    street="100 Example Avenue, Suite 1",
    city_state_zip="Testville, AZ 85000",
    phone="(555) 010-0000",
    source="test",
)
NOT_AUTHORED = FirmIdentity(authored=False)


@pytest.mark.parametrize(
    ("salutation", "form"),
    [
        ("Dear Mr. Example:", "Dear {honorific} {last}:"),
        ("Dear Pat,", "Dear {first},"),
        ("Dear Pat Example:", "Dear {first} {last}:"),
        ("Dear Counsel:", "Dear Counsel:"),
        ("To Whom It May Concern:", "To Whom It May Concern:"),
    ],
)
def test_salutation_form_replaces_the_name_with_its_parts(salutation: str, form: str) -> None:
    doc, lt = _read(LetterSpec(salutation=salutation))
    assert letter_profile.measure(doc, lt)["salutation.form"][0][0] == form


@pytest.mark.parametrize("re_form", ["tab", "table"])
def test_re_fields_are_the_ordered_labels_keyed_by_who_it_is_to(re_form: str) -> None:
    lines = ("Claim No.: 0000-TEST", "Date of Loss: 01/02/2026", "Your Insured: Lee Sample")
    doc, lt = _read(LetterSpec(re=re_form, addressee=INSURER, re_lines=lines))
    seen = letter_profile.measure(doc, lt)
    assert seen["re.fields.insurer"][0][0] == "Claim No. | Date of Loss | Your Insured"
    assert "re.fields.counsel" not in seen
    doc, lt = _read(LetterSpec(re=re_form, addressee=COUNSEL, re_lines=("Case No.: CV-0000",)))
    seen = letter_profile.measure(doc, lt)
    assert seen["re.fields.counsel"][0][0] == "Case No."
    assert "re.fields.insurer" not in seen


def test_delivery_words_and_initials_form_are_patterns() -> None:
    doc, lt = _read(LetterSpec(delivery_words="Via Email: pat@example.test", initials="AS:rt"))
    seen = letter_profile.measure(doc, lt)
    assert seen["delivery.words"][0][0] == "Via Email: {email}"
    assert seen["initials.form"][0][0] == "XX:xx"


def test_signature_blocks_are_kept_per_signer_with_counts(tmp_path: Path) -> None:
    other = ("Attorney at Law", "Direct: (555) 010-0002")
    d = _corpus(
        tmp_path,
        [LetterSpec(), LetterSpec(), LetterSpec(signer="Jordan Sample", titles=other, firm_line=False)],
    )
    prof = learn.learn_letters(sorted(d.glob("*.docx")), identity=NOT_AUTHORED)
    t = prof.templates[0]
    assert isinstance(t, letter_profile.LetterTemplate)
    block = "Very truly yours,\n{firm}\n{blank x3}\n{name}\nAttorney at Law"
    assert t.signatures[forms.signer_key("Alex Sample")] == {block: 2}
    want = "Very truly yours,\n{blank x3}\n{name}\nAttorney at Law\nDirect: {number}"
    assert t.signatures[forms.signer_key("Jordan  sample")] == {want: 1}
    assert "Sample" not in json.dumps(prof.to_json())


def test_each_value_is_kept_with_how_many_letters_showed_it(tmp_path: Path) -> None:
    sals = ("Dear Counsel:", "Dear Counsel:", "Dear Pat,")
    d = _corpus(tmp_path, [LetterSpec(salutation=s) for s in sals])
    prof = learn.learn_letters(sorted(d.glob("*.docx")), identity=NOT_AUTHORED)
    t = prof.templates[0]
    assert isinstance(t, letter_profile.LetterTemplate)
    assert t.counts["salutation.punct"] == {":": 2, ",": 1}
    assert t.counts["salutation.form"] == {"Dear Counsel:": 2, "Dear {first},": 1}
    out = tmp_path / "p.json"
    prof.save(out)
    assert letter_profile.LetterProfile.load(out).to_json() == prof.to_json()


def test_sources_name_every_letter_by_id_and_hash_never_its_name(tmp_path: Path) -> None:
    d = _corpus(tmp_path, [LetterSpec(), LetterSpec(head="table")])
    files = sorted(d.glob("*.docx"))
    prof = learn.learn_letters(files, identity=NOT_AUTHORED, ids={files[0]: "doc-1"})
    assert sorted(s["file_id"] for s in prof.sources) == sorted(["doc-1", learn.file_id(files[1])])
    assert {s["sha256"] for s in prof.sources} == {hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    assert {s["template"] for s in prof.sources} == {"t1", "t2"}
    assert "letter-0" not in json.dumps(prof.to_json())


def test_a_letterhead_our_authored_path_printed_is_ours() -> None:
    doc = build(LetterSpec(head="none"))
    assert apply_letterhead(doc, IDENT)
    assert is_starter_derived(doc, IDENT)
    # Held in place (moved by a margin change), it still prints what we print.
    lh_mod.hold(doc, M, _moved(M, left=360))
    assert is_starter_derived(doc, IDENT)
    # The firm's own letterhead, the same firm name set its own way, is not.
    assert not is_starter_derived(build(LetterSpec(head="header")), IDENT)
    assert not is_starter_derived(build(LetterSpec(head="table")), IDENT)
    # Unauthored, or no identity passed (the renderer's call): nothing to match.
    assert not is_starter_derived(doc, NOT_AUTHORED)
    assert not is_starter_derived(doc)


def test_a_file_rendered_on_our_starter_is_ours() -> None:
    data, _ = render_document("Dear Counsel:\n\nBody.", "letter", None, firm_identity=IDENT)
    assert is_starter_derived(Document(io.BytesIO(data)), NOT_AUTHORED)
    doc = build()
    doc.core_properties.keywords = STARTER_MARKER
    assert is_starter_derived(doc)


def test_there_is_one_starter_check() -> None:
    assert not hasattr(lh_mod, "is_starter_derived")
    assert not hasattr(lh_mod, "authored_print")


def test_the_learner_never_takes_a_file_we_made(tmp_path: Path) -> None:
    d = _corpus(tmp_path, [LetterSpec()])
    ours = build(LetterSpec(head="none"))
    apply_letterhead(ours, IDENT)
    ours.save(str(d / "letter-99.docx"))
    files = sorted(d.glob("*.docx"))
    prof = learn.learn_letters(files, identity=IDENT)
    assert (prof.documents, prof.unread) == (1, {"starter_derived": 1})
    assert "unread starter_derived: 1" in "\n".join(learn.report_letters(files, IDENT))
    # A corpus of only files we made learns nothing.
    with pytest.raises(learn.LearnError, match="#1 starter_derived"):
        learn.learn_letters([d / "letter-99.docx"], identity=IDENT)


# --- review of piece 1: signer blocks, lines over the date, the head, the corpus ----------


def _para(doc: Any, text: str) -> Any:
    return next(p for p in doc.paragraphs if p.text == text)


def _before(doc: Any, anchor: str, *lines: str) -> None:
    p = _para(doc, anchor)
    for line in lines:
        p.insert_paragraph_before(line)


def _read_doc(doc: Any) -> letter.Letter:
    got = letter.read(letter.blocks_of(doc))
    assert isinstance(got, letter.Letter), got
    return got


def _one_part_each(lt: letter.Letter) -> None:
    ids = [i for i, _ in lt.assignment()]
    assert len(ids) == len(set(ids))


def test_firm_line_after_a_blank_line_is_the_firm_line_not_the_signer() -> None:
    doc = build(LetterSpec(tail=False))
    _para(doc, "Very truly yours,")._p.addnext(Document().add_paragraph()._p)
    lt = _read_doc(doc)
    assert lt.firm_line is not None and lt.block(lt.firm_line).text == FIRM
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]
    assert letter_profile.measure(doc, lt)["signature.gap_lines"][0][0] == 3


def test_two_stacked_signers_are_read() -> None:
    doc = build(LetterSpec(tail=False))
    title = _para(doc, "Attorney at Law")
    for line in ("Bo Example", "", "", ""):  # built bottom-up after the title
        title._p.addnext(Document().add_paragraph(line)._p)
    lt = _read_doc(doc)
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]
    assert [_texts(lt, c) for c in lt.cosigners] == [["Bo Example"]]
    _one_part_each(lt)
    seen = letter_profile.measure(doc, lt)
    assert [k for k, _ in seen["signer.name"]] == [forms.signer_key("Alex Sample"), forms.signer_key("Bo Example")]
    assert str(seen["signature.block"][1][0]).split("\n")[2] == "{blank x3}"


def test_a_two_line_firm_signature_is_read() -> None:
    doc = build(LetterSpec(tail=False))
    _para(doc, FIRM)._p.addnext(Document().add_paragraph("A Professional Corporation")._p)
    lt = _read_doc(doc)
    assert lt.firm_line is not None and lt.block(lt.firm_line).text == FIRM
    assert _texts(lt, lt.firm_more) == ["A Professional Corporation"]
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]
    block = letter_profile.measure(doc, lt)["signature.block"][0][0]
    assert block == "Very truly yours,\n{firm}\n{firm}\n{blank x3}\n{name}\nAttorney at Law"


def test_the_signature_gap_counts_paragraphs_not_body_children() -> None:
    doc = build(LetterSpec(tail=False))
    sdt = parse_xml(f"<w:sdt {nsdecls('w')}><w:sdtContent><w:p/><w:p/></w:sdtContent></w:sdt>")
    _para(doc, FIRM)._p.addnext(sdt)
    lt = _read_doc(doc)
    assert letter_profile.measure(doc, lt)["signature.gap_lines"][0][0] == 5


def test_wrapped_delivery_words_are_all_delivery() -> None:
    doc = build()
    p = _para(doc, "VIA EMAIL ONLY")
    p.text = "VIA FACSIMILE AND"
    p._p.addnext(Document().add_paragraph("U.S. MAIL")._p)
    lt = _read_doc(doc)
    assert _texts(lt, lt.delivery) == ["VIA FACSIMILE AND", "U.S. MAIL"]
    assert "U.S. MAIL" not in _texts(lt, lt.addressee)


def test_regarding_label_is_read_as_the_re() -> None:
    doc = build()
    _para(doc, "Re:\tSample v. Invented").runs[0].text = "Regarding:\tSample v. Invented"
    lt = _read_doc(doc)
    assert lt.re and lt.re_line() is not None
    assert all(not t.startswith("Regarding") for t in _texts(lt, lt.addressee))
    assert letter_profile.measure(doc, lt)["re.label"][0][0] == "Regarding:"


def test_file_number_lines_above_re_are_not_addressee() -> None:
    doc = build()
    _before(doc, "Re:\tSample v. Invented", "Your Insured:\tInvented Person", "Claim No.:\tSAMPLE")
    lt = _read_doc(doc)
    assert not any(t.startswith(("Your Insured", "Claim No.")) for t in _texts(lt, lt.addressee))
    assert [t.split(":")[0] for t in _texts(lt, lt.re)[:3]] == ["Your Insured", "Claim No.", "Re"]
    seen = letter_profile.measure(doc, lt)
    assert seen["re.form"][0][0] == "label+tab"
    assert str(seen["re.fields.counsel"][0][0]).startswith("Your Insured | Claim No.")


def test_an_attention_line_over_the_re_stays_addressee() -> None:
    doc = build()
    _before(doc, "Re:\tSample v. Invented", "Attn: Claims Desk")
    lt = _read_doc(doc)
    assert "Attn: Claims Desk" in _texts(lt, lt.addressee)


@pytest.mark.parametrize("above", ["VIA EMAIL ONLY", "CONFIDENTIAL SETTLEMENT COMMUNICATION"])
def test_lines_above_the_date_under_a_header_letterhead_are_not_letterhead(above: str) -> None:
    doc = build(LetterSpec(head="header", delivery=False))
    _before(doc, "December 3, 2026", above)
    lt = _read_doc(doc)
    assert above not in _texts(lt, lt.letterhead)
    assert above in _texts(lt, lt.delivery + lt.legend)
    _one_part_each(lt)
    plain = build(LetterSpec(head="header", delivery=False))
    assert lh_mod.print_of(lh_mod.find(doc)) == lh_mod.print_of(lh_mod.find(plain))


def test_delivery_words_above_a_paragraph_letterhead_are_not_letterhead() -> None:
    doc = build(LetterSpec(head="paras", delivery=False))
    _before(doc, "December 3, 2026", "VIA EMAIL ONLY")
    lt = _read_doc(doc)
    assert _texts(lt, lt.letterhead) == [FIRM, STREET]
    assert _texts(lt, lt.delivery) == ["VIA EMAIL ONLY"]
    plain = build(LetterSpec(head="paras", delivery=False))
    assert lh_mod.print_of(lh_mod.find(doc)) == lh_mod.print_of(lh_mod.find(plain))


def test_a_starter_derived_letter_is_refused_by_the_learner(tmp_path: Path) -> None:
    doc = build()
    doc.core_properties.keywords = STARTER_MARKER
    path = tmp_path / "starter.docx"
    doc.save(str(path))
    with pytest.raises(learn.LearnError, match="#1 starter_derived"):
        learn.learn_letters([path], identity=NOT_AUTHORED)


def test_one_unread_letter_does_not_stop_the_corpus(tmp_path: Path) -> None:
    for k in range(5):
        build().save(str(tmp_path / f"ok{k}.docx"))
    build(LetterSpec(closing="Until then")).save(str(tmp_path / "unread.docx"))
    prof = learn.learn_letters(sorted(tmp_path.glob("*.docx")), identity=NOT_AUTHORED)
    assert prof.documents == 5
    assert prof.unread == {"no_closing": 1}


# --- real-letter run: no salutation, a long trailing block, varying facts, no letterhead ----


def _transmittal() -> Any:
    """A letter whose body follows the re, with no salutation."""
    doc = build()
    sal = _para(doc, "Dear Counsel:")
    sal._p.getparent().remove(sal._p)
    return doc


def test_a_letter_with_no_salutation_is_read_and_its_form_recorded() -> None:
    doc = _transmittal()
    lt = _read_doc(doc)
    assert lt.salutation is None
    assert _texts(lt, lt.body)[0].startswith("We write about")
    assert all(not t.startswith("Claim No.") for t in _texts(lt, lt.body))
    assert "Pat Example, Esq." in _texts(lt, lt.addressee)
    _one_part_each(lt)
    seen = letter_profile.measure(doc, lt)
    assert seen["salutation.form"][0][0] == forms.NO_SALUTATION
    assert seen["salutation.punct"][0][0] == "none"


def test_no_salutation_and_no_re_reads_the_body_after_the_addressee() -> None:
    doc = build(LetterSpec(re="none"))
    sal = _para(doc, "Dear Counsel:")
    sal._p.getparent().remove(sal._p)
    lt = _read_doc(doc)
    assert _texts(lt, lt.addressee) == list(COUNSEL)
    assert _texts(lt, lt.body)[0].startswith("We write about")


@pytest.mark.parametrize("sal", ["To Whom It May Concern", "Dear Counsel", "Ladies and Gentlemen"])
def test_a_salutation_without_a_stop_is_read(sal: str) -> None:
    lt = _read_doc(build(LetterSpec(salutation=sal)))
    assert lt.salutation is not None and lt.block(lt.salutation).text == sal


def test_a_letter_with_nothing_after_its_head_has_no_salutation_to_read() -> None:
    doc = _transmittal()
    for text in (
        "We write about the invented matter named above.",
        "Please let us know a convenient time to talk about it.",
    ):
        p = _para(doc, text)
        p._p.getparent().remove(p._p)
    got = letter.read(letter.blocks_of(doc))
    assert isinstance(got, letter.Unread) and got.code == "no_salutation"


_TRAILING = (
    "This letter is sent for settlement purposes only and is not an admission of any kind.",
    *(f"Note line {n} about the invented file." for n in range(14)),
)


def test_a_long_trailing_block_after_the_signer_is_not_the_signer() -> None:
    doc = build(LetterSpec(tail=False))
    at = _para(doc, "Attorney at Law")._p
    for line in reversed(("", "", *_TRAILING)):
        at.addnext(Document().add_paragraph(line)._p)
    lt = _read_doc(doc)
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]
    assert lt.cosigners == []
    assert len(lt.trailer) == len(_TRAILING)
    _one_part_each(lt)
    block = str(letter_profile.measure(doc, lt)["signature.block"][0][0])
    assert block.endswith("{name}\nAttorney at Law")


def test_trailing_lines_straight_under_the_title_stop_the_signer_block() -> None:
    doc = build(LetterSpec(tail=False))
    at = _para(doc, "Attorney at Law")._p
    for line in reversed(_TRAILING):
        at.addnext(Document().add_paragraph(line)._p)
    lt = _read_doc(doc)
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]
    assert len(lt.trailer) == len(_TRAILING)


def test_lines_after_the_cc_that_are_no_tail_trail() -> None:
    doc = build()
    cc = _para(doc, "cc:\tTest Client (via email)")._p
    for line in reversed(("", "", *_TRAILING)):
        cc.addnext(Document().add_paragraph(line)._p)
    lt = _read_doc(doc)
    assert len(lt.cc) == 1
    assert len(lt.trailer) == len(_TRAILING)
    assert _texts(lt, lt.signer) == ["Alex Sample", "Attorney at Law"]


def test_facts_that_vary_within_one_template_stay_counted_variants(tmp_path: Path) -> None:
    for k in range(4):
        doc = build(LetterSpec(delivery=k % 2 == 0, closing=("Very truly yours,", "Sincerely,")[k % 2]))
        if k % 2:
            lh_mod.set_margins(doc, lh_mod.Margins(720, 1440, 1080, 1440))
            _para(doc, "December 3, 2026").alignment = 2
        doc.save(str(tmp_path / f"{k}.docx"))
    prof = learn.learn_letters(sorted(tmp_path.glob("*.docx")), identity=NOT_AUTHORED)
    assert len(prof.templates) == 1
    t = prof.templates[0]
    assert isinstance(t, letter_profile.LetterTemplate)
    for name in ("margin.top_in", "margin.bottom_in", "date.align", "delivery.present", "closing.words"):
        assert len(t.variants(name)) == 2, name
        assert sorted(t.counts[name].values()) == [2, 2], name


def test_a_letter_on_stationery_with_no_letterhead_is_read_and_learned(tmp_path: Path) -> None:
    for k in range(2):
        build(LetterSpec(head="none")).save(str(tmp_path / f"{k}.docx"))
    prof = learn.learn_letters(sorted(tmp_path.glob("*.docx")), identity=NOT_AUTHORED)
    assert prof.documents == 2 and prof.unread == {}
    assert prof.templates[0].variants("letterhead.place") == ["none"]


def test_a_variant_keeps_its_letter_count_most_letters_first(tmp_path: Path) -> None:
    build(LetterSpec(salutation="Dear Pat,")).save(str(tmp_path / "a.docx"))
    for k in range(9):
        build(LetterSpec(salutation="Dear Counsel:")).save(str(tmp_path / f"c{k}.docx"))
    prof = learn.learn_letters(sorted(tmp_path.glob("*.docx")), identity=NOT_AUTHORED)
    t = prof.templates[0]
    assert isinstance(t, letter_profile.LetterTemplate)
    assert t.variants("salutation.punct") == [":", ","]
    assert list(t.counts["salutation.punct"].items()) == [(":", 9), (",", 1)]
    saved = json.loads(json.dumps(prof.to_json()))["templates"][0]
    assert saved["counts"]["salutation.form"] == {"Dear Counsel:": 9, "Dear {first},": 1}


def test_on_a_tie_variants_keep_the_order_first_seen(tmp_path: Path) -> None:
    for k, sal in enumerate(("Dear Pat,", "Dear Counsel:")):
        build(LetterSpec(salutation=sal)).save(str(tmp_path / f"{k}.docx"))
    prof = learn.learn_letters(sorted(tmp_path.glob("*.docx")), identity=NOT_AUTHORED)
    assert prof.templates[0].variants("salutation.punct") == [",", ":"]


SENTINELS = (
    "Zorbleck",  # addressee name
    "Quandary Lane",  # address
    "Fizzwit v. Plonk",  # re
    "Xylograph",  # body
    "Mornington Crumb",  # signer
    "Vortigan",  # cc recipient
    "Glimmerstone",  # letterhead firm name
    "letter-secret-name",  # file name
)


def _sentinel_letter(path: Path) -> None:
    doc = build(LetterSpec(head="paras"))
    for p in doc.paragraphs:
        for r in p.runs:
            r.text = (
                r.text.replace("Pat Example", "Pat Zorbleck")
                .replace("200 Sample Road", "200 Quandary Lane")
                .replace("Sample v. Invented", "Fizzwit v. Plonk")
                .replace("invented matter", "Xylograph matter")
                .replace("Alex Sample", "Mornington Crumb")
                .replace("Test Client", "Vortigan Client")
                .replace(FIRM, "GLIMMERSTONE LAW GROUP LLP")
            )
    doc.save(str(path))


def test_no_letter_words_reach_the_saved_profile_or_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = tmp_path / "in"
    d.mkdir()
    for k in range(3):
        _sentinel_letter(d / f"letter-secret-name-{k}.docx")
    out = tmp_path / "p.json"
    assert learn.main([str(d), "--type", "letter", "--out", str(out)]) == 0
    assert learn.main([str(d), "--type", "letter", "--report"]) == 0
    saved = out.read_text().lower() + capsys.readouterr().out.lower()
    leaked = [s for s in SENTINELS if s.lower() in saved]
    assert not leaked, leaked
    # every string value in the profile is from a closed vocabulary or a sha / number
    prof = json.loads(out.read_text())
    for t in prof["templates"]:
        for name, v in t["values"].items():
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, str) and name not in ("letterhead.print", "font.family", "closing.words"):
                    assert len(x) <= 24, (name, x)


def test_not_learned_names_no_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    build(LetterSpec(closing="Until then")).save(str(tmp_path / "Zorbleck demand.docx"))
    assert learn.main([str(tmp_path), "--type", "letter", "--out", str(tmp_path / "x.json")]) == 1
    out = capsys.readouterr().out
    assert "Zorbleck" not in out
    assert "#1 no_closing" in out


def test_the_report_names_an_unread_letter_by_position_and_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build().save(str(tmp_path / "A.docx"))
    build(LetterSpec(closing="Until then")).save(str(tmp_path / "Zorbleck.docx"))
    assert learn.main([str(tmp_path), "--type", "letter", "--report"]) == 0
    out = capsys.readouterr().out
    assert "unread letter #2: no_closing" in out
    assert "Zorbleck" not in out
