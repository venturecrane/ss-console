"""The letter reader decides a head or foot line by what the firm's letters
agree on first, its label second and its shape last; what none of these
settles leaves the letter out under a named code; no learned form keeps a
person's name. Every name and fact here is invented (``letter_testkit``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from letter_testkit import LetterSpec, build
from smokeball_connector.letterhead import FirmIdentity

from jobs.drafting.paper import learn, letter as L, letter_forms as forms

NOT_AUTHORED = FirmIdentity(authored=False)
HEAD = [
    "December 3, 2026",
    "",
    "Pat Example, Esq.",
    "Example Defense LLP",
    "200 Sample Road",
    "",
    "Re:\tSample v. Invented",
    "",
    "Dear Counsel:",
    "We write.",
    "Thanks again.",
]


def _doc(lines: list[str]) -> Any:
    d = Document()
    for t in lines:
        d.add_paragraph(t)
    return d


def _read(lines: list[str], agreed: Any = None) -> L.Letter:
    lt = L.read(L.blocks_of(_doc(lines)), agreed)
    assert isinstance(lt, L.Letter), lt
    return lt


def _t(lt: L.Letter, ids: list[str]) -> list[str]:
    return [lt.block(i).text for i in ids]


def _save(tmp_path: Path, letters: list[list[str]]) -> list[Path]:
    paths = []
    for k, lines in enumerate(letters):
        p = tmp_path / f"l{k:02d}.docx"
        _doc(lines).save(str(p))
        paths.append(p)
    return paths


# --- R1-R6: the re-review's six shapes ------------------------------------------------------


def test_r1_a_cc_line_to_a_short_name_is_cc_not_initials() -> None:
    lt = _read([*HEAD, "Sincerely,", "", "", "Alex Sample", "", "AS/rt", "cc: Ann", "bcc: File"])
    assert _t(lt, lt.initials) == ["AS/rt"]
    assert _t(lt, lt.cc) == ["cc: Ann", "bcc: File"]


def test_r2_firm_name_then_signer_with_no_gap_reads_firm_then_signer() -> None:
    lt = _read([*HEAD, "Very truly yours,", "INVENTED LAW GROUP LLP", "Alex Sample", "Attorney"])
    assert lt.firm_line is not None and _t(lt, [lt.firm_line]) == ["INVENTED LAW GROUP LLP"]
    assert _t(lt, lt.signer) == ["Alex Sample", "Attorney"]


def test_r3_firm_name_after_a_gap_is_the_firm_line() -> None:
    lt = _read([*HEAD, "Very truly yours,", "", "SMITH & JONES", "", "", "Alex Sample", "Attorney"])
    assert lt.firm_line is not None and _t(lt, [lt.firm_line]) == ["SMITH & JONES"]
    assert _t(lt, lt.signer) == ["Alex Sample", "Attorney"] and lt.cosigners == []


@pytest.mark.parametrize("title", ["Invented Law Group, P.C.", "Invented Partners, Ltd.", "Invented Counsel, P.A."])
def test_r4_a_title_line_ending_on_an_abbreviation_stays_the_signers(title: str) -> None:
    lt = _read([*HEAD, "Very truly yours,", "", "", "Alex Sample", title, "", "AS/rt"])
    assert _t(lt, lt.signer) == ["Alex Sample", title]
    assert lt.trailer == []


def test_r5_no_salutation_body_straight_under_re_is_body() -> None:
    lines = ["December 3, 2026", "", "Pat Example, Esq.", "Example Defense LLP", "", "Re:\tSample v. Invented"]
    lines += ["We write about the invented matter.", "", "Please call.", "Sincerely,", "", "", "Alex Sample"]
    lt = _read(lines)
    assert _t(lt, lt.re) == ["Re: Sample v. Invented"]
    assert _t(lt, lt.body)[0] == "We write about the invented matter."


_PLAIN = ["December 3, 2026", "", "Pat Example, Esq.", "Example Defense LLP", "", "Dear Counsel:", "We write."]
_PLAIN += ["Sincerely,", "", "", "Alex Sample"]


def test_r6_a_legend_with_no_letterhead_is_not_a_letterhead_and_does_not_split(tmp_path: Path) -> None:
    lt = _read(["CONFIDENTIAL SETTLEMENT COMMUNICATION", "", *_PLAIN])
    assert lt.letterhead == [] and _t(lt, lt.legend) == ["CONFIDENTIAL SETTLEMENT COMMUNICATION"]
    paths = _save(tmp_path, [_PLAIN, _PLAIN, ["CONFIDENTIAL SETTLEMENT COMMUNICATION", "", *_PLAIN]])
    prof = learn.learn_letters(paths, identity=NOT_AUTHORED)
    assert len(prof.templates) == 1 and prof.documents == 3


# --- agreement across the firm's letters decides what shape cannot --------------------------


def test_a_line_only_some_letters_carry_over_the_date_is_a_legend(tmp_path: Path) -> None:
    top = ["INVENTED LAW GROUP LLP", "100 Example Avenue"]
    letters = [[*top, *_PLAIN] for _ in range(3)] + [["FOR YOUR REVIEW", *top, *_PLAIN]]
    agreed = L.agree([L.blocks_of(_doc(x)) for x in letters])
    lt = _read(letters[-1], agreed)
    assert _t(lt, lt.letterhead) == top and _t(lt, lt.legend) == ["FOR YOUR REVIEW"]
    prof = learn.learn_letters(_save(tmp_path, letters), identity=NOT_AUTHORED)
    assert len(prof.templates) == 1 and prof.documents == 4
    assert prof.templates[0].variants("letterhead.place") == ["body_paragraphs"]


def test_a_capitals_line_over_a_separate_name_line_is_the_firm() -> None:
    lt = _read([*HEAD, "Very truly yours,", "SMITH JONES", "Alex Sample", "Partner"])
    assert _t(lt, [lt.firm_line or ""]) == ["SMITH JONES"] and _t(lt, lt.signer) == ["Alex Sample", "Partner"]


@pytest.mark.parametrize("title", ["Partner", "Attorney", "Senior Associate", "Managing Partner"])
def test_a_capitals_name_over_a_short_title_is_the_signer_even_when_repeated(tmp_path: Path, title: str) -> None:
    """A solo firm's signer in capitals straight under the closing, no space,
    over a short title: the signer, though every letter repeats it."""
    lines = [*HEAD, "Very truly yours,", "ALEX SAMPLE", title]
    lt = _read(lines)
    assert lt.firm_line is None and _t(lt, lt.signer) == ["ALEX SAMPLE", title]
    prof = learn.learn_letters(_save(tmp_path, [lines, lines, lines]), identity=NOT_AUTHORED)
    assert prof.documents == 3 and prof.unread == {}
    t = prof.templates[0]
    assert list(t.signatures) == [forms.signer_key("ALEX SAMPLE")]
    assert t.variants("closing.firm_line") == [False]


def test_two_capitals_signers_stacked_are_two_signers_not_a_firm_line() -> None:
    lt = _read([*HEAD, "Very truly yours,", "", "", "ALEX SAMPLE", "Partner", "", "JORDAN EXAMPLE", "Associate"])
    assert lt.firm_line is None
    assert _t(lt, lt.signer) == ["ALEX SAMPLE", "Partner"]
    assert [_t(lt, c) for c in lt.cosigners] == [["JORDAN EXAMPLE", "Associate"]]


@pytest.mark.parametrize("title", ["Trial Litigator", "Litigation Chair", "Department Chairman"])
def test_a_capitals_name_over_a_litigation_or_chair_title_is_the_signer(title: str) -> None:
    lt = _read([*HEAD, "Very truly yours,", "ALEX SAMPLE", title])
    assert lt.firm_line is None and _t(lt, lt.signer) == ["ALEX SAMPLE", title]


def test_a_capitals_firm_over_a_name_with_esq_stays_the_firm() -> None:
    lt = _read([*HEAD, "Very truly yours,", "SMITH JONES", "Alex Sample, Esq.", "Partner"])
    assert _t(lt, [lt.firm_line or ""]) == ["SMITH JONES"] and _t(lt, lt.signer)[0] == "Alex Sample, Esq."


def test_lawyers_is_a_firm_word() -> None:
    lt = _read([*HEAD, "Very truly yours,", "Invented Trial Lawyers", "Alex Sample", "Partner"])
    assert _t(lt, [lt.firm_line or ""]) == ["Invented Trial Lawyers"] and _t(lt, lt.signer)[0] == "Alex Sample"


def test_a_note_under_the_signer_is_trailer_not_a_title() -> None:
    lt = _read([*HEAD, "Sincerely,", "", "", "Alex Sample", "Attorney", "Dictated but not read"])
    assert _t(lt, lt.signer) == ["Alex Sample", "Attorney"] and _t(lt, lt.trailer) == ["Dictated but not read"]


def test_a_transmittal_without_salutation_is_learned_with_the_rest(tmp_path: Path) -> None:
    """The first review's F8: one salutation-less letter among five; all six are read."""
    paths = []
    for k in range(5):
        build().save(str(tmp_path / f"ok{k}.docx"))
    doc = build()
    sal = next(p for p in doc.paragraphs if p.text == "Dear Counsel:")
    sal._p.getparent().remove(sal._p)
    doc.save(str(tmp_path / "transmittal.docx"))
    paths = sorted(tmp_path.glob("*.docx"))
    prof = learn.learn_letters(paths, identity=NOT_AUTHORED)
    assert prof.documents == 6 and prof.unread == {}


# --- no learned form keeps a person's name --------------------------------------------------

_PEOPLE = ("Alex Sample", "Bea Other", "Casey Invented", "Drew Madeup", "Pat Example", "Sam Adjuster")


def _person_letters() -> list[LetterSpec]:
    specs = []
    for k, signer in enumerate(_PEOPLE[:4]):
        to = _PEOPLE[4 + k % 2]
        specs.append(
            LetterSpec(
                signer=signer,
                titles=("Attorney at Law", f"Direct: (602) 555-01{k:02d}"),
                addressee=(f"{to}, Esq.", "Example Defense LLP", "200 Sample Road"),
                salutation=f"Dear {to.split()[0]}," if k % 2 else f"Hello {to.split()[0]},",
                delivery_words=f"VIA EMAIL TO {to.upper()}" if k == 3 else "VIA EMAIL ONLY",
            )
        )
    return specs


def test_no_learned_form_holds_a_name_from_the_letters(tmp_path: Path) -> None:
    paths = []
    for k, spec in enumerate(_person_letters() * 2):
        p = tmp_path / f"p{k:02d}.docx"
        build(spec).save(str(p))
        paths.append(p)
    prof = learn.learn_letters(paths, identity=NOT_AUTHORED)
    saved = json.dumps(prof.to_json()).lower()
    names = [*_PEOPLE, "Test Client"]
    held = [n for n in names if n.lower() in saved or n.split()[1].lower() in saved]
    assert held == [], held
    assert prof.documents >= len(paths) // 2


def test_a_letter_that_would_keep_a_name_is_left_out_as_name_in_form(tmp_path: Path) -> None:
    """Two signers stacked with no space between them: the second's name would
    be kept as the first's title line. The firm's other letters show it is a
    person's name, so that letter is left out, never learned with the name."""
    specs = [LetterSpec(signer="Alex Sample"), LetterSpec(signer="Bea Other"), LetterSpec(signer="Bea Other")]
    specs.append(LetterSpec(signer="Alex Sample", titles=("Bea Other",)))
    paths = []
    for k, spec in enumerate(specs):
        p = tmp_path / f"n{k}.docx"
        build(spec).save(str(p))
        paths.append(p)
    prof = learn.learn_letters(paths, identity=NOT_AUTHORED)
    assert prof.unread == {"name_in_form": 1} and prof.documents == 3
    assert "bea other" not in json.dumps(prof.to_json()).lower()


@pytest.mark.parametrize(
    ("text", "names", "held"),
    [
        ("{name}\nBea Other", {"bea other"}, True),
        ("VIA EMAIL TO PAT EXAMPLE", {"pat example"}, True),
        ("Attorney at Law", {"pat example"}, False),
        ("Dear {first},", {"pat example"}, False),
    ],
)
def test_holds_name_matches_whole_names_only(text: str, names: set[str], held: bool) -> None:
    assert forms.holds_name([text], names) is held
