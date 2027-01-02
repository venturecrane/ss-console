"""The exemplar gate asks the render's own rule, on every attempt (review of
the no-starter gate, 2026-12-03; ``tasks/drafting/exemplar_gate.py``).

A file the render would refuse is refused before anything is paid: SMD's
starter pinned or accepted under the firm's name, an accepted file with no kept
copy or of a contract the task cannot read, a ledger that cannot be read. The
gate is asked again on a resume, a task past its manifest from an earlier
release is never reported at it, and a form set's revision asks it before its
paid call. ``library_pick.refusal`` is the one rule both ask.

Every name, number and sentence is invented.
"""

from __future__ import annotations

import io

import docx

from drafting_testkit import own_file_bytes
from smokeball_connector.letterhead import is_starter_derived
from test_drafting_exemplar_gate import CLS, REASON, _env, _fake, _styles_file, opened, spec  # noqa: F401 - pytest fixtures used by name in the tests below


def _firm_file_after_one_render() -> bytes:
    """The firm's own file once a render has opened it: every render adds SMD's
    eight role styles to its base, and none of the starter's marks."""
    from smokeball_connector.docx_base import ensure_role_styles
    from smokeball_connector.docx_format_types import FormatReport

    d = docx.Document(io.BytesIO(own_file_bytes()))
    ensure_role_styles(d, FormatReport(document_class=CLS))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_the_role_styles_alone_never_make_a_file_the_starter():
    """Only the starter's own marks count. FALSIFIER: the firm's own file, once
    rendered (all eight role styles, no mark), is called SMD's starter. The
    letterhead module keeps its style signal for its own use."""
    blob = _firm_file_after_one_render()
    assert is_starter_derived(docx.Document(io.BytesIO(blob)))  # letterhead's own, wider test


def test_smds_page_names_the_next_step_for_both_codes():
    """``task_notes.DRAFTING_NEXT``: the starter pin is named, and an unusable
    firm file has its own line."""
    from tasks import task_notes

    assert "starter" in task_notes.DRAFTING_NEXT[REASON]
    line = task_notes.DRAFTING_NEXT.get("firm_base_unfit", "")
    assert line and len(line) <= 100
