"""The firm's lettered-subpart indent in form interrogatory responses (plan
2026-12-01, "The design", B, first bullet; Example 3; Named risk 2).

Written BEFORE the feature, as its answer key: the builder makes these pass.
The firm stated (one of the two rules promised for the first of December) that
lettered subparts, "(a)", "(b)", "(c)", sit indented. One new layout key in the
three ``LAYOUT_KEYS`` lists carries it; the form-response body goes through the
lane's own Word renderer (``render.render`` -> ``house.house_for`` ->
``smokeball_connector.docx_format``), so the key reaches the file there.

A firm whose layout does not hold the key gets today's document, byte for byte.
Only lettered subparts move: a numbered "(1)" line, and a "(1)" line nested
under a lettered subpart (two deep), keep today's paragraph properties.

Every value here is invented.
"""

from __future__ import annotations

import copy
import importlib.util
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest

from drafting_testkit import firm_data
from jobs.drafting import firm, format_check, render
from jobs.drafting.forms import render_body
from jobs.drafting.revise import checklist
from test_forms_render_checks import POLICY, _six_four

#: The new layout key (format.layout.discovery_response.<KEY>), in inches.
#: THE BUILDER MAY RENAME IT: change only this line.
KEY = "subpart_indent_in"
INCHES = 0.5
TWIPS = int(INCHES * 1440)
CLS = "discovery_response"
_LETTERED = re.compile(r"^\([a-g]\)\s")
_NUMBERED = re.compile(r"^\(\d+\)\s")

_OVERLAY = Path(__file__).resolve().parents[3] / "hermes-smd-overlay" / "shared" / "layout_rules.py"


def _overlay() -> Any:
    spec = importlib.util.spec_from_file_location("overlay_layout_rules_indent", _OVERLAY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fmt(layout_for: str | None) -> dict[str, Any]:
    """The firm's format block; ``layout_for`` names the class whose layout holds the key."""
    f = copy.deepcopy(firm_data()["format"])
    if layout_for is not None:
        f["layout"][layout_for] = {**f["layout"][layout_for], KEY: INCHES}
    return f


def _body() -> str:
    """A real form-response body (6.4, three providers, four lettered subparts
    each) laid out by the lane's own code, then a numbered line and a line
    nested under a lettered subpart, as an attorney's added text can carry."""
    md = render_body.to_markdown(render_body.render(["6.4"], _six_four(), POLICY))
    return md + "\n(e) a further lettered line\n\n(1) a nested numbered line under it\n\n(2) another\n"


def _paragraphs(path: Path) -> list[tuple[str, str]]:
    """(text, pPr XML) of every body paragraph, in order."""
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    out = []
    for m in re.finditer(r"<w:p[ >].*?</w:p>", xml, re.S):
        text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", m.group(0)))
        ppr = re.search(r"<w:pPr>.*?</w:pPr>", m.group(0), re.S)
        out.append((text, ppr.group(0) if ppr else ""))
    return out


def _render(tmp_path: Path, name: str, fmt: dict[str, Any]) -> Path:
    path, _ = render.render(_body(), CLS, tmp_path / f"{name}.docx", fmt)
    return path


def _left(ppr: str) -> int | None:
    m = re.search(r'<w:ind\b[^>]*\bw:(?:left|start)="(\d+)"', ppr)
    return int(m.group(1)) if m else None


# ---- Example 3: the firm's layout holds the key ------------------------------------------------


def test_lettered_subparts_are_indented_when_the_firms_layout_holds_the_key(tmp_path):
    """Example 3. FALSIFIER today: the firm file refuses the key, and a renderer
    that ignores it leaves every subpart at today's indent."""
    paras = _paragraphs(_render(tmp_path, "on", _fmt(CLS)))
    lettered = [(t, p) for t, p in paras if _LETTERED.match(t)]
    assert len(lettered) >= 4 * 3 + 4 + 1  # restated (a)-(d), three providers' (a)-(d), the (e) line
    assert all(_left(p) == TWIPS for _t, p in lettered), [(t[:20], _left(p)) for t, p in lettered]


def test_only_lettered_subparts_move_and_every_other_paragraph_is_as_today(tmp_path):
    """Named risk 2: numbered lines, and a numbered line nested two deep under a
    lettered subpart, keep today's paragraph properties; so do the labels, the
    stem, the provider names. FALSIFIER: indent every "(" line, or indent the
    nested line twice."""
    on = _paragraphs(_render(tmp_path, "on", _fmt(CLS)))
    off = _paragraphs(_render(tmp_path, "off", _fmt(None)))
    assert [t for t, _p in on] == [t for t, _p in off]  # the words never change
    moved = [t for (t, p_on), (_t, p_off) in zip(on, off) if p_on != p_off]
    assert moved and all(_LETTERED.match(t) for t in moved), moved
    numbered = [(t, p) for t, p in on if _NUMBERED.match(t)]
    assert len(numbered) == 2 and all(_left(p) != TWIPS for _t, p in numbered)


def test_the_indented_document_passes_the_firms_format_check(tmp_path):
    """The read-back check builds the same house style the renderer used, so a
    firm with the key is never failed ``format_check`` by its own indent. Passes
    today (the key does nothing yet); it must stay green once it does."""
    base = format_check.check(_render(tmp_path, "off", _fmt(None)), CLS, _fmt(None), "", None)
    fmt = _fmt(CLS)
    res = format_check.check(_render(tmp_path, "on", fmt), CLS, fmt, "", None)
    assert res.fails == base.fails, res.fails  # the indent adds no failure of its own


# ---- Named risk 6's twin: a firm without the key gets today's bytes ------------------------------


def test_without_the_key_the_document_xml_is_byte_identical(tmp_path):
    """A firm with no key (every firm but the one that stated the rule) gets the
    document it gets today. Today's output is computed here, by the same renderer
    with the key held by ANOTHER class's layout (so the key cannot leak across
    classes); both must equal a render with no key anywhere.
    FALSIFIER: a default indent, or the key read from any class but this one."""
    none = zipfile.ZipFile(_render(tmp_path, "none", _fmt(None))).read("word/document.xml")
    other = zipfile.ZipFile(_render(tmp_path, "other", _fmt("discovery_set"))).read("word/document.xml")
    assert none == other
    off = _paragraphs(_render(tmp_path, "again", _fmt(None)))
    assert all(_left(p) is None for t, p in off if _LETTERED.match(t)), "today a subpart carries no left indent"


# ---- the three key lists, the validators, the home --------------------------------------------


def test_the_firm_file_accepts_the_key_and_refuses_an_out_of_range_value():
    """drafting-firm.yaml's ``format.layout.<class>`` (``firm_format.LAYOUT_KEYS``)."""
    assert KEY in firm.LAYOUT_KEYS
    lay = {CLS: {KEY: INCHES}}
    assert not [p for p in firm._layout(lay) if KEY in p], firm._layout(lay)
    for bad in (-0.5, "half", True):
        assert [p for p in firm._layout({CLS: {KEY: bad}}) if KEY in p], bad


def test_the_revise_checklist_accepts_the_key_and_refuses_an_out_of_range_value():
    """A change request's formatting item (``revise/checklist.LAYOUT_KEYS``)."""
    assert KEY in checklist.LAYOUT_KEYS
    assert checklist._layout_problems({KEY: INCHES}) == []
    for bad in (-1.0, 99.0, "half", True):
        assert checklist._layout_problems({KEY: bad}), bad


def test_the_overlays_copy_of_the_keys_holds_it_with_the_same_bounds():
    """Parity: the seat's rule compiler (overlay ``shared/layout_rules.py``) and
    the lane hold one key set (``test_drafting_firm_rules.py`` holds the whole set)."""
    lr = _overlay()
    assert KEY in lr.LAYOUT_KEYS and lr.LAYOUT_KEYS[KEY] == checklist.LAYOUT_KEYS[KEY]
    for value in (INCHES, -1.0, 99.0, "half", True):
        assert bool(lr.problems(KEY, value)) == bool(checklist._layout_problems({KEY: value})), value


def test_the_key_has_a_home():
    """ADR 0083 amendment 2026-11-10: every layout key names where it belongs."""
    assert firm.FORMAT_KEY_HOME.get(f"format.layout.{KEY}") in ("template", "firm_yaml")


@pytest.mark.parametrize("value", [0.25, 1.0])
def test_the_indent_is_the_firms_number_not_a_constant(tmp_path, value):
    """The renderer reads the firm's value: a different number, a different indent."""
    f = copy.deepcopy(firm_data()["format"])
    f["layout"][CLS] = {**f["layout"][CLS], KEY: value}
    paras = _paragraphs(_render(tmp_path, f"v{value}", f))
    assert {_left(p) for t, p in paras if _LETTERED.match(t)} == {int(value * 1440)}
