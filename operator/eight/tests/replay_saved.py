"""The save and reply (``finish.Route.finish``) run on copies of this workspace's own saved requests, against the fake
seat: no model, no money, no network, no real seat. Codes and counts are printed, never a name or a word of anyone's.

    cd operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m eight.tests.replay_saved [<root>]

A saved request is a folder of ``<root>`` (``~/workrunner`` when none is given) with ``staged/record.json``: what the code
before this staged. The Worker's hand-back is rebuilt from it and finished, and what is saved and said is held against
the record. A line each, then the count. Exit 0: all replayed match; 1: one differs; 2: none could be replayed.

MATCHES: every file saved is one the record staged, with its bytes, its name and folder or the version it goes over, and
the one reply is the record's. Where the later-draft rule of the code before (``result_drafts``) refuses a file, the only
match is the finish refusing the same files for that, and saving nothing: a save there is a difference.

NOT SHOWN BY IT: a wrong matter, or the wrong one of two folders of one name, for the saved record keeps a folder's name
and no id, and the fake seat holds one matter; the conversation, deleted at delivery, is taken as read; a request with a
ready-made run is skipped, for nothing here asks its ``accept``; and the fake seat takes a large file whole (its three
steps: ``test_large.py``)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

from records_contract import first_copy

from workrunner_adapters import matter_copies, result_bar, result_drafts

from eight import finish, save
from eight.plumbing import AFTER_CLAIM, CASE_FILES, LISTING, OLD_RECEIPTS, STAGED
from eight.record import ROW, Place, Record
from eight.tests.plumbing.fake_seat import CLAIMED, FakeSeat, sha

REPO = Path(__file__).resolve().parents[3]
LATER_DRAFT = "not_ready_to_save:later_draft"


class Skip(BaseException):  # so nothing that forgives an error takes it for an answer
    """This request cannot be replayed from what was saved; the code says why."""


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class SavedSeat(FakeSeat):
    """The fake seat with one saved request on it: its matter as it was last listed. What the saved files cannot answer
    is never made up."""

    def __init__(self, row: str, matter: str, home: Path, sizes: set[int]) -> None:
        super().__init__()
        self.listed: list[dict[str, Any]] = _json(home / LISTING) if (home / LISTING).is_file() else []
        self.shas = _json(home / matter_copies.SHAS) if (home / matter_copies.SHAS).is_file() else {}
        self.copies = {p.name.partition(" ")[0]: p for p in sorted((home / CASE_FILES).glob("* *"), reverse=True)}
        self.sizes = sizes  # of the files handed back: one of another size cannot hold their bytes
        if matter:
            self.add_matter(matter, "1", "")
            self.matters[matter]["folders"] = {
                str(f["folderId"]): {"name": f["folder"].rsplit("/", 1)[-1], "parent": "", "path": f["folder"]}
                for f in self.listed if f.get("folderId") and f.get("folder")
            }  # fmt: skip
            for f in self.listed:
                self.holds(matter, str(f["id"]), str(f.get("name")), str(f.get("folderId") or ""), None)
        self.add_row(row, matter_id=matter)

    def holds(self, matter: str, fid: str, name: str, folder: str, data: bytes | None) -> None:
        kept = {"id": fid, "name": name, "folder": folder, "data": data, "version": 1, "old": None, "late": 0}
        self.matters[matter]["files"][fid] = kept

    def _path(self, matter_id: str, folder: str) -> str:
        if folder not in self.matters[matter_id]["folders"]:
            return ""  # the top, or one whose name was not saved
        return self.matters[matter_id]["folders"][folder].get("path") or super()._path(matter_id, folder)

    def _op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        known = {str(f["id"]) for f in self.listed}
        got = super()._op_matter_listing(matter_id)
        return got | {"files": [*self.listed, *(f for f in got["files"] if f["id"] not in known)]}

    def _op_matter_folders(self, matter_id: str) -> dict[str, Any]:
        if any(f.get("folderId") and "folder" not in f for f in self.listed):
            raise Skip("folders_not_saved")  # listed before a listing said its folders
        files = self._op_matter_listing(matter_id)["files"]
        held = [{"folderId": f.get("folderId"), "created": f.get("created")} for f in files]
        return super()._op_matter_folders(matter_id) | {"files": held}

    def _op_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        f = next((f for f in self.listed if str(f["id"]) == file_id), None)
        if f is None or self.matters[matter_id]["files"][file_id]["data"] is not None:
            return super()._op_read_sha(matter_id, file_id)
        kept = self.shas.get(file_id) or {}
        if file_id in self.copies:
            told = _sha(self.copies[file_id])
        elif f.get("modified") and kept.get("version") == f"{f.get('size')}|{f['modified']}":
            told = str(kept["sha256"])
        elif isinstance(f.get("size"), int) and f["size"] not in self.sizes:
            told = "0" * 64
        else:
            raise Skip("bytes_not_saved")
        return {"ok": True, "sha256": told, **self._where(matter_id, file_id)}


class Case:
    """One saved request, copied: its home on an invented workspace, the seat, and the hand-back in the Worker's folder."""

    def __init__(self, saved: Path, scratch: Path) -> None:
        self.row, ops_home = saved.name, scratch / "home"
        home, kept = ops_home / "workrunner" / self.row, scratch / "staged"
        try:  # links followed, so that no copy leads back into the saved home
            shutil.copytree(saved, home, ignore_dangling_symlinks=True)
            shutil.move(home / STAGED, kept)
            self.record, manifest = _json(kept / "record.json"), _json(kept / "dry-manifest.json")
            self.matter = str(manifest.get("matter_id") or "")
            held = {str(f["dry_file_id"]): f for f in manifest["filings"]}
            named = [str(f["file_id"]) for f in self.record.get("files") or []]
            measured = "chronology" in self.record or bool(result_bar.runs(home))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Skip("saved_files_unread") from exc
        if measured:
            raise Skip("ready_made_run")
        if not self.record.get("message"):
            raise Skip("no_message")  # its reply was worded by code that is gone
        if set(named) - set(held):
            raise Skip("filing_cut_short")  # some of it was filed by an earlier try, its bytes not kept here
        for name in (save.SAVES, OLD_RECEIPTS, ".DELIVERED", "delivered.json", finish.SAID, finish.FOR_SMD):
            at = home / name
            shutil.rmtree(at) if at.is_dir() else at.unlink(missing_ok=True)
        self.filings = [held[i] for i in named]
        self.home = home
        try:
            self.seat = SavedSeat(self.row, self.matter, home, {f["bytes"] for f in self.filings})
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Skip("saved_files_unread") from exc
        self.route = finish.Route(Record(Place(REPO, "", "", ops_home), self.row), self.seat)
        self.route.settings = {"ready_made": []}
        self._hand_back(kept / "filed")
        for path, text in ((ops_home / "inbox" / f"task-monitor-0-{self.row}.md", ""),
                           (home / AFTER_CLAIM, json.dumps({"requester": "", "read_to": CLAIMED, "sent": []}))):  # fmt: skip
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def _hand_back(self, bytes_at: Path) -> None:
        work, files = self.route.rec.work, []
        work.mkdir(parents=True)
        for n, f in enumerate(self.filings):
            path = work / f"{n} {f['kept']}"
            if not (bytes_at / f["kept"]).is_file():
                raise Skip("filed_bytes")
            shutil.copyfile(bytes_at / f["kept"], path)
            new = {"name": f["name"], "folder_name": f.get("folder_name")}
            files.append({"path": str(path)} | ({"file_id": self._base(f)} if f["kind"] == "version" else new))
        result = {"form": self.record["form"], "message": self.record["message"], "files": files}
        (work / "result.json").write_text(json.dumps(result), encoding="utf-8")

    def _base(self, f: dict[str, Any]) -> str:
        """The file it goes over, on the matter at the bytes the record says the work was made from."""
        fid = str(f["file_id"])
        copies = [p for p in (self.home / CASE_FILES).glob("* *") if p.name.partition(" ")[0] == fid]
        base = next((p for p in copies if _sha(p) == f["base_sha256"]), None)
        if base is None:
            raise Skip("base_not_kept")
        first_copy.keep(self.home, fid, f["base_sha256"])  # one saved before the record was kept has none
        there = self.seat.matters[self.matter]["files"].get(fid) or {"name": base.name.partition(" ")[2], "folder": ""}
        self.seat.holds(self.matter, fid, there["name"], there["folder"], base.read_bytes())
        return fid

    def later_drafts(self) -> set[str]:
        """What the code before refuses as a later draft of a file on the matter, as the finish says each."""
        live = [{"file_id": i, "name": p.name.partition(" ")[2]} for i, p in self.seat.copies.items()]
        found = [(f["name"], result_drafts.filed_as_new(f["name"], self.home, live)) for f in self.filings
                 if f["kind"] == "new"]  # fmt: skip
        return {f"WRONG: not saved: {name} is a later draft of {of['reference']}" for name, of in found if of}

    def saves(self) -> list[tuple[str, ...]]:
        out = []
        for w in self.seat.writes(landed=True):
            if w["op"] == "send_file":
                out.append(("new", w["sha256"], w["name"], w["folder_name"]))
            if w["op"] == "send_version":
                was = self.seat.matters[self.matter]["files"][w["file_id"]]["old"]
                out.append(("version", w["sha256"], w["file_id"], sha(was)))
        return sorted(out)

    def staged(self) -> list[tuple[str, ...]]:
        return sorted(
            ("new", f["sha256"], f["name"], str(f.get("folder_name") or "")) if f["kind"] == "new"
            else ("version", f["sha256"], str(f["file_id"]), f["base_sha256"]) for f in self.filings
        )  # fmt: skip

    def run(self) -> tuple[str, list[str]]:
        """(the ending's code, the codes of what differs)."""
        drafts = self.later_drafts()  # before the finish, from the same files
        try:
            code = self.route.finish()
        except Exception as exc:  # noqa: BLE001 - it raised where the code before staged: a difference
            code = f"raised_{type(exc).__name__}"
        told = {line.partition(", which is on the matter")[0] for line in self.route.sent_back().splitlines()}
        if code == "not_ready_to_save" and told and all(" is a later draft of " in line for line in told):
            code = LATER_DRAFT
        if drafts:
            quiet = not self.saves() and not self.seat.replies
            return code, [] if code == LATER_DRAFT and told == drafts and quiet else ["later_draft"]
        said = self.seat.deliveries.get(self.row, {})
        named = [sorted((f["sha256"], str(f.get("revises") or "")) for f in r.get("files") or [])
                 for r in (self.record, said)]  # fmt: skip
        same = {
            "ending": code == "delivered",
            "saves": self.saves() == self.staged() and not self.seat.repeated(),
            "reply": [r["message"] for r in self.seat.replies] == [self.record["message"].strip()],
            "named": said.get("form") == self.record["form"] and named[0] == named[1],
        }
        return code, [what for what, ok in same.items() if not ok]


def replay(saved: Path) -> tuple[str, bool | None]:
    """(one request's line, whether it matches: None when it was skipped). Its copy is gone when this returns."""
    if not ROW.fullmatch(saved.name):
        return "- skipped:not_a_request", None
    try:
        return _replayed(saved)
    except Exception as exc:  # noqa: BLE001 - its words may hold a path, so its type is all that is said
        return f"{saved.name} raised_{type(exc).__name__}", False


def _replayed(saved: Path) -> tuple[str, bool | None]:
    scratch = Path(tempfile.mkdtemp(prefix="replay-saved-"))
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(save.time, "sleep"):  # the fake seat shows nothing later than at once
                case = Case(saved, scratch)
                code, differs = case.run()
    except Skip as why:
        return f"{saved.name} skipped:{why}", None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)  # the client's files
    kinds = [s[0] for s in case.saves()]
    line = f"{saved.name} {code} saves={len(kinds)} new={kinds.count('new')} versions={kinds.count('version')}"
    return f"{line} staged={len(case.filings)}" + (f" differs={','.join(differs)}" if differs else ""), not differs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eight.tests.replay_saved")
    ap.add_argument("root", nargs="?", type=Path, default=Path.home() / "workrunner")
    root = ap.parse_args(argv).root
    ended = list[bool | None]()
    for saved in sorted(p.parents[1] for p in root.glob(f"*/{STAGED}/record.json")):
        line, matches = replay(saved)
        ended.append(matches)
        print(line, flush=True)
    match, differ, skipped = (ended.count(x) for x in (True, False, None))
    print(f"REPLAYED {match + differ} match={match} differ={differ} skipped={skipped}")
    return 1 if differ else 0 if match else 2


if __name__ == "__main__":
    raise SystemExit(main())
