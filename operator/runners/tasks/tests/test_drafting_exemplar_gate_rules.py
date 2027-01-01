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
from typing import Any

import docx
import pytest

import library_testkit as lt
from drafting_testkit import own_file_bytes
from tasks.drafting import exemplar_gate, library_pick
from tasks.drafting.outcome import DraftingFailed
from operator_connector_sdk.library import MemoryLibrary
from smokeball_connector.letterhead import is_starter_derived
from test_drafting_exemplar_gate import CLS, REASON, _env, _fake, _styles_file, opened, spec  # noqa: F401 - pytest fixtures used by name in the tests below

_STARTER: list[bytes] = []


def starter_bytes() -> bytes:
    """SMD's starter, as ``open_as_base(None)`` saves it: never a drafted document's file."""
    if not _STARTER:
        from smokeball_connector.docx_base import open_as_base
        from smokeball_connector.docx_format_types import FormatReport

        buf = io.BytesIO()
        open_as_base(None, FormatReport(document_class="memo")).save(buf)
        _STARTER.append(buf.getvalue())
    return _STARTER[0]


def test_the_kits_firm_file_is_not_smds_starter():
    """FALSIFIER: a kit whose 'firm file' is ``open_as_base(None)`` proves the gate on the starter."""
    assert not library_pick._starter(own_file_bytes())
    assert library_pick._starter(starter_bytes())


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
    assert not library_pick._starter(blob)


def test_smds_page_names_the_next_step_for_both_codes():
    """``task_notes.DRAFTING_NEXT``: the starter pin is named, and an unusable
    firm file has its own line."""
    from tasks import task_notes

    assert "starter" in task_notes.DRAFTING_NEXT[REASON]
    line = task_notes.DRAFTING_NEXT.get("firm_base_unfit", "")
    assert line and len(line) <= 100


# ---- 1. the starter under the firm's name ------------------------------------------------------


@pytest.mark.parametrize("contract", ["styles", "marked"])
def test_a_pinned_starter_copy_is_refused(tmp_path, contract):
    """FALSIFIER: a gate that asks only whether a file is pinned passes SMD's starter."""
    run = _fake(tmp_path)
    pin = tmp_path / "pin.docx"
    pin.write_bytes(starter_bytes())
    slot = "styles_base" if contract == "styles" else "firm_base"
    setattr(run.firm, slot, lambda _c: (pin, {"name": ""}))
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: .*SMD's starter"):
        exemplar_gate.require(run, None)
    assert lt.record(run.data)["base"]["source"] == "not_started"


def test_an_accepted_starter_copy_is_refused_even_when_the_library_cannot_be_asked(spec, tmp_path, monkeypatch):
    """The kept copy is read first: a starter copy is never the firm's file,
    whatever the library says of it (here: it cannot be opened)."""
    lt.install(spec, lt.entry(MemoryLibrary(), "acc-1", CLS, starter_bytes()))
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: .*SMD's starter"):
        exemplar_gate.require(_fake(tmp_path), None)
    lib = MemoryLibrary()
    lt.install(spec, lt.entry(lib, "acc-1", CLS, starter_bytes()))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: .*SMD's starter"):
        exemplar_gate.require(_fake(tmp_path), None)


# ---- 2/3. an accepted file the render cannot use: refused at the gate ---------------------------


def test_the_gate_and_the_render_ask_one_rule(monkeypatch, tmp_path):
    """Both callers reach ``library_pick.refusal``; FALSIFIER: a second copy of the rule."""
    seen: list[str] = []
    real = library_pick.refusal

    def spy(run: Any, res: Any, **k: Any) -> Any:
        seen.append(k["tail"])
        return real(run, res, **k)

    monkeypatch.setattr(library_pick, "refusal", spy)
    run = _fake(tmp_path)
    with pytest.raises(DraftingFailed):
        exemplar_gate.require(run, None)
    with pytest.raises(DraftingFailed):
        library_pick.pick_base(run)
    assert seen == [exemplar_gate.BEFORE_SPEND, library_pick.AT_RENDER]


# ---- 4. asked again on every attempt -------------------------------------------------------------


# ---- 5. a task past its manifest from the release before the gate --------------------------------


# ---- 6. a form set's revision asks the gate before its paid call --------------------------------


def test_the_render_stop_never_says_nothing_was_started(tmp_path):
    """At render the matter was read and paid for: the stop's words say what is true."""
    with pytest.raises(DraftingFailed) as got:
        library_pick.pick_base(_fake(tmp_path, "discovery_response"))
    assert str(got.value).endswith(library_pick.AT_RENDER) and "nothing was started" not in str(got.value)
