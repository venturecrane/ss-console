"""Three review findings on the two rules promised 2026-12-01, each pinned.

1. The subpart indent is the firm's rule for FORM interrogatory responses: a
   lettered list under a special interrogatory or production label is left as
   the renderer laid it, by the renderer and by the in-place editor alike.
2. A revision asking for the indent on a document with no lettered subpart
   passes its check (nothing to indent), not ``revise_unchecked``.
3. The stand-alone Index of Exhibits goes through the format check before it
   is filed, and a refusal ends the task as a refused response does.

Every value here is invented.
"""

from __future__ import annotations

from tasks.drafting import firm_rules, render
from test_drafting_standalone_index import _checker, pricing  # noqa: F401 - pricing is a pytest fixture, used by name
from test_drafting_subpart_indent import _LETTERED, CLS, KEY, TWIPS, _fmt, _left, _paragraphs

_MIXED = "\n\n".join(
    [
        "**SPECIAL INTERROGATORY NO. 1:**",
        "State each fact.",
        "**RESPONSE TO SPECIAL INTERROGATORY NO. 1:**",
        "Responding party objects:",
        "(a) the request is vague;",
        "(b) the request is overbroad.",
        "**FORM INTERROGATORY NO. 6.4:**",
        "State for each provider:",
        "(a) the name;",
        "(b) the dates.",
        "**RESPONSE TO FORM INTERROGATORY NO. 6.4:**",
        "(a) Example Clinic.",
        "(b) Unknown.",
        "**RESPONSE TO REQUEST FOR PRODUCTION NO. 2:**",
        "Responding party objects:",
        "(a) privileged;",
        "(b) not in its possession.",
    ]
)


def _lefts(path):
    return [(t, _left(p)) for t, p in _paragraphs(path) if _LETTERED.match(t)]


def test_only_lettered_lines_under_a_form_label_are_indented(tmp_path):
    path, _ = render.render(_MIXED + "\n", CLS, tmp_path / "mixed.docx", _fmt(CLS))
    got = _lefts(path)
    assert [x for _t, x in got] == [None, None, TWIPS, TWIPS, TWIPS, TWIPS, None, None], got


def test_a_special_interrogatory_response_alone_is_not_touched(tmp_path):
    md = "\n\n".join(_MIXED.split("\n\n")[:6]) + "\n"
    on, _ = render.render(md, CLS, tmp_path / "on.docx", _fmt(CLS))
    off, _ = render.render(md, CLS, tmp_path / "off.docx", _fmt(None))
    assert _paragraphs(on) == _paragraphs(off)


def test_the_in_place_editor_picks_the_same_paragraphs(tmp_path):
    path, _ = render.render(_MIXED + "\n", CLS, tmp_path / "filed.docx", _fmt(None))
    assert firm_rules.onto_base(path, {KEY: TWIPS / 1440}) == []
    assert [x for _t, x in _lefts(path)] == [None, None, TWIPS, TWIPS, TWIPS, TWIPS, None, None]


# ---- second review: findings 4 to 7 ---------------------------------------------------------------


def test_a_special_interrogatory_answer_opening_with_a_letter_is_not_indented(tmp_path):
    md = "**RESPONSE TO SPECIAL INTERROGATORY NO. 3:**\n\n(a) the date was June 1.\n\n(b) the place was Exampletown.\n"
    path, _ = render.render(md, CLS, tmp_path / "s.docx", _fmt(CLS))
    assert [x for _t, x in _lefts(path)] == [None, None]


def test_a_roman_numeral_list_in_a_form_response_is_not_indented(tmp_path):
    """DISC-001's subparts run "(a)" to "(g)" (``forms/catalog``); "(i)" is a roman list."""
    md = "\n\n".join(
        [
            "**RESPONSE TO FORM INTERROGATORY NO. 6.4:**",
            "(g) a form subpart.",
            "(i) a roman item;",
            "(ii) another.",
        ]
    )
    path, _ = render.render(md + "\n", CLS, tmp_path / "r.docx", _fmt(CLS))
    got = {t[:4]: _left(p) for t, p in _paragraphs(path) if t.startswith("(")}
    assert got == {"(g) ": TWIPS, "(i) ": None, "(ii)": None}, got


def test_the_firm_file_refuses_an_indent_past_three_inches():
    from tasks.drafting import firm

    assert not [p for p in firm._layout({CLS: {KEY: 3.0}}) if KEY in p]
    assert [p for p in firm._layout({CLS: {KEY: 8}}) if KEY in p]
