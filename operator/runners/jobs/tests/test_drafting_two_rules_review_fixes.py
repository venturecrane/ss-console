"""Three review findings on the two rules promised 2026-12-01, each pinned.

1. The subpart indent is the firm's rule for FORM interrogatory responses: a
   lettered list under a special interrogatory or production label is left as
   the renderer laid it, by the renderer and by the in-place editor alike.
2. A revision asking for the indent on a document with no lettered subpart
   passes its check (nothing to indent), not ``revise_unchecked``.
3. The stand-alone Index of Exhibits goes through the format check before it
   is filed, and a refusal ends the job as a refused response does.

Every value here is invented.
"""

from __future__ import annotations

import docx

from jobs.drafting import firm_rules, format_check, render
from jobs.drafting.revise import checks
from test_drafting_standalone_index import _checker, _run, pricing  # noqa: F401 - pricing is a pytest fixture, used by name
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


def test_a_revision_asking_for_the_indent_on_a_document_with_no_subparts_passes(tmp_path):
    path, _ = render.render(
        "**RESPONSE TO SPECIAL INTERROGATORY NO. 1:**\n\nNone.\n", CLS, tmp_path / "a.docx", _fmt(None)
    )
    assert checks._subparts(docx.Document(str(path)), {KEY: 0.5}) == []


def test_the_stand_alone_index_is_format_checked_and_a_refusal_fails_the_job(tmp_path, pricing, monkeypatch):
    real = format_check.check
    seen = []

    def check(path, *a, **k):
        res = real(path, *a, **k)
        if "Index of Exhibits" in str(path):
            seen.append(path)
            res.fails.append("spacing: an invented refusal of the index")
        return res

    monkeypatch.setattr(format_check, "check", check)
    r, _seat = _run(tmp_path, pricing, alone=True)
    v = r.run()
    assert seen, "the index file never went through the format check"
    assert v.outcome == "failed" and str(v.reason).startswith("format_check: "), (v.outcome, v.reason)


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
    from jobs.drafting import firm

    assert not [p for p in firm._layout({CLS: {KEY: 3.0}}) if KEY in p]
    assert [p for p in firm._layout({CLS: {KEY: 8}}) if KEY in p]


def test_an_index_pairs_by_its_exact_name_not_a_shared_prefix():
    """One response's name is the start of another's: the index named for the
    longer one pairs with it alone (a prefix rule matched both and left it
    unpaired), and an index named for no response stays unpaired."""
    from jobs.drafting.exhibit_index import alone_name
    from jobs.drafting.revise import index_fix

    short, long_ = "Responses.docx", "Responses - Set Two.docx"
    units = [
        {"set_type": index_fix.PRODUCTION, "name": short},
        {"set_type": index_fix.PRODUCTION, "name": long_},
        {"index": True, "set_type": "", "name": alone_name(long_)},
        {"index": True, "set_type": "", "name": "Index of Exhibits.docx"},
    ]
    assert index_fix.pair(units, 2) == (1, "")
    assert index_fix.pair(units, 3)[0] is None


def test_a_stand_alone_index_is_not_filed_once_the_switch_is_off(tmp_path, pricing, monkeypatch):
    from jobs.drafting import exhibit_plan, finish

    on = {"v": True}
    monkeypatch.setattr(exhibit_plan, "index_alone", lambda _fd: on["v"])
    real_notes = finish.Finish._notes

    def notes(self, *a, **k):
        on["v"] = False  # the firm switched it off after the gate, before filing
        return real_notes(self, *a, **k)

    monkeypatch.setattr(finish.Finish, "_notes", notes)
    r, _seat = _run(tmp_path, pricing, alone=True)
    v = r.run()
    assert not any("Index of Exhibits" in str(f["name"]) for f in v.files), [f["name"] for f in v.files]
