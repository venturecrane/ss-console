"""The in-place editor applies ``subpart_indent_in`` to a filed file, and only it.

Every key the seat's rule compiler can emit needs an in-place applier
(``test_drafting_firm_rules.test_every_compiled_key_has_an_in_place_applier``);
this one proves the applier moves the lettered subparts and nothing else the
proof would refuse. Every value here is invented.
"""

from __future__ import annotations

from tasks.drafting import firm_rules
from test_drafting_subpart_indent import _LETTERED, CLS, KEY, TWIPS, _fmt, _left, _paragraphs, _render


def test_the_in_place_editor_indents_the_lettered_subparts_and_proves_it(tmp_path):
    path = _render(tmp_path, "filed", _fmt(None))
    before = _paragraphs(path)
    assert firm_rules.onto_base(path, {KEY: TWIPS / 1440}) == []
    after = _paragraphs(path)
    assert [t for t, _p in after] == [t for t, _p in before]
    moved = [t for (t, p1), (_t, p0) in zip(after, before) if p1 != p0]
    assert moved and all(_LETTERED.match(t) for t in moved)
    assert all(_left(p) == TWIPS for t, p in after if _LETTERED.match(t))
    assert CLS == "discovery_response"
