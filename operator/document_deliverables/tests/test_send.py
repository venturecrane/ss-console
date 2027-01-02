"""A file saved through the real seat's own three steps: begun on the seat, put from this disk to the store, ended on the
seat. The seat's programs run here against an invented connector over the fake seat's matter."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from document_deliverables.seat.wire.seat import SeatError
from document_deliverables.seat.wire.workspace_seat import WorkspaceSeat

from document_deliverables.delivery import save
from document_deliverables import supervisor
from document_deliverables.seat import door as real
from document_deliverables.tests.plumbing import test_seat
from document_deliverables.tests.plumbing.fake_seat import FOLDER, MATTER, ROW, FakeSeat, Killed, sha
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_save import Home, at, code, slept

client = test_seat.client
__all__ = ["at", "client", "own", "slept"]  # the fixtures
LARGE = b"%PDF-1.7 " + b"x" * 200_000
ADDRESS = "https://store.example.test/put?signature=secret"


class Store:
    """The fake seat, but a file's send goes by the real one. ``breaks``: the step -> what happens there, before
    (``-``) or after (``+``) it takes effect."""

    def __init__(self, seat: FakeSeat, connector: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self.seat, self.steps, self.breaks = seat, list[str](), dict[str, BaseException]()
        self.ended: list[Any] = []
        self.address, self._to = ADDRESS, ""
        self.refusals = list[int | BaseException]()  # what the next puts meet in place of being stored
        self.real = real.RealSeat("hermes-example", test_seat.REPO, log=lambda _line: None)
        monkeypatch.setattr(self.real, "root", lambda _argv, _in=b"": SimpleNamespace(returncode=0))
        connector.begin_add_file, connector.begin_add_file_version = self._new, self._version
        connector.end_upload = self._end
        monkeypatch.setattr(real.httpx, "put", self._put)
        monkeypatch.setattr(WorkspaceSeat, "connector", lambda _s, text, *a: self._play(text, *a))

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        return (self.real if "path" in args else self.seat).call(op, **args)

    def _play(self, text: str, *args: str) -> Any:
        if (said := test_seat.play(text, *args)) is None:
            raise SeatError("seat call returned no payload: words")
        return said

    def _step(self, name: str) -> None:
        self.steps += [] if name[-1] == "+" else [name[:-1]]
        if name in self.breaks:
            raise self.breaks.pop(name)

    def _begun(self) -> Any:
        self._step("begin+")
        return SimpleNamespace(url=self.address, write={"id": self._to})

    def _new(self, matter: str, name: str, _sha: str, *, folder_id: str) -> Any:
        self._step("begin-")
        self._to = self.seat.add_file(name, None, matter, folder_id)
        return self._begun()

    def _version(self, matter: str, fid: str, _sha: str, **was: str) -> Any:
        self._step("begin-")
        f = self.seat.matters[matter]["files"][fid]
        if was != {"expected_version": self.seat._where(matter, fid)["version"], "expected_folder": f["folder"],
                   "expected_name": f["name"]}:  # fmt: skip
            raise RuntimeError("its version changed; nothing sent")
        self._to = fid
        return self._begun()

    def _put(self, url: str, *, content: bytes, headers: dict[str, str], timeout: float) -> Any:
        self._step("put-")
        assert url == self.address and timeout and headers == {"Content-Type": ""}
        if self.refusals:
            if isinstance(no := self.refusals.pop(0), BaseException):
                raise no
            return httpx.Response(no)
        f = self.seat.matters[MATTER]["files"][self._to]
        f |= {"data": content, "version": f["version"] + 1}
        self._step("put+")
        return httpx.Response(200)

    def _end(self, write: dict[str, str], *, error: str | None) -> dict[str, Any]:
        self._step("end-")
        self.ended.append((write["id"], error))
        self._step("end+")
        return {"ok": True}


@pytest.fixture
def store(at: Home, client: Any, monkeypatch: pytest.MonkeyPatch) -> Store:
    made = Store(at.seat, client, monkeypatch)
    at.seat = made  # type: ignore[assignment]
    return made


def test_a_new_file_is_saved_once_with_its_receipt_first(at: Home, store: Store) -> None:
    at.new("Large.pdf", LARGE)
    on_disk, step = list[bool](), store._step
    store._step = lambda name: (on_disk.append(save.began(at.home)), step(name))[1]  # type: ignore[method-assign]
    (saved,) = at.go()
    assert at.go() == [saved] and store.steps == ["begin", "put", "end"] and all(on_disk)
    (f,) = store.seat.files()
    assert (f["id"], f["sha256"]) == (saved["file_id"], sha(LARGE)) and store.ended == [(f["id"], None)]


@pytest.mark.parametrize("step", ["put+", "end-", "end+"])
def test_killed_once_its_bytes_are_there_it_is_found_and_never_put_again(at: Home, store: Store, step: str) -> None:
    at.new("Large.pdf", LARGE)
    store.breaks[step] = Killed()
    with pytest.raises(Killed):
        at.go()
    was = [*store.steps]
    (saved,) = at.go()
    assert store.steps == was and [f["id"] for f in store.seat.files()] == [saved["file_id"]]


@pytest.mark.parametrize("step", ["begin+", "put-"])
def test_killed_between_its_begin_and_its_put_it_is_looked_for_and_there_is_never_a_second(
    at: Home, store: Store, step: str
) -> None:
    at.new("Large.pdf", LARGE)
    store.breaks[step] = Killed()
    with pytest.raises(Killed):
        at.go()
    assert [code(at.go), code(at.go)] == [save.NOT_SHOWN] * 2
    assert store.steps.count("begin") == 1 and len(store.seat.matters[MATTER]["files"]) == 1


@pytest.mark.parametrize("step", ["put+", "end-", "end+"])
def test_a_put_or_an_end_with_no_answer_is_looked_for(at: Home, store: Store, step: str) -> None:
    at.new("Large.pdf", LARGE)
    store.breaks[step] = httpx.ReadTimeout(ADDRESS) if step == "put+" else OSError("lost")
    assert at.go()[0]["sha256"] == sha(LARGE) and store.steps == ["begin", "put", "end"]


def test_a_put_that_failed_says_so_without_the_address(at: Home, store: Store, tmp_path: Path) -> None:
    (tmp_path / "large").write_bytes(LARGE)
    args = {"matter_id": MATTER, "folder_id": FOLDER, "folder_name": "", "name": "L.pdf",
            "path": str(tmp_path / "large")}  # fmt: skip
    store.refusals = [403] * 3
    assert store.call("send_file", **args) == {"ok": False, "error": "seat_unreachable:put_http_403"}
    store.address = ADDRESS.replace("https", "http")
    assert store.call("send_file", **args) == {"ok": False, "error": "seat_unreachable:put_invalidurl"}
    store.address, store.refusals = ADDRESS, [httpx.ConnectError(ADDRESS) for _ in range(3)]
    assert store.call("send_file", **args) == {"ok": False, "error": "seat_unreachable:put_connecterror"}
    assert [e for _i, e in store.ended] == ["put_http_403", "put_InvalidURL", "put_ConnectError"]
    assert store.steps.count("put") == 6  # and none to an address that is not a safe one


def hands_back_a_large_one(own: Stand, client: Any, monkeypatch: pytest.MonkeyPatch) -> Store:
    own.door = store = Store(own.seat, client, monkeypatch)

    def makes() -> None:
        own.work()
        (own.rec.work / "Large.pdf").write_bytes(LARGE)
        own.back("new_document", "It is there.", {"path": str(own.rec.work / "Large.pdf"), "folder_name": "Work"})

    own.does["worker"] = makes
    return store


REFUSED = [[503], [httpx.ConnectError(ADDRESS), httpx.ConnectError(ADDRESS)], [httpx.ConnectTimeout(ADDRESS), 403]]


@pytest.mark.parametrize("refusals", REFUSED, ids=["refused", "no_connection", "one_of_each"])
def test_a_put_that_stored_nothing_is_made_again_into_the_same_file(
    own: Stand, client: Any, monkeypatch: pytest.MonkeyPatch, refusals: list[Any]
) -> None:
    store = hands_back_a_large_one(own, client, monkeypatch)
    store.refusals = [*refusals]
    assert own.go() == "filed" and own.replies() == ["It is there."]
    assert store.steps == ["begin", *["put"] * (len(refusals) + 1), "end"]
    (f,) = own.seat.files()
    assert f["sha256"] == sha(LARGE) and store.ended == [(f["id"], None)]


def test_one_refused_three_times_is_smds_and_was_begun_once(
    own: Stand, client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = hands_back_a_large_one(own, client, monkeypatch)
    store.refusals = [500] * 3
    monkeypatch.setattr(supervisor, "start", lambda _place, _row: None)
    monkeypatch.setattr(supervisor, "orders", lambda _place, _lines: {})  # its agent says nothing: the rule alone
    for _ in range(2):  # stopped, started again once by the Supervisor, and stopped again
        assert own.go() == f"stopped:{save.NOT_SHOWN}" and supervisor.look(own.place)
    assert own.rec.state["ended"] == "person:supervisor" and own.told() and not own.replies()
    assert store.steps == ["begin", "put", "put", "put", "end"] and len(store.ended) == 1


@pytest.mark.parametrize("lost", [httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError])
@pytest.mark.parametrize("before", [0, 1])
def test_a_put_that_may_have_landed_is_never_made_again(
    at: Home, store: Store, lost: type[httpx.TransportError], before: int
) -> None:
    at.new("Large.pdf", LARGE)
    store.refusals = [*[503] * before, lost(ADDRESS)]
    assert [code(at.go), code(at.go)] == [save.NOT_SHOWN] * 2
    assert store.steps == ["begin", *["put"] * (before + 1), "end"]


def a_version(at: Home, store: Store) -> str:
    at.seat = store.seat
    fid = at.version(data=LARGE, name="B.pdf")
    at.seat = store  # type: ignore[assignment]
    return fid


@pytest.mark.parametrize("no", [403, httpx.ConnectError(ADDRESS), httpx.ConnectTimeout(ADDRESS)])
def test_a_version_refused_once_is_begun_anew_and_is_one_new_version_of_that_file(
    at: Home, store: Store, no: int | BaseException
) -> None:
    fid = a_version(at, store)
    store.refusals = [no]
    assert code(at.go) == "seat_error_version_refused" and not save.began(at.home)
    (saved,) = at.go()
    assert saved["file_id"] == fid and store.steps == ["begin", "put", "end"] * 2
    (f,) = store.seat.files()
    assert (f["id"], f["version"], f["sha256"]) == (fid, 2, sha(LARGE))


def test_a_version_the_store_kept_and_answered_500_is_found_and_not_taken_for_the_clients_edit(
    at: Home, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    f, put = store.seat.matters[MATTER]["files"][a_version(at, store)], store._put
    monkeypatch.setattr(real.httpx, "put", lambda url, **kw: (put(url, **kw), httpx.Response(500))[1])
    assert at.go() and at.go() and store.steps == ["begin", "put", "end"] and f["version"] == 2


def test_what_the_client_saved_while_a_put_was_refused_is_never_saved_over(at: Home, store: Store) -> None:
    """FALSIFIER: make a version's put again to the address it has, and the client's own edit is under ours."""
    f = store.seat.matters[MATTER]["files"][a_version(at, store)]
    store.refusals = [403]
    assert code(at.go) == "seat_error_version_refused"
    f.update(data=b"the client's own", version=2)
    assert code(at.go) == "client_changed_the_file" and f["data"] == b"the client's own" and f["version"] == 2


def test_a_version_whose_begin_got_no_answer_was_not_sent_and_is_begun_again(at: Home, store: Store) -> None:
    a_version(at, store)
    store.breaks["begin+"] = SeatError("seat call returned no payload")
    assert code(at.go) == "seat_error_version_refused" and not save.began(at.home)
    assert at.go() and store.steps == ["begin", "begin", "put", "end"]


LOST = [None, subprocess.TimeoutExpired("fly", 900), OSError("lost"), RuntimeError("a release holds the seat")]


@pytest.mark.parametrize("lost", LOST, ids=["an_error", "a_timeout", "no_connection", "draining"])
@pytest.mark.parametrize("version", [False, True])
def test_a_seat_out_of_reach_before_the_begin_was_sent_nothing_and_is_asked_again(
    at: Home, store: Store, monkeypatch: pytest.MonkeyPatch, version: bool, lost: BaseException | None
) -> None:
    if version:
        a_version(at, store)
    else:
        at.new("Large.pdf", LARGE)

    def root(_argv: list[str], _in: bytes = b"") -> Any:
        if lost:
            raise lost
        return SimpleNamespace(returncode=255)

    with monkeypatch.context() as out:
        out.setattr(store.real, "root", root)
        assert code(at.go) == "seat_error_seat_unreachable:nothing_placed"
        assert not store.steps and not save.began(at.home)
    assert at.go() and store.steps == ["begin", "put", "end"] and len(store.seat.files()) == 1


def test_a_version_is_sent_once_and_only_over_what_the_work_was_made_from(at: Home, store: Store) -> None:
    fake, at.seat = store, store.seat
    fid = at.version(data=LARGE, name="B.pdf")
    at.seat = fake  # type: ignore[assignment]
    call, f = store.call, store.seat.matters[MATTER]["files"][fid]

    def edited(op: str, **args: Any) -> dict[str, Any]:
        if op == "send_version":
            f.update(version=2)
        return call(op, **args)

    store.call = edited  # type: ignore[method-assign]
    assert code(at.go) == "seat_error_version_refused" and not save.began(at.home) and "put" not in store.steps
    store.call = call  # type: ignore[method-assign]
    assert at.go() == at.go() and store.steps == ["begin", "begin", "put", "end"] and f["data"] == LARGE


def test_ten_new_files_one_of_them_large_are_ten_saves_and_one_reply(
    own: Stand, client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    own.door = store = Store(own.seat, client, monkeypatch)

    def makes() -> None:
        files = list[dict[str, str]]()
        for n in range(5):
            files.append({"path": own.work(f"Paper {n}.docx", f"Words {n}."), "folder_name": "Work"})
            (own.rec.work / f"Page {n}.pdf").write_bytes(LARGE if n == 3 else b"%PDF-1.7 " + str(n).encode())
            files.append({"path": str(own.rec.work / f"Page {n}.pdf"), "folder_name": "Work"})
        own.back("new_document", "They are there.", *files)

    own.does["worker"] = makes
    assert own.go() == "filed" and own.replies() == ["They are there."]
    assert len(own.seat.files()) == len(own.seat.deliveries[ROW]["files"]) == 10
    assert store.steps == ["begin", "put", "end"] * 10
