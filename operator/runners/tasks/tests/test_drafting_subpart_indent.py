"""The firm's lettered-subpart indent in form interrogatory responses (plan
2026-12-01, "The design", B, first bullet; Example 3; Named risk 2).

Written BEFORE the feature, as its answer key: the builder makes these pass.
The firm stated (one of the two rules promised for the first of December) that
lettered subparts, "(a)", "(b)", "(c)", sit indented. One new layout key in the
three ``LAYOUT_KEYS`` lists carries it; the form-response body goes through the
kind's own Word renderer (``render.render`` -> ``house.house_for`` ->
``smokeball_connector.docx_format``), so the key reaches the file there.

A firm whose layout does not hold the key gets today's document, byte for byte.
Only lettered subparts move: a numbered "(1)" line, and a "(1)" line nested
under a lettered subpart (two deep), keep today's paragraph properties.

Every value here is invented.
"""

from __future__ import annotations

import copy
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
from drafting_testkit import firm_data
from tasks.drafting import firm, format_check, render

#: The new layout key (format.layout.discovery_response.<KEY>), in inches.
#: THE BUILDER MAY RENAME IT: change only this line.
KEY = "subpart_indent_in"
INCHES = 0.5
TWIPS = int(INCHES * 1440)
CLS = "discovery_response"
_LETTERED = re.compile(r"^\([a-g]\)\s")
_NUMBERED = re.compile(r"^\(\d+\)\s")


def _fmt(layout_for: str | None) -> dict[str, Any]:
    """The firm's format block; ``layout_for`` names the class whose layout holds the key."""
    f = copy.deepcopy(firm_data()["format"])
    if layout_for is not None:
        f["layout"][layout_for] = {**f["layout"][layout_for], KEY: INCHES}
    return f


#: A form-response body (6.4, three providers, four lettered subparts each), then
#: a numbered line and a line nested under a lettered subpart, as an attorney's
#: added text can carry.
BODY = """
**FORM INTERROGATORY NO. 6.4:**

Did you receive any consultation or examination (except from expert witnesses covered by Code of Civil Procedure sections 2034.210–2034.310) or treatment from a HEALTH CARE PROVIDER for any injury you attribute to the INCIDENT? If so, for each HEALTH CARE PROVIDER state:

(a) the name, ADDRESS, and telephone number;

(b) the type of consultation, examination, or treatment provided;

(c) the dates you received consultation, examination, or treatment; and

(d) the charges to date.

**RESPONSE TO FORM INTERROGATORY NO. 6.4:**

Provider 1

(a) value 1a

(b) value 1b

(c) value 1c

(d) value 1d

Provider 2

(a) value 2a

(b) value 2b

(c) Test sentence: not known after a diligent search.

(d) value 2d

Provider 3

(a) value 3a

(b) value 3b

(c) value 3c

(d) value 3d

(e) a further lettered line

(1) a nested numbered line under it

(2) another
"""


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
    path, _ = render.render(BODY, CLS, tmp_path / f"{name}.docx", fmt)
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
