"""The save and reply (``finish.Route.finish``) run on copies of this workspace's own saved requests, against the fake
seat: no model, no money, no network, no real seat. Codes and counts are printed, never a name or a word of anyone's.

    cd operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m eight.tests.replay_saved [<root>]

A saved request is a folder of ``<root>`` (``~/workrunner`` when none is given), in either of two shapes:

  the roles' own    ``saves/`` (the plan, the receipts, the record sent), since 2026-12-25. The Worker's own hand-back
                    (``<root>/../work/*/handover-<request>/result.json``) is finished again, with the documents it names
                    or, where those are gone, the copies set aside for the save (``from_staged=<n>``).
  the one before    ``staged/record.json``: the hand-back is rebuilt from what that code staged.

What is saved and said is held against the record. A line each, then the count. A line ends as a match, with
``differs=<what>``, or is ``skipped:<why>``. Exit 0: all replayed match; 1: one differs; 2: none could be replayed.

MATCHES, the roles' own: each file goes to the matter and folder recorded, as a new file or over the version recorded,
with its name and bytes; the same folders are made; and there is one reply, with the words and papers recorded. The one
before: every file saved is one the record staged, with its bytes, its name and folder or the version it goes over, and
the one reply is the record's; where the later-draft rule of that code (``result_drafts``) refuses a file, the only match
is the finish refusing the same files for that, and saving nothing: a save there is a difference.

NOT SHOWN BY IT, whichever the shape:
  the agents' judgment    no Lead, Worker or Checker runs: the last hand-back is taken as given, and whether it was
                          good work, or a page of theirs still leads to it, is not looked at. Nor are earlier tries.
  a ready-made run        a chronology, a litigation list: neither the run nor its ``accept`` is asked. In the roles' own
                          shape its judgment is taken as recorded, and the line says ``run=as_recorded``; one of the
                          shape before is skipped.
  a wrong matter          the matter is the one recorded, right or wrong. So is a file saved on a second matter, which
                          is taken to have been let through. The shape before has one matter and does not say which.
  the wrong folder of two of one name    a folder's id is not on record. One that was not listed and has no receipt of
                          being made is taken to have been there.
  who the reply goes to   the seat chooses that from its own row; the record names the request alone.
  the conversation        taken as read, with nothing new in it.
  the seat's own rules    the fake seat stands for them, and takes a large file whole (its three steps: test_large.py).
  what a request taught   the lasting preferences in a hand-back are not given to anyone.
  a request with no save  one closed with no reply, sent to SMD, or a scheduled run is not replayed."""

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
from eight.plumbing import AFTER_CLAIM, CASE_FILES, LISTING, STAGED, ready_made
from eight.plumbing.files import OF_MATTER
from eight.record import ROW, Place, Record
from eight.tests.plumbing.fake_seat import CLAIMED, FakeSeat, sha

REPO = Path(__file__).resolve().parents[3]
OLD = f"{STAGED}/record.json"  # what marks a request of the code before the roles' own save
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
    is never made up. ``matter`` is the one listed, and nothing is known of any other."""

    def __init__(self, row: str, matter: str, home: Path, sizes: set[int]) -> None:
        super().__init__()
        self.listed: list[dict[str, Any]] = _json(home / LISTING) if (home / LISTING).is_file() else []
        self.shas = _json(home / matter_copies.SHAS) if (home / matter_copies.SHAS).is_file() else {}
        self.copies = {p.name.partition(" ")[0]: p for p in sorted((home / CASE_FILES).glob("* *"), reverse=True)}
        self.own = matter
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

    def _id(self, what: str) -> str:
        return super()._id(f"replayed-{what}")  # never one the saved request names

    def _path(self, matter_id: str, folder: str) -> str:
        if folder not in self.matters[matter_id]["folders"]:
            return ""  # the top, or one whose name was not saved
        return self.matters[matter_id]["folders"][folder].get("path") or super()._path(matter_id, folder)

    def _op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        known = {str(f["id"]) for f in self.listed}
        got = super()._op_matter_listing(matter_id)
        if matter_id != self.own:
            return got
        return got | {"files": [*self.listed, *(f for f in got["files"] if f["id"] not in known)]}

    def _op_matter_folders(self, matter_id: str) -> dict[str, Any]:
        if matter_id != self.own:
            return super()._op_matter_folders(matter_id)
        if any(f.get("folderId") and "folder" not in f for f in self.listed):
            raise Skip("folders_not_saved")  # listed before a listing said its folders
        files = self._op_matter_listing(matter_id)["files"]
        held = [{"folderId": f.get("folderId"), "created": f.get("created")} for f in files]
        return super()._op_matter_folders(matter_id) | {"files": held}

    def _op_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        listed = self.listed if matter_id == self.own else []
        f = next((f for f in listed if str(f["id"]) == file_id), None)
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
    """One saved request, copied: its home on an invented workspace, the seat, and the hand-back in the Worker's folder.
    This one was staged by the code before the roles' own save; :class:`RolesCase` is one of theirs."""

    notes = ""  # what its line says beside the counts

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
        self._undone(home)
        self.filings = [held[i] for i in named]
        self.home = home
        try:
            self.seat = SavedSeat(self.row, self.matter, home, {f["bytes"] for f in self.filings})
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Skip("saved_files_unread") from exc
        self._opened(ops_home)
        self._hand_back(kept / "filed")

    @staticmethod
    def _undone(home: Path) -> None:
        """What the finish itself leaves, taken away: the request is as it was before it."""
        for name in (save.SAVES, ".DELIVERED", "delivered.json", finish.SAID, finish.FOR_SMD):
            at = home / name
            shutil.rmtree(at) if at.is_dir() else at.unlink(missing_ok=True)

    def _opened(self, ops_home: Path) -> None:
        """The request open on the workspace, its conversation read."""
        self.route = finish.Route(Record(Place(REPO, "", "", ops_home), self.row), self.seat)
        self.route.settings = {"ready_made": []}
        for path, text in ((ops_home / "inbox" / f"task-monitor-0-{self.row}.md", ""),
                           (self.home / AFTER_CLAIM, json.dumps({"requester": "", "read_to": CLAIMED, "sent": []}))):  # fmt: skip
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
        base = self._copy(fid, f["base_sha256"], "base_not_kept")
        first_copy.keep(self.home, fid, f["base_sha256"])  # one saved before the record was kept has none
        there = self.seat.matters[self.matter]["files"].get(fid) or {"name": base.name.partition(" ")[2], "folder": ""}
        self.seat.holds(self.matter, fid, there["name"], there["folder"], base.read_bytes())
        return fid

    def _copy(self, fid: str, sha256: str, gone: str) -> Path:
        """The copy fetched of a file of the matter, at those bytes; skipped as ``gone`` when there is none."""
        copies = [p for p in (self.home / CASE_FILES).glob("* *") if p.name.partition(" ")[0] == fid]
        if (found := next((p for p in copies if _sha(p) == sha256), None)) is None:
            raise Skip(gone)
        return found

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

    def finished(self) -> tuple[str, set[str]]:
        """(the ending's code, what the Worker was sent back for)."""
        try:
            code = self.route.finish()
        except Exception as exc:  # noqa: BLE001 - it raised where the finish on record did not: a difference
            code = f"raised_{type(exc).__name__}"
        told = {line.partition(", which is on the matter")[0] for line in self.route.sent_back().splitlines()}
        if code == "not_ready_to_save" and told and all(" is a later draft of " in line for line in told):
            code = LATER_DRAFT
        return code, told

    def run(self) -> tuple[str, list[str]]:
        """(the ending's code, the codes of what differs)."""
        drafts = self.later_drafts()  # before the finish, from the same files
        code, told = self.finished()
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


def _said(record: dict[str, Any]) -> dict[str, Any]:
    """A record as two are compared: a key left out, as code before the key was, is the same as an empty one."""
    return {k: [_said(x) if isinstance(x, dict) else x for x in v] if isinstance(v, list) else v
            for k, v in record.items() if v}  # fmt: skip


class RolesCase(Case):
    """One request the roles made: their own hand-back finished again, held against the plan and the record kept."""

    def __init__(self, saved: Path, scratch: Path) -> None:
        self.row, ops_home, was = saved.name, scratch / "home", saved.resolve().parents[1]
        self.home, kept = ops_home / "workrunner" / self.row, scratch / "staged"
        if not all((saved / name).is_file() for name in (save.PLAN, save.SENT, "delivered.json")):
            raise Skip("not_delivered")
        worked = [p.parent for p in sorted((was / "work").glob(f"*/handover-{self.row}/result.json"))]
        if not worked:
            raise Skip("hand_back_gone")
        try:
            shutil.copytree(saved, self.home, ignore_dangling_symlinks=True)
            if (self.home / STAGED).is_dir():
                shutil.move(self.home / STAGED, kept)
            plan, self.record = _json(self.home / save.PLAN), _json(self.home / save.SENT)
            self.made = sorted(str(_json(p)["name"]) for p in (self.home / save.SAVES).glob("receipt-folder-*.json"))
            self.filings = [{"matter_id": plan.get("matter_id"), **f} for f in plan["files"]]  # one for all, at first
            self.accepted = {k: v for k, v in plan["accepted"].items() if k not in ("attach", "left")}
            state = was / "state" / "monitor" / "eight" / self.row / "state.json"
            tasks = _json(state).get("tasks") if state.is_file() else None
            of = self.home / OF_MATTER
            listed = of.read_text(encoding="utf-8") if of.is_file() else ""
            result = _json(worked[0] / "result.json")
            self._undone(self.home)
            self.seat = SavedSeat(self.row, listed, self.home, {f["bytes"] for f in self.filings})
            self._tasks(tasks, listed)
            self._on_matter(kept / "filed", result.get("attach"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Skip("saved_files_unread") from exc
        self._opened(ops_home)
        self.route.rec.state["tasks"] = self.tasks
        self._handed(result, worked[0], kept / "filed")
        if self.accepted or self.built or any((self.home / ready_made.FOLDER).glob("*.run")):
            self.notes += " run=as_recorded"

    def _tasks(self, tasks: list[str] | None, listed: str) -> None:
        """The seat's row, on the matter the agents read, and each task on the one its files were saved on."""
        papers, on = self.record.get("attach") or [], {str(f.get("task") or ""): f["matter_id"] for f in self.filings}
        self.tasks = tasks or sorted({str(f.get("task") or "") for f in [*self.filings, *papers]}) or [""]
        named = "" not in self.tasks
        matter = (listed if named else "") or next(iter(on.values()), "") or listed
        for n, m in enumerate(dict.fromkeys(m for m in (matter, *on.values()) if m and m != listed)):
            self.seat.add_matter(m, str(n + 2), "")
            self.seat.matters[m]["folders"] = {}  # its list is not among what is kept
        self.seat.add_row(self.row, matter_id=matter)
        self.built = [t for t, m in on.items() if m != matter]  # let through as its run's, or it was not saved there
        if named:
            asks = [{"id": t, "lane": "", "matter_id": on.get(t, matter) or None, "envelope": {"built": 1} if t in self.built else {}}
                    for t in sorted(self.tasks, key=self.built.__contains__)]  # fmt: skip
            self.seat.rows[self.row]["envelope"] = {"tasks": asks}

    def _on_matter(self, staged: Path, named: list[dict[str, Any]] | None) -> None:
        """What the save and the reply met on the client's side: the files revised and sent, at the bytes the work was
        made from, and the folders there was no need to make."""
        went = {p["file_id"]: p["sha256"] for p in self.record.get("attach") or []}
        for fid in {*went, *(p["file_id"] for p in named or [])}:
            copy = self._copy(fid, went[fid], "paper_not_kept") if fid in went else self.seat.copies.get(fid)
            if copy is None:
                continue
            name = copy.name.partition(" ")[2]
            name += ".pdf" if name == fid else ""  # fetched before any listing it has its id for a name; and it did go
            self._holds(self.seat.own, fid, name, copy)
        for f, sent in zip(self.filings, self.record["files"], strict=False):
            if f["file_id"]:
                base = self._copy(f["file_id"], f["base_sha256"], "base_not_kept")
                self._holds(f["matter_id"], f["file_id"], base.name.partition(" ")[2], base)
            elif self._found(f, sent):
                self._holds(f["matter_id"], sent["file_id"], f["name"], staged / Path(f["path"]).name)
            else:
                self._folder(f["matter_id"], f["folder_name"])

    def _found(self, f: dict[str, Any], sent: dict[str, Any]) -> bool:
        """Whether the save found these bytes on the matter already, and so sent nothing: its id was listed before it."""
        listed = f["matter_id"] == self.seat.own and any(str(x["id"]) == sent["file_id"] for x in self.seat.listed)
        return listed and not sent.get("revises")

    def _holds(self, matter: str, fid: str, name: str, at: Path) -> None:
        there = self.seat.matters[matter]["files"].get(fid) or {"folder": ""}
        self.seat.holds(matter, fid, name, there["folder"], at.read_bytes())

    def _folder(self, matter: str, name: str) -> None:
        """A receipt goes before every folder made, so one not listed and with no receipt was there, empty."""
        try:
            folder, missing = save._find(self.seat._op_matter_folders(matter), save._parts(name))
        except save.Stop:
            return
        for part in missing:
            if part in self.made:
                return
            new = self.seat._id("there")
            self.seat.matters[matter]["folders"][new] = {"name": part, "parent": folder}
            folder = new

    def _handed(self, result: dict[str, Any], was: Path, staged: Path) -> None:
        """The Worker's hand-back as it wrote it, its documents copied to where this request's folders now are."""
        work, gone = self.route.rec.work, 0
        work.mkdir(parents=True)
        for n, f in enumerate(result.get("files") or []):
            parts = Path(str(f.get("path") or "")).parts
            folder = next((x for x in (was.name, self.row) if x in parts), "")
            if not folder:
                raise Skip("document_outside")
            rest = parts[parts.index(folder) + 1 :]
            at = (work if folder == was.name else self.home).joinpath(*rest)
            source = was.joinpath(*rest) if folder == was.name else at
            if ".." in rest:
                raise Skip("document_outside")
            if not source.is_file():  # bin/ops-workspace-tidy keeps no PDF, and nothing large, for more than 14 days
                source, gone = staged / (Path(self.filings[n]["path"]).name if n < len(self.filings) else "-"), gone + 1
                if not source.is_file():
                    raise Skip("filed_bytes")
            if source != at:
                at.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, at)
            f["path"] = str(at)
        (work / "result.json").write_text(json.dumps(result), encoding="utf-8")
        self.notes += f" from_staged={gone}" if gone else ""

    def recorded(self) -> list[dict[str, Any]]:
        """Each file as it was sent: where to from the plan, and what from the record the reply was sent with."""
        out = []
        for f, sent in zip(self.filings, self.record["files"], strict=False):
            told = {"matter": f["matter_id"], "name": sent["name"], "bytes": sent["sha256"]}
            if sent.get("revises"):
                told |= {"kind": "version", "of": (sent["revises"], f["base_sha256"])}
            elif self._found(f, sent):
                told |= {"kind": "there", "of": (sent["file_id"], "")}
            else:
                told |= {"kind": "new", "folder": save._parts(f["folder_name"])}
            out.append(told)
        return out

    def replayed(self) -> list[dict[str, Any]]:
        """The same of the files in the replay's own record, from what the seat was sent."""
        writes = {w["file_id"]: w for w in self.seat.writes(landed=True) if w["op"] in ("send_file", "send_version")}
        out = []
        for f in self.seat.deliveries.get(self.row, {}).get("files") or []:
            w, fid = writes.get(f["file_id"]), f["file_id"]
            if w is None:
                on = next((m for m, held in self.seat.matters.items() if fid in held["files"]), "")
                out.append({"matter": on, "name": f["name"], "bytes": f["sha256"], "kind": "there", "of": (fid, "")})
                continue
            told = {"matter": w["matter_id"], "name": f["name"], "bytes": w["sha256"]}
            if w["op"] == "send_version":
                was = self.seat.matters[w["matter_id"]]["files"][fid]["old"]
                told |= {"kind": "version", "of": (fid, sha(was))}
            else:
                told |= {"kind": "new", "folder": save._parts(w["folder_name"])}
                landed = save._key(self.seat._path(w["matter_id"], w["folder_id"]))
                if landed[-len(told["folder"]) :] != save._key(w["folder_name"]):
                    told["folder"] = landed  # sent to another folder than the one it names
            out.append(told)
        return out

    def saves(self) -> list[tuple[str, ...]]:
        ops = {"send_file": "new", "send_version": "version"}
        return sorted((ops[w["op"]],) for w in self.seat.writes(landed=True) if w["op"] in ops)

    def run(self) -> tuple[str, list[str]]:
        verdict = {**self.accepted, "built": self.built}
        with mock.patch.object(finish.ready_made, "accept", lambda *_a: dict(verdict)):
            code, _told = self.finished()
        if code != "delivered":
            return code, ["ending"]
        want, got, differs = self.recorded(), self.replayed(), list[str]()
        sent = sum(f["kind"] != "there" for f in got)
        if not len(want) == len(got) == len(self.record["files"]) == len(self.filings) or sent != len(self.saves()):
            differs.append("saves:count")
        for a, b in zip(want, got, strict=False):
            differs += [f"saves:{k}" for k in sorted({*a, *b}) if a.get(k) != b.get(k)]
        if self.made != sorted(w["name"] for w in self.seat.writes(landed=True) if w["op"] == "make_folder"):
            differs.append("saves:folders_made")
        (reply, *more), now = self.seat.replies or [{}], self.seat.deliveries[self.row]
        old, new = _said(self.record), _said(now)
        differs += ["reply:count"] if more or not reply else []
        differs += ["reply:words"] if reply.get("message") != self.record["message"] else []
        differs += ["reply:papers"] if _said(reply).get("attach") != old.get("attach") else []
        for r in (old, new):  # a new file's id is the client's system's to give; the rest of each is held above or here
            r["files"] = [{k: v for k, v in f.items() if k != "file_id"} for f in r.get("files") or []]
        differs += [f"record:{k}" for k in sorted({*old, *new} - {"message", "attach"}) if old.get(k) != new.get(k)]
        return code, list(dict.fromkeys(differs))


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
                case = (Case if (saved / OLD).is_file() else RolesCase)(saved, scratch)
                code, differs = case.run()
    except Skip as why:
        return f"{saved.name} skipped:{why}", None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)  # the client's files
    kinds = [s[0] for s in case.saves()]
    line = f"{saved.name} {code} saves={len(kinds)} new={kinds.count('new')} versions={kinds.count('version')}"
    line = f"{line} staged={len(case.filings)}{case.notes}"
    return line + (f" differs={','.join(differs)}" if differs else ""), not differs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m eight.tests.replay_saved",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("root", nargs="?", type=Path, default=Path.home() / "workrunner")
    root = ap.parse_args(argv).root
    ended = list[bool | None]()
    for saved in sorted({p.parents[1] for name in (OLD, save.PLAN, save.SENT) for p in root.glob(f"*/{name}")}):
        line, matches = replay(saved)
        ended.append(matches)
        print(line, flush=True)
    match, differ, skipped = (ended.count(x) for x in (True, False, None))
    print(f"REPLAYED {match + differ} match={match} differ={differ} skipped={skipped}")
    return 1 if differ else 0 if match else 2


if __name__ == "__main__":
    raise SystemExit(main())
