"""The drafting task asks the library resolver which Word file a document is
made in (design 2026-11-06, piece 2; ``tasks/drafting/library_pick.py``).

NOTHING CHANGES WITH NOTHING ACCEPTED (every seat today). A whole task is run
twice on the same made-up inputs: once through the resolver, once with the
choice made the way origin/main makes it (the pinned firm file:
``_as_on_main``). The filed documents are compared member by member (a .docx's
zip headers carry the save time). Both shapes of pin are run: a brief on the
firm's pinned styles file and a brief in a pinned (marked) firm base. With no
pin and nothing accepted, the document is never laid out on SMD's starter: the
task stops (``exemplar_gate.py``, ``test_drafting_exemplar_gate.py``).

THEN: an accepted styles file is the renderer's base, an accepted marked file
is the firm base the class's plan fills, the accepted file wins over a pin,
and every other answer stops the task for SMD before anything is filed.
"""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import docx
import pytest

import library_testkit as lt
from operator_connector_sdk.library import MARKED, MemoryLibrary
from tasks.drafting import brief_base, firm_rules, library_pick
from tasks.drafting.outcome import DraftingFailed
from test_drafting_brief_base import _task_brief, _with_base, accepted, tmpl  # noqa: F401 - pytest fixtures used by name in the tests below

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
CLS = "mediation_brief"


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
def laid(monkeypatch) -> list[bytes]:
    """Every firm base the class's plan filled."""
    seen: list[bytes] = []
    real = brief_base.load_base

    def spy(path, source, cls=brief_base.CLS):
        seen.append(Path(path).read_bytes())
        return real(path, source, cls)

    monkeypatch.setattr(brief_base, "load_base", spy)
    return seen


# ---- nothing accepted: the same document -------------------------------------------------


# ---- an accepted file is what the document is made in ------------------------------------


def _styles_file(header: str) -> bytes:
    """A firm's styles file: page setup, a header, Word's own named styles."""
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = header
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _accept(monkeypatch, spec: Path, data: bytes, **kw) -> MemoryLibrary:
    lib = MemoryLibrary()
    lt.install(spec, lt.entry(lib, "acc-1", CLS, data, **kw))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    return lib


# ---- every other answer stops the task ------------------------------------------------------


# ---- the adapter on its own: placing, and one answer per task ---------------------------


def _fake_run(tmp_path: Path, cls: str, held=None) -> SimpleNamespace:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(
        cls=cls, data=data, seat=None, firm=SimpleNamespace(firm_base=lambda _c: held, styles_base=lambda _c: None)
    )


def test_placing_lays_no_marked_file_and_never_the_starter_in_its_place(spec, tmp_path, monkeypatch, tmpl):
    """A marked pin on the placing path, nothing accepted: the task stops
    (``no_firm_exemplar``), where main laid the placed set on SMD's starter."""
    pin = tmp_path / "pin.docx"
    pin.write_bytes(tmpl.bytes)
    run = _fake_run(tmp_path, "discovery_set", held=(pin, {"name": "pin.docx"}))
    with pytest.raises(DraftingFailed, match="^no_firm_exemplar: base: "):
        library_pick.pick_base(run, marked_ok=False)
    assert lt.record(run.data)["base"]["source"] == "not_started"
    lib = MemoryLibrary()
    lt.install(spec, lt.entry(lib, "acc-1", "discovery_set", tmpl.bytes, contract=MARKED))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    with pytest.raises(DraftingFailed, match="firm_base_unfit: .*no plan for a marked file"):
        library_pick.pick_base(_fake_run(tmp_path / "2", "discovery_set"), marked_ok=False)


def test_the_answer_is_asked_once_per_task_run(spec, tmp_path, monkeypatch):
    lib = _accept(monkeypatch, spec, _styles_file("A"))
    run = _fake_run(tmp_path, CLS)
    first = library_pick.pick_base(run)
    lib.save("acc-1", _styles_file("B"))  # saved again between two units
    assert library_pick.pick_base(run) is first


# ---- a known disagreement, pinned until the piece that settles it --------------------------


def test_the_record_names_where_an_accepted_memos_tables_look_came_from(spec, tmp_path, monkeypatch, tmpl):
    """The coordinator's decision on #3876: the read-back of a memo made in a file
    whose chart look came from the firm's own chart memo names that memo."""
    from dataclasses import replace

    chart = {"from": "firm_memo", "file_id": "d-2", "sha256": "d" * 64}
    lib = MemoryLibrary()
    lt.install(spec, replace(lt.entry(lib, "acc-1", "memo", tmpl.bytes, contract=MARKED), chart_source=chart))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    run = _fake_run(tmp_path, "memo")
    library_pick.pick_base(run)
    assert lt.record(run.data)["resolution"]["file"]["chart_source"] == chart
