"""Files fetched by their own ids (seat_pull.py): a byte duplicate is its original's bytes under its own name, one
file that does not come never loses the others, and the matter is never listed. And the
matter's own listing, over vendor-shaped rows.

Run in the tasks venv (CI's runner half 1 extras), where the task runner's own pull is importable. Invented ids, names
and bytes. The seat's script is the real one, run over a stand-in connector; the task runner's mint and https fetch
are stood in at its seat calls.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("tasks.matter.pull")
pytest.importorskip("document_deliverables.seat.wire.seat")

from tasks.matter import pull  # pyright: ignore[reportMissingImports] - the task runner, this venv's

from document_deliverables.support import row_tools
from document_deliverables.seat.calls import seat_calls, seat_pull
from document_deliverables.seat.calls.seat_errors import unreachable

REPO = Path(__file__).resolve().parents[4]
MATTER = "m-0002-invented"


class Refused(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status


class Firm:
    """The firm's matter: each file's bytes and what its record says; ``refuse``: id -> the statuses it answers
    first, one a read (the last one stands)."""

    def __init__(self, files: dict[str, bytes], names: dict[str, str] | None = None) -> None:
        self.files, self.names, self.deleted = dict(files), dict(names or {}), set[str]()
        self.refuse: dict[str, list[int]] = {}
        self.calls: list[list[str]] = []
        self.no_download: dict[str, str] = {}

    # the connector's client, on the seat
    def request(self, _method: str, path: str) -> dict[str, Any]:
        fid = path.rsplit("/", 1)[1]
        left = self.refuse.get(fid) or []
        if left:
            raise Refused(left.pop(0) if len(left) > 1 else left[0])
        if fid not in self.files:
            raise Refused(404)
        return {"id": fid, "name": self.names.get(fid, f"Doc {fid}"), "sizeBytes": len(self.files[fid]), "fileExtension": ".pdf",
                "folder": {"id": "fo-1"}, "isDeleted": fid in self.deleted, "dateCreated": "2031-02-01T00:00:00Z"}  # fmt: skip

    # the task runner's ssh seat
    def list_files(self, _matter: str) -> list[dict[str, Any]]:
        raise AssertionError("the whole matter was listed for a fetch by id")

    def mint(self, _matter: str, ids: list[str]) -> list[dict[str, Any]]:
        return [{"id": i, **({"error": self.no_download[i]} if i in self.no_download else {"url": f"https://files.invalid/{i}"})}
                for i in ids]  # fmt: skip

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        data = self.files[url.rsplit("/", 1)[1]]
        assert size == len(data)
        return dest.write_bytes(data)


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(pull.time, "sleep", lambda _s: None)

    def make(firm: Firm) -> tuple[Any, Path]:
        seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")

        def connector(script: str, *args: str) -> dict[str, Any]:
            firm.calls.append(args[1].split(","))
            client = types.ModuleType("smokeball_connector.client")
            client.build_client_from_env = lambda: firm  # type: ignore[attr-defined]
            out = io.StringIO()
            with monkeypatch.context() as m, contextlib.redirect_stdout(out):
                m.setitem(sys.modules, "smokeball_connector", types.ModuleType("smokeball_connector"))
                m.setitem(sys.modules, "smokeball_connector.client", client)
                m.setattr(sys, "argv", ["seat", *args])
                exec(script, {"__name__": "seat"})  # noqa: S102 - the real seat script, run as the seat runs it
            return seat._payload(out.getvalue().encode())

        monkeypatch.setattr(seat, "_connector", connector)
        monkeypatch.setattr(seat, "_ssh_seat", lambda: firm)
        dest = tmp_path / "case" / "files"
        dest.mkdir(parents=True, exist_ok=True)
        return seat, dest

    return make


def _ask(seat: Any, dest: Path, ids: list[str], **more: Any) -> dict[str, Any]:
    return seat(
        "pull_files",
        {"matter_id": MATTER, "files": {i: f"{i.replace('/', '_')} x.pdf" for i in ids}, "dest": str(dest), **more},
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- a byte duplicate -------------------------------------------------------------------------------------


@pytest.mark.parametrize("partial", [False, True])
def test_two_ids_with_the_same_bytes_in_one_batch_are_both_laid_out(made: Any, partial: bool) -> None:
    """FALSIFIER: keep only the downloader's rows with a path of their own and the second id reads as missing."""
    seat, dest = made(Firm({"a": b"same", "b": b"other", "c": b"same"}))
    got = _ask(seat, dest, ["a", "b", "c"], partial=partial)
    assert got["ok"] and got["failed"] == {} and got["sha256"]["c"] == got["sha256"]["a"] == _sha(b"same")
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == {
        "a x.pdf": b"same",
        "b x.pdf": b"other",
        "c x.pdf": b"same",
    }


def test_a_duplicate_asked_for_alone_after_a_refused_batch_comes(made: Any) -> None:
    """FALSIFIER: leave the refused batch's download folder for the next call and the file is a duplicate of one it
    no longer asks for, refused every time."""
    firm = Firm({"a": b"same", "c": b"same"})
    seat, dest = made(firm)
    refused = _ask(seat, dest, ["a", "gone"])
    assert refused == {"ok": False, "error": "delivered_file_missing", "failed": {"gone": "not_held"}}
    assert list(dest.iterdir()) == [] and [p.name for p in dest.parent.iterdir()] == ["files"]
    assert _ask(seat, dest, ["c"])["sha256"] == {"c": _sha(b"same")}
    assert _ask(seat, dest, ["c"])["ok"]  # and again, over the copy already there


def test_a_chain_of_three_links_comes_from_the_first_copy_and_a_loop_is_no_file(tmp_path: Path) -> None:
    first = tmp_path / "d.pdf"
    first.write_bytes(b"same")
    rows = [{"id": "a", "ok": True, "duplicate_of": "b"}, {"id": "b", "ok": True, "duplicate_of": "c"},
            {"id": "c", "ok": True, "duplicate_of": "d"}, {"id": "d", "ok": True, "path": str(first)},
            {"id": "x", "ok": True, "duplicate_of": "y"}, {"id": "y", "ok": True, "duplicate_of": "x"}]  # fmt: skip
    got = {r["id"]: r["path"] for r in seat_pull.with_paths(rows)}
    assert got == {**dict.fromkeys("abcd", str(first)), "x": "", "y": ""}


class Listed(Firm):
    def list_files(self, _matter: str) -> list[dict[str, Any]]:
        return [{"id": f, "name": self.names.get(f, f"Bill {f}"), "ext": ".pdf", "size": len(d), "folderId": "", "deleted": False}
                for f, d in self.files.items()]  # fmt: skip


def test_a_whole_matter_pull_lays_out_identical_files_once_the_first_listed_and_counts_the_rest(made: Any) -> None:
    """FALSIFIER: lay a copy out too and a chronology update, which knows the delivered file by its id, reads the copy
    with the smaller id as a new record; say nothing and a copy is dropped in silence."""
    firm = Listed({"z": b"same", "b": b"other", "a": b"same", "m": b"same", "e": b"shut"}, {"a": "Copy", "m": "Copy"})
    firm.no_download["e"] = "HTTP 403"
    seat, dest = made(firm)
    for _run in range(2):
        got = seat("pull_matter", {"matter_id": MATTER, "dest": str(dest)})
        assert got == {"ok": True, "files": 2, "not_read": [{"name": "Bill e.pdf", "why": "refused"}], "copies": 2}
        assert {p.name: p.read_bytes() for p in dest.iterdir()} == {"z Bill z.pdf": b"same", "b Bill b.pdf": b"other"}


def test_the_downloader_names_a_copys_original_in_one_link_so_resolve_reads_as_before(tmp_path: Path) -> None:
    """The longer chain ``resolve`` now follows is never the downloader's own: every copy it records names a row with
    a path, so no kind of work that resolves its rows reads a file differently."""
    firm = Listed({f"f{n}": b"%d" % (n % 3) for n in range(40)})
    for asked in (list(firm.files)[:5], list(firm.files)):  # resumed, too: the second pull goes on from the first
        listed = [f for f in firm.list_files(MATTER) if f["id"] in asked]
        got = pull.fetch_all(firm, MATTER, [pull.target(f) for f in listed], tmp_path, lambda _line: None)
    rows = {r["id"]: r for r in got}
    copies = [r for r in got if r.get("duplicate_of")]
    assert len(copies) == 37 and all(rows[r["duplicate_of"]].get("path") for r in copies)


# -- one file that does not come --------------------------------------------------------------------------


def test_every_file_that_came_is_returned_and_each_that_did_not_is_named_with_why(made: Any) -> None:
    firm = Firm({"a": b"one", "del": b"two", "shut": b"three", "down": b"four", "busy": b"five", "z": b"six"})
    firm.deleted.add("del")
    firm.refuse = {"shut": [403], "down": [500], "busy": [429]}
    firm.no_download = {"z": "HTTP 403"}
    seat, dest = made(firm)
    got = _ask(seat, dest, ["a", "del", "shut", "down", "busy", "z", "gone", "../a", "a,del"], partial=True)
    assert got["sha256"] == {"a": _sha(b"one")} and [p.name for p in dest.iterdir()] == ["a x.pdf"]
    assert got["failed"] == {"del": "not_held", "shut": "refused", "down": "not_downloaded", "busy": "not_downloaded",
                             "z": "refused", "gone": "not_held", "../a": "not_held", "a,del": "not_held"}  # fmt: skip
    assert not any("../a" in i or "a,del" in i for call in firm.calls for i in call)  # never put in a request


def test_details_a_rate_limit_held_back_are_read_again(made: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    firm = Firm({"a": b"one", "busy": b"two"})
    firm.refuse = {"busy": [429, 429]}
    seat, dest = made(firm)
    real = firm.request

    def once(method: str, path: str) -> dict[str, Any]:
        if path.endswith("/busy") and len(firm.calls) == 2:
            firm.refuse.clear()
        return real(method, path)

    monkeypatch.setattr(firm, "request", once)
    assert _ask(seat, dest, ["a", "busy"])["ok"] and firm.calls == [["a", "busy"], ["busy"]]


@pytest.mark.parametrize(
    ("status", "error", "why", "waits"),
    [(400, "delivered_file_missing", "not_held", 0), (410, "delivered_file_missing", "not_held", 0),
     (422, "delivered_file_missing", "refused", 0), (500, seat_pull.NOT_READ, "not_downloaded", 2),
     (429, seat_pull.NOT_READ, "not_downloaded", 2), (401, seat_pull.NOT_READ, "not_downloaded", 2)],
)  # fmt: skip
def test_a_caller_needing_every_file_is_answered_at_once_on_a_permanent_refusal_and_after_a_bounded_wait_on_a_passing_one(
    made: Any, monkeypatch: pytest.MonkeyPatch, status: int, error: str, why: str, waits: int
) -> None:
    """FALSIFIER: raise on a file's refusal and the whole op is asked again for ten minutes; call a passing one missing
    and a revision ends as if the firm had deleted its document."""
    firm = Firm({"a": b"one", "bad": b"two"})
    firm.refuse = {"bad": [status]}
    seat, dest = made(firm)
    slept: list[float] = []
    monkeypatch.setattr(pull.time, "sleep", lambda s: slept.append(s))
    got = _ask(seat, dest, ["a", "bad"])
    assert got == {"ok": False, "error": error, "failed": {"bad": why}} and list(dest.iterdir()) == []
    assert [s for s in slept if s > 1] == [pull.RETRY_PAUSE_SECONDS] * waits
    assert unreachable(got["error"]) is (waits > 0)


def test_a_large_batch_reads_its_details_in_few_calls(made: Any) -> None:
    files = {f"f{n}": b"%d" % n for n in range(seat_pull.META_BATCH * 2 + 1)}
    firm = Firm(files)
    seat, dest = made(firm)
    assert len(_ask(seat, dest, list(files))["sha256"]) == len(files) and len(firm.calls) == 3


# -- the lead's verb ----------------------------------------------------------------------------------------


def test_the_lead_fetches_odd_long_and_twice_used_names_and_is_told_each_file_that_did_not_come(
    made: Any, tmp_path: Path, capsys: Any
) -> None:
    firm = Firm({"f1": b"same", "f2": b"same", "f3": b"three", "f4": b"four"})
    seat, _dest = made(firm)
    home = tmp_path / "row"
    (home / row_tools.CASE_FILES).mkdir(parents=True)
    odd = 'O\'Brien: 1/2 — "récord" [final] (2).pdf'
    listed = [{"id": "f1", "name": "Bill.pdf"}, {"id": "f2", "name": "Bill.pdf"}, {"id": "f3", "name": odd},
              {"id": "f4", "name": "é" * 200 + ".pdf"}]  # fmt: skip
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(listed))
    for _run in range(2):
        assert (
            row_tools.fetch(seat, home, {"matter_id": MATTER}, ["f1", "f2", "f3", "f4", "f9", "x/f1"]) == "4 failed 2"
        )
    assert "NOT FETCHED f9 not_held" in capsys.readouterr().out.splitlines()
    laid = {p.name.partition(" ")[0]: p for p in (home / row_tools.CASE_FILES / "files").iterdir()}
    assert {k: p.read_bytes() for k, p in laid.items()} == firm.files and all(p.suffix == ".pdf" for p in laid.values())


def test_the_matter_listing_gives_each_files_last_change_from_the_vendors_own_rows(tmp_path: Path, monkeypatch) -> None:
    """The real op over vendor-shaped rows, through the task runner's own listing (seat/wire/seat.py ``normalize_file``).
    FALSIFIER: keep a key the rows do not have and every file's date is empty, as on a real matter of 46,011 files."""
    from document_deliverables.seat.wire.seat import ClientSeat  # pyright: ignore[reportMissingImports] - the task runner, this venv's

    rows = [
        {"id": "d-1", "fileName": "Intake.pdf", "sizeBytes": 10, "fileExtension": ".pdf", "folder": {"id": "fo-1"},
         "dateCreated": "2026-11-01T09:00:00Z", "dateModified": "2026-12-02T10:00:00Z", "isDeleted": False},
        {"id": "d-2", "name": "Bill.pdf", "size": 20, "fileExtension": ".pdf", "folder": {"id": "fo-1"},
         "dateCreated": "2026-11-03T09:00:00Z", "isDeleted": False},
        {"id": "d-3", "name": "Gone.pdf", "dateModified": "2026-12-03T00:00:00Z", "isDeleted": True},
    ]  # fmt: skip

    class Client:
        def get(self, path: str, **_kw: Any) -> dict[str, Any]:
            if path.endswith("/documents/folders"):  # the folder tree: one folder, the bill rule reads its path
                return {"value": [{"folders": [{"id": "fo-1", "name": "Medical Bills"}]}]}
            if "/documents/folders/" in path:
                return {"value": [{"folders": []}]}
            return {"value": rows}

    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat, "_ssh_seat", lambda: ClientSeat(Client()))
    got = seat("matter_listing", {"matter_id": MATTER})
    assert got == {"ok": True, "files": [
        {"id": "d-1", "name": "Intake.pdf", "ext": ".pdf", "size": 10, "folderId": "fo-1", "updated": "2026-12-02T10:00:00Z",
         "modified": "2026-12-02T10:00:00Z", "created": "2026-11-01T09:00:00Z", "folder": "Medical Bills"},
        {"id": "d-2", "name": "Bill.pdf", "ext": ".pdf", "size": 20, "folderId": "fo-1", "updated": "2026-11-03T09:00:00Z",
         "modified": None, "created": "2026-11-03T09:00:00Z", "folder": "Medical Bills"},  # no change time given
    ]}  # fmt: skip
