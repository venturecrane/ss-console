"""No drafted document is laid out on SMD's starter Word file (the Captain's
rule, 2026-12-03; ``jobs/drafting/exemplar_gate.py``).

A class runs only on the firm's own file, pinned in its drafting file
(``format.firm_bases``) or accepted in its document library. A class with
neither stops before anything is paid: ``no_firm_exemplar``, failed, SMD's,
resumable, the firm told nothing. Where the file is chosen
(``library_pick.pick_base``) the starter is unreachable: reaching it raises
rather than renders. A revision is made in the filed document and never meets
the gate. A closed tuple in code (``EXEMPLARS_REQUIRED``, empty today) adds
the firm's finished documents to what a listed class needs.

Every name, number and sentence is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import library_testkit as lt
from bin.lib import work_health_drafting as triage
from drafting_testkit import ScriptedClient, make_inputs, make_job, seat_with, standard_docs
from jobs import job_notes
from jobs.demand import deliver
from jobs.drafting import endings, exemplar_gate, firm_rules, library_pick, outcome
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.run import DraftingRun
from jobs_testkit import PRICING
from operator_connector_sdk.library import Attorney, MemoryLibrary

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
CLS = "mediation_brief"
REASON = "no_firm_exemplar"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    spec = tmp_path / "specs"
    spec.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(spec))


@pytest.fixture
def spec(tmp_path) -> Path:
    return tmp_path / "specs"


@pytest.fixture
def opened(monkeypatch) -> list[bytes | None]:
    """Every base the renderer opened (None: SMD's starter)."""
    from smokeball_connector import docx_format

    seen: list[bytes | None] = []
    real = docx_format.render_document

    def spy(md, cls, base, *a, **k):
        seen.append(base)
        return real(md, cls, base, *a, **k)

    monkeypatch.setattr(docx_format, "render_document", spy)
    return seen


def _run(root: Path, *, own_files: bool, cls: str = CLS) -> tuple[DraftingRun, Any, Any, Any]:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pricing.json").write_text(json.dumps(PRICING), encoding="utf-8")
    inputs = make_inputs(root / "inputs", own_files=own_files)
    seat, client = seat_with(standard_docs()), ScriptedClient()
    r = DraftingRun(
        make_job(root / "job", cls=cls),
        inputs_dir=str(inputs),
        pricing=str(root / "pricing.json"),
        seat_factory=lambda: seat,
        client=client,
        log=lambda _m: None,
        readback_pause=0.0,
    )
    return r, r.run(), seat, client


# ---- no file of the firm's: stopped before anything is paid ----------------------------------


@pytest.mark.parametrize("cls", ["mediation_brief", "discovery_set", "memo", "depo_outline"])
def test_a_class_with_no_pinned_and_no_accepted_file_stops_before_any_spend(tmp_path, opened, cls):
    """FALSIFIER: without the gate the job pays for the pull, the transcription
    and the digest and then stops at render (``pick_base`` raises), or, without
    that either, delivers a document laid out on SMD's starter."""
    r, v, seat, client = _run(tmp_path, own_files=False, cls=cls)
    assert v.outcome == "failed", (v.stage, v.reason)
    assert v.reason.startswith(f"{REASON}: base: ") and outcome.REASON.match(v.reason), v.reason
    assert v.stage == "exemplar"
    assert client.calls == [] and v.dollars == 0  # no model call
    assert opened == []  # nothing rendered
    assert not [s for s in seat.sent if str(s["name"]).endswith(".docx")]  # nothing filed
    out = deliver.out_dir(r.data)
    assert not (out.is_dir() and list(out.glob("*.docx")))  # no file written
    st = json.loads((r.data / "state.json").read_text())
    assert "pull" not in st and "transcribe" not in st


def test_the_same_job_resumes_once_the_firms_file_is_pinned(tmp_path, opened):
    """Resumable: the stop records no stage, so the next attempt asks again."""
    r, v, _seat, _client = _run(tmp_path, own_files=False)
    assert v.reason.startswith(f"{REASON}: ")
    make_inputs(tmp_path / "inputs", own_files=True)
    again = DraftingRun(
        r.job.job_dir,
        inputs_dir=str(tmp_path / "inputs"),
        pricing=str(tmp_path / "pricing.json"),
        seat_factory=lambda: seat_with(standard_docs()),
        client=ScriptedClient(),
        log=lambda _m: None,
        readback_pause=0.0,
    )
    v2 = again.run()
    assert v2.outcome == "delivered", (v2.stage, v2.reason)
    assert None not in opened


# ---- the firm's own file: the gate passes ----------------------------------------------------


def test_a_pinned_file_passes_and_the_document_is_laid_out_in_it(tmp_path, opened):
    """FALSIFIER: a gate that ignored pins stops every A&P class. The file is
    the firm's (not SMD's starter, ``is_starter_derived``), it is the one the
    renderer opened, and the filed document carries the firm's own header."""
    import io

    import docx
    from smokeball_connector.letterhead import is_starter_derived

    from drafting_testkit import OWN_FILE_HEADER, own_file_bytes

    own = own_file_bytes()
    assert not is_starter_derived(docx.Document(io.BytesIO(own)))
    r, v, _seat, client = _run(tmp_path, own_files=True)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert client.calls and opened == [own]
    filed = [f for f in deliver.out_dir(r.data).glob("*.docx") if not f.name.endswith("attorney notes.docx")]
    assert len(filed) == 1
    made = docx.Document(str(filed[0]))  # (the render adds SMD's role styles to any base it opens)
    assert OWN_FILE_HEADER in [p.text for p in made.sections[0].header.paragraphs]
    assert json.loads((r.data / "state.json").read_text())["exemplar"]["status"] == "done"


def _styles_file(header: str) -> bytes:
    import io

    import docx

    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = header
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_an_accepted_library_file_passes_with_no_pin(spec, tmp_path, monkeypatch, opened):
    """FALSIFIER: a gate that reads only ``format.firm_bases`` stops a class the
    firm accepted a file for in its library."""
    accepted = _styles_file("ACCEPTED EXAMPLE LAW")
    lib = MemoryLibrary()
    lt.install(spec, lt.entry(lib, "acc-1", CLS, accepted))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    _r, v, _seat, _client = _run(tmp_path, own_files=False)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert opened == [accepted]


def _fake(tmp_path: Path, cls: str = CLS, *, exemplars: tuple[str, ...] = ()) -> SimpleNamespace:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    firm = SimpleNamespace(
        firm_base=lambda _c: None,
        styles_base=lambda _c: None,
        exemplar_paths=lambda _c: [tmp_path / e for e in exemplars],
    )
    return SimpleNamespace(cls=cls, data=data, seat=None, firm=firm)


def test_an_attorneys_own_accepted_file_passes_for_that_attorneys_matter_only(spec, tmp_path, monkeypatch):
    lib = MemoryLibrary()
    lt.install(spec, lt.entry(lib, "acc-1", CLS, _styles_file("ALPHA EXAMPLE LAW"), attorney="a-one"))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    ann = Attorney("a-one", "Alpha Example")
    exemplar_gate.require(_fake(tmp_path), ann)
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: "):
        exemplar_gate.require(_fake(tmp_path), Attorney("a-two", "Beta Example"))
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: "):
        exemplar_gate.require(_fake(tmp_path), None)


def test_an_unreadable_ledger_stops_at_the_gate_with_the_renders_own_code(spec, tmp_path):
    """The render refuses a job whose ledger cannot be read (``firm_base_unfit``),
    pinned file or not; the gate asks the same rule, so it refuses first."""
    lt.install(spec, lt.entry(MemoryLibrary(), "acc-1", CLS, b"x"))
    (spec / "library" / "accepted.json").write_text("{}")
    with pytest.raises(DraftingFailed, match="^firm_base_unfit: .*cannot_look"):
        exemplar_gate.require(_fake(tmp_path), None)


# ---- where the file is chosen, the starter is unreachable ------------------------------------


def test_pick_base_with_no_pin_and_nothing_accepted_raises_rather_than_render(spec, tmp_path):
    """FALSIFIER: main records ``starter`` and returns a DraftBase with neither
    file, which ``render.render`` lays out on ``Document()``."""
    run = _fake(tmp_path, "discovery_response")
    with pytest.raises(DraftingFailed, match=f"^{REASON}: base: "):
        library_pick.pick_base(run)
    assert lt.record(run.data)["base"]["source"] == "not_started"


# ---- a revision never meets the gate ----------------------------------------------------------


def test_a_revision_is_made_in_the_filed_file_and_never_asks_the_gate(tmp_path, monkeypatch):
    """The filed set is the base: a revision with no pin and nothing accepted
    files its new version. FALSIFIER: a revise walk that called the gate stops."""
    import test_drafting_revise as rev
    from jobs.drafting import firm as firm_mod, render

    def refuse(*_a: Any) -> None:
        raise AssertionError("a revision asked the exemplar gate")

    monkeypatch.setattr(exemplar_gate, "require", refuse)
    fmt = firm_mod.load(str(make_inputs(tmp_path / "inputs", own_files=False))).data["format"]
    assert not fmt.get("firm_bases")

    def renderer(md: str, out: Path, layout: dict | None = None) -> Path:
        return render.render(md, CLS, out, json.loads(json.dumps(fmt)))[0]

    rev.test_a_revision_runs_off_the_seat_to_new_versions_on_the_same_ids(tmp_path, renderer)


# ---- the voice list: closed, in code, empty today ----------------------------------------------


def test_no_class_requires_exemplars_today():
    """Four of the firm's five classes pin no finished document yet; listing one
    would stop every request of it. The lead adds classes once they are pinned."""
    assert exemplar_gate.EXEMPLARS_REQUIRED == ()


def test_a_listed_class_with_no_exemplars_stops_with_voice_and_with_them_passes(tmp_path, monkeypatch):
    """FALSIFIER: a gate that never reads the tuple passes the listed class."""
    monkeypatch.setattr(exemplar_gate, "EXEMPLARS_REQUIRED", (CLS,))
    monkeypatch.setattr(library_pick, "stop_if_refused", lambda *_a, **_k: None)  # the base is not the question
    with pytest.raises(DraftingFailed, match=f"^{REASON}: voice: "):
        exemplar_gate.require(_fake(tmp_path), None)
    exemplar_gate.require(_fake(tmp_path, exemplars=("final-one.md",)), None)
    exemplar_gate.require(_fake(tmp_path, "memo"), None)  # an unlisted class needs none


def test_a_listed_class_with_no_exemplars_stops_a_real_job_before_any_spend(tmp_path, monkeypatch):
    monkeypatch.setattr(exemplar_gate, "EXEMPLARS_REQUIRED", (CLS,))
    _r, v, _seat, client = _run(tmp_path, own_files=True)
    assert v.outcome == "failed" and v.reason.startswith(f"{REASON}: voice: "), v.reason
    assert client.calls == [] and v.stage == "exemplar"


# ---- the tables the new code joins ---------------------------------------------------------------


def test_the_reason_is_smds_failed_resumable_and_the_firm_is_told_nothing():
    assert REASON in outcome.REASON_CODES
    e = endings.ending(REASON)
    assert (e.owner, e.ends, e.resumable) == ("smd", ("failed",), True)
    assert endings.FIRM_MESSAGES[e.message] == ""
    assert endings.problems() == []
    assert triage.TRIAGE.get(REASON) == "smd_resume"
    line = job_notes.DRAFTING_NEXT.get(REASON, "")
    assert line and len(line) <= 100


# ---- the seat check: a firm file, class names and counts only ----------------------------------


def test_the_check_prints_each_class_pinned_or_not_with_counts_and_no_value(tmp_path, capsys):
    import yaml

    from drafting_testkit import firm_data, pin_own_files

    data = firm_data()
    pin_own_files(data, tmp_path)
    del data["format"]["firm_bases"]["memo"]
    data["classes"][CLS]["exemplars"] = ["final-one.md", "final-two.md"]
    (tmp_path / "firm.yaml").write_text(yaml.safe_dump(data))
    assert exemplar_gate.main([str(tmp_path / "firm.yaml")]) == 1  # memo has no file of the firm's
    out = capsys.readouterr().out.splitlines()
    assert f"{CLS}: base pinned yes (styles), exemplars 2, passes yes" in out
    assert "memo: base pinned no, exemplars 0, passes no" in out
    assert len(out) == 5 and not [x for x in out if "own-" in x or ".md" in x or "f-own" in x]
    pin_own_files(data, tmp_path)
    (tmp_path / "firm.yaml").write_text(yaml.safe_dump(data))
    assert exemplar_gate.main([str(tmp_path / "firm.yaml")]) == 0
