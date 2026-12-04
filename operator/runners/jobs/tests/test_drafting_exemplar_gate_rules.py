"""The exemplar gate asks the render's own rule, on every attempt (review of
the no-starter gate, 2026-12-03; ``jobs/drafting/exemplar_gate.py``).

A file the render would refuse is refused before anything is paid: SMD's
starter pinned or accepted under the firm's name, an accepted file with no kept
copy or of a contract the job cannot read, a ledger that cannot be read. The
gate is asked again on a resume, a job past its manifest from an earlier
release is never reported at it, and a form set's revision asks it before its
paid call. ``library_pick.refusal`` is the one rule both ask.

Every name, number and sentence is invented.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest

import library_testkit as lt
from drafting_testkit import ScriptedClient, make_inputs, own_file_bytes, seat_with, standard_docs
from jobs.drafting import exemplar_gate, library_pick
from jobs.drafting import run as run_mod
from jobs.drafting.forms import revise_hook
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.run import DraftingRun
from operator_connector_sdk.library import PROTOTYPES, MemoryLibrary
from smokeball_connector.letterhead import is_starter_derived
from test_drafting_exemplar_gate import CLS, REASON, _env, _fake, _run, _styles_file, opened, spec  # noqa: F401 - pytest fixtures used by name in the tests below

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


def test_a_draft_delivered_on_the_firms_file_and_pinned_is_the_firms_file(tmp_path, opened):
    """A document delivered on the firm's own file, then pinned as the firm's
    (as a firm's mediation-brief pin once was), lets the next job through.
    FALSIFIER: every later job stops, no_firm_exemplar, 'SMD's starter'."""
    from jobs.demand import deliver

    r, v, _seat, _client = _run(tmp_path / "one", own_files=True)
    assert v.outcome == "delivered", v.reason
    filed = [f for f in deliver.out_dir(r.data).glob("*.docx") if not f.name.endswith("attorney notes.docx")][0]
    pin = tmp_path / "pin.docx"
    pin.write_bytes(filed.read_bytes())
    run = _fake(tmp_path, CLS)
    run.firm.styles_base = lambda _c: (pin, {"name": "accepted as delivered"})
    exemplar_gate.require(run, None)


def test_smds_page_names_the_next_step_for_both_codes():
    """``job_notes.DRAFTING_NEXT``: the starter pin is named, and an unusable
    firm file has its own line."""
    from jobs import job_notes

    assert "starter" in job_notes.DRAFTING_NEXT[REASON]
    line = job_notes.DRAFTING_NEXT.get("firm_base_unfit", "")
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


def test_a_real_job_on_a_pinned_starter_copy_stops_before_any_spend(tmp_path, monkeypatch, opened):
    import drafting_testkit as kit

    monkeypatch.setattr(kit, "own_file_bytes", starter_bytes)  # every class pinned on SMD's starter
    _r, v, _seat, client = _run(tmp_path, own_files=True)
    assert v.stage == "exemplar" and v.reason.startswith(f"{REASON}: base: "), (v.stage, v.reason)
    assert client.calls == [] and v.dollars == 0 and opened == []


# ---- 2/3. an accepted file the render cannot use: refused at the gate ---------------------------


@pytest.mark.parametrize("how", ["copy_missing", "prototypes"])
def test_an_accepted_entry_the_render_cannot_use_stops_before_spend(spec, tmp_path, monkeypatch, opened, how):
    """FALSIFIER: a gate that asks only whether the ledger names an entry pays
    for the pull, the transcription and the digest, then stops at render."""
    lib = MemoryLibrary()
    if how == "copy_missing":
        lt.install(spec, lt.entry(lib, "acc-1", CLS, _styles_file("ACCEPTED EXAMPLE LAW")), copies=False)
    else:
        lt.install(spec, lt.entry(lib, "acc-1", CLS, _styles_file("ACCEPTED EXAMPLE LAW"), contract=PROTOTYPES))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    _r, v, _seat, client = _run(tmp_path, own_files=False)
    assert v.outcome == "failed" and v.reason.startswith("firm_base_unfit: "), (v.stage, v.reason)
    assert v.stage == "exemplar" and client.calls == [] and v.dollars == 0, (v.stage, len(client.calls))


def test_a_pinned_class_with_an_unreadable_ledger_stops_before_spend(spec, tmp_path, opened):
    """FALSIFIER: a gate satisfied by the pin passes, and the render then
    refuses the job for the ledger (``cannot_look``) after the spend."""
    lt.install(spec, lt.entry(MemoryLibrary(), "acc-x", "memo", b"x"))
    (spec / "library" / "accepted.json").write_text("{}")  # no longer the manifest's digest: unusable
    _r, v, _seat, client = _run(tmp_path, own_files=True)
    assert v.outcome == "failed" and v.reason.startswith("firm_base_unfit: ") and "cannot_look" in v.reason
    assert v.stage == "exemplar" and client.calls == [] and v.dollars == 0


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


def test_a_resume_after_the_pin_is_withdrawn_stops_at_the_gate_not_after_spend(tmp_path, monkeypatch, opened):
    """FALSIFIER: a gate recorded once as done is skipped on the resume, and
    the render refuses after the transcription and the digest are paid."""
    real = run_mod.pull.run
    monkeypatch.setattr(run_mod.pull, "run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("pull down")))
    r, v, _seat, _client = _run(tmp_path, own_files=True)
    assert v.stage == "pull", (v.stage, v.reason)
    monkeypatch.setattr(run_mod.pull, "run", real)
    make_inputs(tmp_path / "inputs", own_files=False)  # SMD withdraws the pin

    def attempt() -> tuple[Any, ScriptedClient]:
        client = ScriptedClient()
        again = DraftingRun(
            r.job.job_dir,
            inputs_dir=str(tmp_path / "inputs"),
            pricing=str(tmp_path / "pricing.json"),
            seat_factory=lambda: seat_with(standard_docs()),
            client=client,
            log=lambda _m: None,
            readback_pause=0.0,
        )
        return again.run(), client

    # Nothing after the gate was done: "nothing was started" is true.
    v2, client = attempt()
    assert v2.reason.startswith(f"{REASON}: base: ") and v2.reason.endswith(exemplar_gate.BEFORE_SPEND), v2.reason
    assert v2.stage == "exemplar" and client.calls == [], (v2.stage, len(client.calls))
    # A stage after the gate is done (paid for on an earlier attempt): every
    # later attempt says so, not only the first after it (the gate's own failed
    # row sets the job's stage back to "exemplar").
    st = json.loads((r.data / "state.json").read_text())
    st["transcribe"] = {"status": "done"}
    (r.data / "state.json").write_text(json.dumps(st))
    for _ in range(2):
        v3, client = attempt()
        assert v3.reason.endswith(exemplar_gate.ON_RESUME), v3.reason
        assert v3.stage == "exemplar" and client.calls == [], (v3.stage, len(client.calls))


# ---- 5. a job past its manifest from the release before the gate --------------------------------


def test_a_job_past_its_manifest_with_no_exemplar_row_is_at_file(tmp_path, opened):
    """FALSIFIER: ``_current`` lists ``exemplar`` first, so an in-flight job
    written before the gate existed reports itself at a stage it passed."""
    r, v, _seat, _client = _run(tmp_path, own_files=True)
    assert v.outcome == "delivered"
    p = r.data / "state.json"
    st = json.loads(p.read_text())
    st.pop("exemplar")
    p.write_text(json.dumps(st))
    assert r._current() == "file"
    st = {k: st[k] for k in ("facts", "destination")}  # stopped before the gate: still at it
    p.write_text(json.dumps(st))
    assert r._current() == "exemplar"


# ---- 6. a form set's revision asks the gate before its paid call --------------------------------


def _form_revision(tmp_path: Path, monkeypatch: Any, *, pinned: bool) -> tuple[Any, list[str]]:
    run = _fake(tmp_path, "discovery_response")
    if pinned:
        pin = tmp_path / "own.docx"
        pin.write_bytes(own_file_bytes())
        run.firm.styles_base = lambda _c: (pin, {"name": ""})
    did: list[str] = []
    done: set[str] = set()

    def stage(name: str, fn: Any) -> None:
        if name not in done:
            fn()
            done.add(name)

    run._is_done = lambda s: s in done
    run._stage = stage
    run._destination = lambda: did.append("destination")
    run._close_request = lambda: did.append("close")
    monkeypatch.setattr(revise_hook, "_revise", lambda _r, _rec: (did.append("paid"), _halt())[1])
    return run, did


def _halt() -> None:
    raise RuntimeError("past the paid call")


def test_a_form_set_revision_with_no_firm_file_stops_before_its_paid_call(tmp_path, monkeypatch):
    """FALSIFIER: the walk pays for the revise call, then the render's
    ``pick_base`` stops it with ``nothing was started``, which is untrue."""
    run, did = _form_revision(tmp_path, monkeypatch, pinned=False)
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: .*{exemplar_gate.BEFORE_SPEND}$"):
        revise_hook.walk(run, {"label": "Responses"})
    assert did == ["destination"]


def test_a_form_set_revision_with_the_firms_file_reaches_its_paid_call(tmp_path, monkeypatch):
    run, did = _form_revision(tmp_path, monkeypatch, pinned=True)
    with pytest.raises(RuntimeError, match="past the paid call"):
        revise_hook.walk(run, {"label": "Responses"})
    assert did == ["destination", "close", "paid"]


def test_the_render_stop_never_says_nothing_was_started(tmp_path):
    """At render the matter was read and paid for: the stop's words say what is true."""
    with pytest.raises(DraftingFailed) as got:
        library_pick.pick_base(_fake(tmp_path, "discovery_response"))
    assert str(got.value).endswith(library_pick.AT_RENDER) and "nothing was started" not in str(got.value)
