"""The planner's $0 email scan and its chained page stores (workrunner_adapters/order_pages.py). Names invented."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from workrunner_adapters import order_pages


def _eml(path: Path, subject: str, body: str, date: str) -> Path:
    m = EmailMessage()
    m["Subject"], m["From"], m["To"], m["Date"] = subject, "counsel@example.test", "firm@example.test", date
    m.set_content(body)
    path.write_bytes(bytes(m))
    return path


def test_a_dismissal_email_is_found_by_its_words_not_its_name(tmp_path: Path) -> None:
    files = [
        (
            "e1",
            _eml(
                tmp_path / "Re status.eml",
                "Re: status",
                "We signed the dismissal of Lee Park today.",
                "Mon, 02 Nov 2026 10:00:00 -0700",
            ),
        ),  # fmt: skip
        ("e2", _eml(tmp_path / "Dismissal.eml", "Dismissal", "Lunch on Friday?", "Tue, 03 Nov 2026 10:00:00 -0700")),
        (
            "e3",
            _eml(
                tmp_path / "fwd.eml", "Fwd", "Park will be dismissed once he signs.", "Wed, 04 Nov 2026 09:00:00 -0700"
            ),
        ),
        (
            "e4",
            _eml(tmp_path / "other.eml", "x", "The dismissal of Kit Vale is filed.", "Thu, 05 Nov 2026 09:00:00 -0700"),
        ),
        ("p1", tmp_path / "Complaint.pdf"),
    ]
    got = order_pages.scan(files, ["Lee Park", "Dana Roe"])
    # Newest first; the email named "Dismissal" holds no dismissal of a record party; a non-party's is skipped.
    assert got == {"hits": ["e3", "e1"], "scanned": 4, "unread": 0}


def test_unreadable_emails_are_counted_not_held(tmp_path: Path) -> None:
    bad = tmp_path / "broken.msg"
    bad.write_bytes(b"\x00not an email")
    good = _eml(tmp_path / "ok.eml", "Re", "Dismissal of LEE PARK attached.", "Mon, 02 Nov 2026 10:00:00 -0700")

    def read(path: Path) -> str:
        if path.suffix == ".msg":
            raise KeyError("no email reader here")
        return path.read_text(encoding="utf-8", errors="replace")

    got = order_pages.scan([("m1", bad), ("e1", good)], ["Lee Park"], read)
    assert got == {"hits": ["e1"], "scanned": 2, "unread": 1}
    assert order_pages.scan([("e1", good)], [])["hits"] == []  # no record party: nothing is a hit


class _Store:
    on = True

    def __init__(self, held: dict[int, str]) -> None:
        self.held = held
        self.asked: list[list[int]] = []

    def readings(self, sha: str, pages: list[int]) -> dict[int, str]:
        self.asked.append(list(pages))
        return {p: self.held[p] for p in pages if p in self.held}


def test_the_workspace_store_is_asked_only_for_what_the_seat_lacks() -> None:
    seat, workspace = _Store({1: "seat page one"}), _Store({1: "ignored", 2: "workspace page two"})
    chain = order_pages.Chained(seat, workspace, None)
    assert chain.readings("a" * 64, [1, 2, 3]) == {1: "seat page one", 2: "workspace page two"}
    assert workspace.asked == [[2, 3]]
    assert chain.any_reading("a" * 64, 2) == "workspace page two"
    assert not order_pages.Chained(None).on
    assert order_pages.workspace_store(Path("/nonexistent/page-store")) is None


def test_a_thin_caption_page_is_read_like_a_scan_and_the_answer_names_scanned_pages(tmp_path: Path) -> None:
    """A first page whose layer names neither side gets the store's reading after its layer; the file_text
    answer names the pages that had no layer. FALSIFIER: serve page 1's layer alone and no defendant is quoted."""
    from jobs.matter import store as page_store  # pyright: ignore[reportMissingImports] - the jobs runner

    from workrunner_adapters import doc_pages
    from workrunner_adapters.tests.chron_fakes import FakeTools, fake_pdf
    from workrunner_adapters.tests.test_doc_pages import LAYER, stored

    thin = "COMPLAINT FOR DAMAGES (Motor Vehicle) Case No. 24EX0001 Assigned for all purposes to Dept. 7 here"
    caption = "PAT QUILL, Plaintiff, v. DANA ROE; LEE PARK, Defendants."
    data = fake_pdf(thin, LAYER, "")
    pdf = tmp_path / "Complaint.pdf"
    pdf.write_bytes(data)
    root = tmp_path / "store"
    stored(root, data, 1, f"HANDWRITING: no\n{caption}")
    stored(root, data, 3, f"HANDWRITING: no\nPROOF OF SERVICE on {caption}")
    held = page_store.PageStore(root, lane="drafting", read_only=True, log=lambda _m: None)
    folders = {"matter_files": tmp_path}
    got = doc_pages.serve("file_text", {"file": "Complaint.pdf"}, folders, tmp_path / "text", FakeTools(), held)
    pages = Path(got["path"]).read_text().split("\f")
    assert pages[0] == f"{thin}\n{caption}" and pages[1] == LAYER and caption in pages[2]
    assert got["no_layer"] == [3]
