"""The letter reader, the letterhead module and the letter learner, on
invented .docx letters built here (``letter_testkit``)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from letter_testkit import FIRM, LetterSpec, build, save

from jobs.drafting import paper_profiles
from jobs.drafting.paper import learn, letter, letter_profile, letterhead as lh_mod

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
        (LetterSpec(salutation="Counsel"), "no_salutation"),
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


def test_learner_stops_on_the_first_unread_letter(tmp_path: Path) -> None:
    d = _corpus(tmp_path, [LetterSpec(), LetterSpec(closing="Until then")])
    with pytest.raises(learn.LearnError, match="code=no_closing"):
        learn.learn_letters(sorted(d.glob("*.docx")))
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
