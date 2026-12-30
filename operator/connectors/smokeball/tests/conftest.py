"""Suite-wide: the write read-back (readback.py) polls with real pauses of up
to 13 s between reads. No test here is testing the clock, so every test runs
the poll without sleeping; a test that wants to count the pauses patches
``readback.SLEEP`` itself."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from smokeball_connector import draft_sources, logic_in_code, memo_confirm, readback

# operator/pytest.ini runs --import-mode=importlib, which puts no test dir on
# sys.path; the shared fake document store (fake_files.py) is imported by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def _outcome_rows_stay_in_the_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every filing, stage, resolve and keying call writes an outcome row
    (outcome_ledger.py) under ``$SMD_POST_JOURNAL_DIR``; a test's rows land in
    its own directory, never in the seat's default path."""
    monkeypatch.setenv("SMD_POST_JOURNAL_DIR", str(tmp_path / "post-journal"))


@pytest.fixture(scope="session")
def _a_seats_settings(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("seat") / "customer.yaml"
    path.write_text(
        "customer_id: example-seat\n"
        "personas:\n"
        "  - {slug: operator, status: active, entitlements: {exposure: {internal_write: autonomous}}}\n"
    )
    return path


@pytest.fixture(autouse=True)
def _on_a_seat_whose_limit_allows_saves(
    _a_seats_settings: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shape every live seat has: one active persona whose saves run. In the reader's own defaults, so a test that
    names a settings file of its own still does; what a seat's limit refuses is in test_seat_limit_writes.py."""
    try:
        from operator_connector_sdk import seat_limit
    except ImportError:  # the goldens job lays these tests over the merge base, whose saves ask no limit
        return

    monkeypatch.setattr(seat_limit, "SETTINGS", str(_a_seats_settings))
    monkeypatch.setattr(seat_limit, "STORE", str(tmp_path / "no-change.db"))


@pytest.fixture
def logic_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every ``logic_in_code`` switch at ``enforce``. Absent, a seat observes, so
    a test of what a check refuses asks for this."""
    monkeypatch.setattr(logic_in_code, "load_switch", lambda key, path=None: logic_in_code.Switch(key, "enforce"))


@pytest.fixture
def on_the_library_matter(monkeypatch: pytest.MonkeyPatch) -> None:
    """For a test of a classless template's render, gates or filing, not of
    where it may be filed: the call's matter is the firm's Document Library
    matter (``library.classless_matter_refusal`` passes). The tests of the
    refusal off it are in test_library_resolution.py."""
    from smokeball_connector import library

    monkeypatch.setattr(library, "classless_matter_refusal", lambda *_a, **_k: None)


@pytest.fixture
def drafts_in_a_firm_memo(monkeypatch: pytest.MonkeyPatch) -> None:
    """For a test of the draft tool's gates and filing, not of which file it is
    made in: a call that names no ``document_class`` is made a ``memo``, and the
    firm's Document Library gives a firm memo file by name. A draft with no
    class, or no firm file, is refused (``library_pick.NOT_MADE``); the tests of
    that are in test_library_resolution.py and test_library_pick.py."""
    import inspect
    import io

    import docx

    from smokeball_connector import library_pick, server

    doc = docx.Document()
    doc.sections[0].header.paragraphs[0].text = "EXAMPLE LAW"
    buf = io.BytesIO()
    doc.save(buf)
    firm = buf.getvalue()

    def by_name(_factory, _cfg, _kind, report):
        report.template_used = {"name": "Template - Memo.docx", "fileId": "tpl-memo", "sha256": ""}
        return firm

    monkeypatch.setattr(library_pick, "_by_name", by_name)
    real = server.render_docx_draft
    sig = inspect.signature(real)

    def as_memo(*args, **kwargs):
        bound = sig.bind(*args, **kwargs)
        bound.arguments["document_class"] = bound.arguments.get("document_class") or "memo"
        return real(*bound.args, **bound.kwargs)

    monkeypatch.setattr(server, "render_docx_draft", as_memo)


@pytest.fixture(autouse=True)
def _readback_never_sleeps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(readback, "SLEEP", lambda _seconds: None)
    # The memo read-back (memo_confirm.py) waits its own vendor-lag window.
    monkeypatch.setattr(memo_confirm, "SLEEP", lambda _seconds: None)
    # The render's in-memory record of what it read (draft_sources.py) is per
    # process; no test inherits another test's readings.
    draft_sources.forget()


@pytest.fixture(autouse=True)
def _no_paper_remembered_from_another_test() -> None:
    """The papers this process filed (paper_on_file.py) are remembered per process."""
    try:
        from smokeball_connector import paper_on_file
    except ImportError:  # the goldens job lays these tests over the merge base
        return
    paper_on_file.forget()
