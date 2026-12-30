"""One paper is filed once on a matter (paper_on_file.py).

THE DEFECT (2026-12-29). A batch of emailed receipts: the filing tool uploaded
the same bytes to the same matter every time it was asked. These run the real
``SmokeballClient`` over the fake document store of ``test_file_placement``.
Every name and id is invented.
"""

from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
import test_layout_tools as neg
import test_medicals_tools as med
from test_file_placement import FOLDER, M, OLD, OTHER, Tenant
from test_letter_tools import DIGITAL, _pdf

from smokeball_connector import draft_budget, layout_tools, medicals_tools
from smokeball_connector import letter_pages as lp
from smokeball_connector import letter_tools as lt
from smokeball_connector import outcome_ledger as ol
from smokeball_connector import paper_on_file, post_outcomes, readback, resolution_token, server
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


class Clock:
    """The machine's clock, on which a sleep or a slow answer takes no time."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.passed, real = 0.0, time.monotonic
        monkeypatch.setattr(time, "monotonic", lambda: real() + self.passed)
        monkeypatch.setattr(time, "sleep", self.sleep)

    def sleep(self, seconds: float) -> None:
        self.passed += seconds


class Slow(Store):
    """A tenant that rate-limits the listing, or takes its time over each
    download, and notes what was left of any deadline when an upload began."""

    clock: Clock
    retry_after = 0
    each_download = 0.0

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path.endswith("/documents/files"):
            self.at_upload = (self.clock.passed, draft_budget.remaining())
        if self.retry_after and request.method == "GET" and "/documents/f" in path:
            self.requests.append(request)
            return httpx.Response(429, headers={"Retry-After": str(self.retry_after)})
        if path.endswith("/download"):
            self.clock.sleep(self.each_download)
        return super().handle(request)


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch) -> Slow:
    s = Slow()
    s.clock = Clock(monkeypatch)
    client = SmokeballClient(region="us", environment="staging", client_id="c", client_secret="s", api_key="k")
    client._http = httpx.Client(transport=httpx.MockTransport(s.handle))
    monkeypatch.setattr(server, "_get_client", lambda: client)
    monkeypatch.setattr(server, "fetch_bytes", lambda _c, _url: PAPER)
    return s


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


# ---- the look is short, and the upload keeps its own time -------------------------


@pytest.mark.parametrize("retry_after", [30, 7])
def test_a_rate_limited_listing_never_uses_up_the_call(slow: Slow, retry_after: int) -> None:
    """A long pause is refused at once; short ones add up and are stopped."""
    slow.retry_after = retry_after
    looked = paper_on_file.look(server._get_client(), M, PAPER, "receipt.pdf")
    assert looked.found is None and "could not be ruled out" in looked.unfinished
    assert slow.clock.passed <= paper_on_file.LOOK_SECONDS and draft_budget.remaining() is None


def test_many_files_of_one_size_are_compared_only_while_there_is_time(slow: Slow) -> None:
    for i in range(40):
        slow.add(f"file-{i:02d}", M, f"Scan {i:02d}", ".pdf", PAPER[:-2] + f"{i:02d}".encode())
    slow.each_download = 3.0
    out = _file()
    began, left = slow.at_upload
    assert began <= paper_on_file.LOOK_SECONDS + slow.each_download and left is None, "the upload has its own full time"
    assert out["readback"] == "confirmed" and "in the time allowed" in out["duplicateCheck"]


def test_a_deadline_the_caller_set_is_kept_and_given_back(slow: Slow) -> None:
    slow.retry_after = 2
    token = draft_budget.set_deadline(time.monotonic() + 5)
    try:
        assert paper_on_file.look(server._get_client(), M, PAPER, "receipt.pdf").unfinished
        assert slow.clock.passed <= 5
        slow.clock.sleep(5)
        left = draft_budget.remaining()
        assert left is not None and left <= 0, "the look did not put the caller's deadline off"
    finally:
        draft_budget.reset_deadline(token)


def test_an_invoice_is_still_uploaded_after_a_look_that_ran_out(slow: Slow) -> None:
    slow.add("file-a", M, "Bill", ".pdf", PAPER[::-1])
    slow.add("file-b", M, "Bill 2", ".pdf", PAPER[:-1] + b"?")
    slow.each_download = 25.0
    out = vi._file_invoice(server._get_client(), M, "invoice.pdf", PAPER, vi.ExpenseConfig())
    assert out["filed"] and slow.at_upload[1] is None


def test_naming_the_folder_of_a_paper_found_is_bounded_too(slow: Slow) -> None:
    slow.retry_after = 9
    row = {"id": "file-a", "name": "Bill", "fileExtension": ".pdf", "folder": {"id": OLD}}
    out = paper_on_file.answer(server._get_client(), M, row)
    assert out["fileId"] == "file-a" and "a folder whose name could not be read" in out["message"]
    assert slow.clock.passed <= paper_on_file.NAME_SECONDS


def test_a_call_stuck_on_the_same_paper_does_not_hold_the_next_one(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paper_on_file, "WAIT_SECONDS", 0.05)
    lock = paper_on_file._LOCKS[(M, paper_on_file.sha(PAPER))]
    with lock:
        out = _file()
        assert out["readback"] == "confirmed" and "another call was still filing" in out["duplicateCheck"]
        _is_there(_file(), store)
        assert lock.locked(), "a call that never held the lock never lets it go"
    assert not lock.locked()


def test_the_wait_covers_a_whole_filing_and_leaves_time_for_one() -> None:
    whole = paper_on_file.LOOK_SECONDS + sum(readback.WAITS)
    assert paper_on_file.WAIT_SECONDS > whole
    before_the_upload = paper_on_file.WAIT_SECONDS + paper_on_file.LOOK_SECONDS
    assert draft_budget.TOOL_TIMEOUT_SECONDS - before_the_upload > draft_budget.FILING_WINDOW_MIN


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


def test_a_folder_the_firms_settings_name_is_not_said_to_have_been_asked_for(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.add("file-hand", M, "Bill", ".pdf", PAPER, OLD)
    out = vi._file_invoice(server._get_client(), M, "invoice.pdf", PAPER, vi.ExpenseConfig(folder_name="Mediation"))
    assert "asked for" not in out["note"]
    assert "not in the folder 'Mediation', where the firm's settings put such a paper" in out["note"]


BILL = "ACME AMBULANCE Date of service 07/16/2026 TOTAL CHARGES $310.55 " * 6
OFFER = "Acme Casualty October 27, 2026 We offer $18,500.00 to settle this claim. " * 6


@pytest.mark.usefixtures("logic_enforced")
@pytest.mark.parametrize("keyed_before", [True, False])
def test_a_row_is_written_once_whether_or_not_the_first_run_reached_it(
    store: Store, monkeypatch: pytest.MonkeyPatch, tmp_path: Any, keyed_before: bool
) -> None:
    """A run stopped after filing: the next one finds the paper on file and
    must still key it, and must not key again what the first one did."""
    monkeypatch.setenv("SMOKEBALL_EXTRACT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(med, "MATTER", M)
    monkeypatch.setattr(neg, "MATTER", M)
    monkeypatch.setattr(medicals_tools, "SLEEP", lambda _s: None)
    monkeypatch.setattr(medicals_tools, "_stamp", lambda: lambda text: text)
    monkeypatch.setattr(layout_tools, "SLEEP", lambda _s: None)
    config = tmp_path / "customer.yaml"
    config.write_text(f"smokeball_layouts:\n  settlement_negotiations_design: {neg.DESIGN}\n")
    monkeypatch.setenv(neg.lc.CUSTOMER_YAML_ENV, str(config))
    bills = med._Tenant(contacts=[{"id": "c-1", "company": {"name": "Acme Ambulance"}}])
    offers = neg._empty_tab_tenant()
    monkeypatch.setattr(medicals_tools, "_client", lambda: bills)
    monkeypatch.setattr(layout_tools, "_client", lambda: offers)
    bundle = _pdf([BILL, OFFER])
    sha = hashlib.sha256(bundle).hexdigest()
    monkeypatch.setattr(lt, "fetch_bytes", lambda _c, _u: bundle)

    def run(key: bool) -> list[str]:
        for memory in (lp.FILED_PAGES._filed, lp.FILED_DOCS._docs):
            memory.clear()
        paper_on_file.forget()
        said: list[str] = []
        for page in (1, 2):
            token = resolution_token.mint(M, "2026-PI-1", ("client_name", "date_of_loss"))
            filed = lt.file_attachment_pages_to_matter(M, token, "spool:x", "p", sha, page, page, message_id="msg-1")
            said.append(filed["status"])
            assert "fromScan" in filed, "the row's note needs it, filed now or before"
            if key and page == 1:
                said.append(
                    medicals_tools.add_medicals_row(
                        M, filed["fileId"], "Acme Ambulance", "310.55", "2026-07-16", "2026-07-16"
                    )["status"]
                )
            if key and page == 2:
                offer = [{"offer_amount": "18500.00", "offer_date": "2026-10-27"}]
                kept = {"operator_tab": True, "source_file_id": filed["fileId"]}
                said.append(layout_tools.add_negotiation_rows(M, offer, **kept)["status"])
        return said

    first = run(key=keyed_before)
    assert first == (["filed", "written", "filed", "written"] if keyed_before else ["filed", "filed"])
    writes = (len(bills.writes()), len(offers.patches()))
    again = run(key=True)
    if keyed_before:
        assert again == ["already_on_file", "already_present", "already_on_file", "nothing_to_write"]
        assert (len(bills.writes()), len(offers.patches())) == writes
    else:
        assert again == ["already_on_file", "written", "already_on_file", "written"]
    assert len(store.held()) == 2
    for kind, page in (("medical_bill", 1), ("settlement_offer", 2)):
        assert post_outcomes.derive(kind, page, page, ol.outcomes(sha, "msg-1"))["issue"] == ""
