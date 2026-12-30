"""One paper is filed once on a matter (paper_on_file.py).

THE DEFECT (2026-12-29). A batch of emailed receipts: the filing tool uploaded
the same bytes to the same matter every time it was asked. These run the real
``SmokeballClient`` over the fake document store of ``test_file_placement``.
Every name and id is invented.
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from test_file_placement import FOLDER, M, OLD, OTHER, Tenant
from test_letter_tools import DIGITAL, _pdf

from smokeball_connector import letter_pages as lp
from smokeball_connector import letter_tools as lt
from smokeball_connector import outcome_ledger as ol
from smokeball_connector import paper_on_file, post_outcomes, resolution_token, server
from smokeball_connector import vendor_invoice as vi
from smokeball_connector.client import SmokeballClient

PAPER = b"%PDF a receipt for a copy of the file"


class Store(Tenant):
    """The fake tenant, whose listing can fail or lag behind the uploads."""

    fail_listing = lag = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/documents/files"):
            if self.fail_listing:
                return httpx.Response(503, text="boom")
            if self.lag:
                return httpx.Response(200, json={"value": []})
        return super().handle(request)

    def held(self, matter: str = M) -> list[str]:
        return [f["name"] for f in self.files.values() if f["_matter"] == matter]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    s = Store()
    client = SmokeballClient(region="us", environment="staging", client_id="c", client_secret="s", api_key="k")
    client._http = httpx.Client(transport=httpx.MockTransport(s.handle))
    monkeypatch.setattr(server, "_get_client", lambda: client)
    monkeypatch.setattr(server, "fetch_bytes", lambda _c, url: PAPER if url == "spool:p" else url.encode())
    return s


def _file(name: str = "receipt.pdf", matter: str = M, folder: str | None = None, url: str = "spool:p") -> Any:
    return server.file_attachment_to_matter(matter, url, name, folder)


def _is_there(out: dict[str, Any], store: Store, count: int = 1) -> None:
    assert (out["status"], out["uploaded"]) == ("already_on_file", False), out
    assert len(store.held()) == count


def test_the_same_paper_twice_in_one_turn_is_filed_once(store: Store) -> None:
    first = _file()
    assert first["readback"] == "confirmed" and "status" not in first and "duplicateCheck" not in first
    second = _file()
    _is_there(second, store)
    assert second["fileId"] == first["fileId"] and second["fileName"] == "receipt.pdf" and second["folder"] is None
    assert second["message"].startswith("This paper is already on the matter as 'receipt.pdf'")


def test_the_same_paper_twice_while_the_listing_lags_is_filed_once(store: Store) -> None:
    store.lag = True
    _file()
    _is_there(_file("again.pdf"), store)


def test_the_same_paper_asked_for_at_the_same_moment_is_filed_once(store: Store) -> None:
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda i: _file(f"copy {i}.pdf"), range(4)))
    assert len(store.held()) == 1
    assert sorted(r.get("status", "filed") for r in results) == ["already_on_file"] * 3 + ["filed"]


def test_after_a_restart_the_matters_own_listing_still_knows(store: Store) -> None:
    _file()
    paper_on_file.forget()
    _is_there(_file(), store)


def test_a_paper_a_person_filed_under_another_name_is_the_same_paper(store: Store) -> None:
    store.add("file-hand", M, "Scan 0042", ".pdf", PAPER, OLD)
    out = _file("2026-12-29 receipt.pdf")
    _is_there(out, store)
    assert out["fileName"] == "Scan 0042.pdf" and out["folder"] == {"id": OLD, "name": "Correspondence"}


def test_one_size_and_other_bytes_is_another_paper(store: Store) -> None:
    store.add("file-hand", M, "receipt", ".pdf", PAPER[:-1] + b"?")
    assert _file()["readback"] == "confirmed"
    assert len(store.held()) == 2


def test_the_same_paper_on_another_matter_files(store: Store) -> None:
    _file()
    out = _file(matter=OTHER)
    assert out["readback"] == "confirmed" and "status" not in out
    assert store.held() == store.held(OTHER) == ["receipt"]


def test_a_copy_deleted_since_does_not_count(store: Store) -> None:
    store.files[_file()["fileId"]]["isDeleted"] = True
    assert _file()["readback"] == "confirmed"


def test_in_another_folder_nothing_is_uploaded_or_moved_and_the_answer_says_where(store: Store) -> None:
    store.add("file-hand", M, "receipt", ".pdf", PAPER, OLD)
    before = store.writes()
    out = _file(folder=FOLDER)
    _is_there(out, store)
    assert store.writes() == before and out["inFolderAsked"] is False
    assert "in the folder 'Correspondence'. Nothing was uploaded." in out["message"]
    assert "It is not in the folder 'Mediation', which was asked for, and it was not moved." in out["message"]


def test_a_copy_in_the_folder_asked_for_is_the_one_named(store: Store) -> None:
    store.add("file-a", M, "receipt", ".pdf", PAPER, OLD)
    store.add("file-b", M, "receipt", ".pdf", PAPER, FOLDER)
    out = _file(folder=FOLDER)
    assert out["fileId"] == "file-b" and out["inFolderAsked"] is True and "not moved" not in out["message"]


def test_a_listing_that_fails_still_files_and_says_so(store: Store) -> None:
    store.fail_listing = True
    out = _file()
    assert out["readback"] == "confirmed" and "status" not in out
    assert "could not be listed" in out["duplicateCheck"]


def test_a_same_size_file_that_cannot_be_opened_still_files_and_names_it(store: Store) -> None:
    store.add("file-hand", M, "Scan 0042", ".pdf", PAPER)
    store.unreadable.add("file-hand")
    out = _file()
    assert out["readback"] == "confirmed" and "'Scan 0042.pdf'" in out["duplicateCheck"]


def test_only_files_that_could_be_the_paper_are_opened(store: Store) -> None:
    store.add("file-long", M, "Records", ".pdf", PAPER * 3)
    store.add("file-unsized", M, "Ledger", ".pdf", b"other")
    store.files["file-unsized"]["sizeBytes"] = None
    _file()
    opened = [r.url.path for r in store.requests if r.url.path.endswith("/download")]
    assert not any("file-long" in p or "file-unsized" in p for p in opened)


# ---- the other tools that file an emailed paper ----------------------------------


@pytest.mark.usefixtures("logic_enforced")
def test_a_bundles_pages_filed_before_a_restart_are_not_filed_again(
    store: Store, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("SMOKEBALL_EXTRACT_CACHE_DIR", str(tmp_path / "cache"))
    bundle = _pdf([DIGITAL, DIGITAL + " two", DIGITAL])
    sha = hashlib.sha256(bundle).hexdigest()
    monkeypatch.setattr(lt, "fetch_bytes", lambda _c, _u: bundle)

    def file_pages() -> dict[str, Any]:
        for memory in (lp.FILED_PAGES._filed, lp.FILED_DOCS._docs):  # a restart forgets both
            memory.clear()
        paper_on_file.forget()
        token = resolution_token.mint(M, "2026-PI-1", ("client_name", "date_of_loss"))
        return lt.file_attachment_pages_to_matter(M, token, "spool:x", "letter", sha, 2, 3, message_id="msg-1")

    first, second = file_pages(), file_pages()
    assert first["status"] == "filed"
    _is_there(second, store)
    assert second["fileId"] == first["fileId"] and second["created"] is False
    assert lp.FILED_DOCS.lookup(M, first["fileId"]), "a bill found on file can still be keyed"
    placed = post_outcomes.derive("letter", 2, 3, ol.outcomes(sha, "msg-1"))
    assert (placed["placed_on"], placed["issue"]) == ("2026-PI-1", ""), "it counts as filed in the day's record"


def test_an_invoice_already_on_the_matter_is_not_filed_beside_its_expense_again(store: Store) -> None:
    store.add("file-hand", M, "Bill", ".pdf", PAPER, OLD)
    out = vi._file_invoice(server._get_client(), M, "invoice.pdf", PAPER, vi.ExpenseConfig())
    assert out["filed"] and out["fileId"] == "file-hand" and out["proof"]["ok"]
    assert store.writes() == []
