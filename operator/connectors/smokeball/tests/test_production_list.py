"""The router's production list, on its real call path (no suite-wide class
fixture): ``render_docx_draft(..., listed_folder_id=..., document_class=
"production_list")``, as matter-inbox-router rule 16 files it.

A production list is SMD's working document, not a firm form: the firm's own
list file from its Document Library when it has one, else a plain list on a
blank Word document, with no letterhead and nothing of SMD's starter. It is the
one kind that is not refused for want of a firm file (``library_pick.PLAIN_KINDS``).
"""

from __future__ import annotations

import io

import httpx
from docx import Document

from smokeball_connector import library, server
from smokeball_connector.library import CUSTOMER_YAML_ENV
from smokeball_connector.letterhead import headers_empty
from smokeball_connector.library_pick import NOT_MADE, PLAIN_NOTE, is_starter

from .test_library_resolution import _authored, _handler, _mock_client, _put_bytes, _stub_record_check
from .test_render_docx_draft import _FOLDER, _HELD, _LIST, _setup
from .test_render_document import make_firm_template

NAME = "Supplemental Production List"


def _route(**kw):
    """The router's call: held-out names, the listed folder, the list's class."""
    return server.render_docx_draft(
        "m-104",
        NAME,
        _LIST,
        held_out_file_names=list(_HELD),
        listed_folder_id=_FOLDER,
        document_class="production_list",
        **kw,
    )


def _library_listed(monkeypatch, tmp_path) -> list[httpx.Request]:
    """The list's real path, with the firm's library matter found and listed:
    it holds no list file. The folder count stays stubbed by ``_setup``."""
    from .test_render_docx_draft import _tree_handler

    _authored(tmp_path, monkeypatch)
    captured = _setup(monkeypatch)
    tree = _tree_handler(captured)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/matters":
            captured.append(request)
            return httpx.Response(200, json={"value": [{"id": "m-ops", "number": "2026-OPS-001"}]})
        return tree(request)

    monkeypatch.setattr(server, "_get_client", lambda: _mock_client(handler))
    return captured


def test_a_library_not_set_up_or_not_found_refuses_never_a_plain_list(monkeypatch, tmp_path) -> None:
    """A plain list only once the firm's library was found and listed: with its
    location not authored, or its matter not found, the firm may have a list
    file nobody looked at. FALSIFIER: either files a plain list."""
    monkeypatch.setenv(CUSTOMER_YAML_ENV, str(tmp_path / "absent.yaml"))
    captured = _setup(monkeypatch)
    out = _route()
    assert out["fileId"] is None and out["refusals"] == [NOT_MADE]

    _authored(tmp_path, monkeypatch)  # authored, but the tree handler's /matters lists no library matter
    out = _route()
    assert out["fileId"] is None and out["refusals"] == [NOT_MADE]
    assert not [r for r in captured if r.method == "PUT"]


def test_with_no_firm_list_file_the_list_is_a_plain_list_and_is_filed(monkeypatch, tmp_path) -> None:
    """FALSIFIER: the no-starter rule refuses it ("Not made here"), or it is laid
    out on SMD's starter with its letterhead."""
    captured = _library_listed(monkeypatch, tmp_path)

    out = _route()

    assert out["refusals"] == [], out.get("refusals")
    assert out["fileId"] == "file-77" and out["fileName"] == f"{NAME}.docx"
    assert out["libraryResolution"]["base"]["source"] == "plain_working_document"
    assert any(PLAIN_NOTE in n for n in out["formatApplied"]["notes"])
    filed = _put_bytes(captured)
    assert not is_starter(filed)
    doc = Document(io.BytesIO(filed))
    assert headers_empty(doc), "a plain list carries no letterhead"
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Harbor Clinic billing" in text and "Neighbor Witness Statement" not in text


def test_the_firms_own_list_file_is_used_when_it_has_one(monkeypatch, tmp_path) -> None:
    _authored(tmp_path, monkeypatch)
    firm = make_firm_template(header_text="EXAMPLE LAW, LLP")
    listing = [{"id": "tpl-pl", "name": "Template - Production List.docx", "folderId": "f-lib"}]
    captured: list[httpx.Request] = []
    monkeypatch.setattr(
        server, "_get_client", lambda: _mock_client(_handler(captured, template=firm, listing_files=listing))
    )
    _stub_record_check(monkeypatch)

    out = server.render_docx_draft("m-1", NAME, _LIST, document_class="production_list")

    assert out["refusals"] == []
    assert out["libraryResolution"]["base"]["source"] == "library_file_by_name"
    assert out["formatApplied"]["templateUsed"]["name"] == "Template - Production List.docx"
    doc = Document(io.BytesIO(_put_bytes(captured)))
    assert doc.sections[0].header.paragraphs[0].text.startswith("EXAMPLE LAW, LLP")


def test_a_lookup_that_failed_is_refused_never_a_plain_list(monkeypatch, tmp_path) -> None:
    """The firm may have a list file the lookup could not reach: a plain list
    then would stand in for the firm's own, so nothing is made."""
    _authored(tmp_path, monkeypatch)
    captured: list[httpx.Request] = []
    monkeypatch.setattr(server, "_get_client", lambda: _mock_client(_handler(captured)))
    monkeypatch.setattr(
        library, "resolve_template", lambda *_a, **_k: library.NotResolved("listing timed out", transient=True)
    )
    _stub_record_check(monkeypatch)

    out = server.render_docx_draft("m-1", NAME, _LIST, document_class="production_list")

    assert out["fileId"] is None and out["refusals"] == [NOT_MADE]
    assert not [r for r in captured if r.method == "PUT"]


def test_every_other_kind_with_no_firm_file_is_still_refused(monkeypatch, tmp_path) -> None:
    """The plain list is the production list's alone."""
    monkeypatch.setenv(CUSTOMER_YAML_ENV, str(tmp_path / "absent.yaml"))
    captured: list[httpx.Request] = []
    monkeypatch.setattr(server, "_get_client", lambda: _mock_client(_handler(captured)))
    _stub_record_check(monkeypatch)

    for kind in ("separate_statement", "motion_package", "minors_compromise", "trial_binder", "settlement_statement"):
        out = server.render_docx_draft("m-1", "Draft", "Body.", document_class=kind)
        assert out["refusals"] == [NOT_MADE], kind
    assert not [r for r in captured if r.method == "PUT"]
