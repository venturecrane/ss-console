"""The new save and reply (``finish_new.py``) against today's, on copies of this workspace's own delivered requests: no model, no network, no
seat. Counts and codes are printed, never a name, a matter or a word of anyone's.

    cd operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m eight.tests.compare_saved \
        --home ~/workrunner --scratch <empty folder outside it>

Side A is a copy of the saved home, its finish taken away. Side B is an empty home laid by ``plumbing/files.py`` from a
seat that answers only out of that case's saved files. The Worker's hand-back is rebuilt from what was staged; today's
``stage_result`` is run on A, and the new finish, whole, on B. What each would save (every file, its folder, its bytes,
the version it goes over) and say (the reply and the files its record names) is compared. Nothing under ``--home`` is written, and each case's copies are deleted once it is
compared. Exit 0: nothing differs, and an answer, a new document and a revision were each compared; 1: something
differs; 2: a kind was not compared; 3: refused to start.

NOT COMPARED: the conversation (a delivered request's ``inputs/`` are deleted at delivery, so it cannot be laid again)
and a chronology (its measured run is no part of a lay-out; nor is any ``accept`` asked). A new file's folders are the ones the saved listing names,
so an empty folder is unknown to both sides alike."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from records_contract import first_copy

from workrunner_adapters import handover_from_worker, handover_staged, matter_copies, result_bar, result_check
from workrunner_adapters import handover_finish, row_tools
from workrunner_adapters.dry_sitting import FINISH

from eight import finish, finish_new
from eight.plumbing import AFTER_CLAIM, CASE_FILES, LISTING, Row, files, take
from eight.record import Place, Record

REPO = Path(__file__).resolve().parents[3]
KINDS = {"answer": "answer", "new_document": "new document", "revision": "revision"}
#: What a finished request leaves that would end ``stage_result`` early, carry an old answer in, or pass for a new one.
LEFT = (handover_staged.FINISH_HOME, result_check.CHECKED, result_check.CHECK_JSON, handover_from_worker.RESTAGE,
        handover_finish.MESSAGE_JSON, handover_finish.STAGE_LOCK, matter_copies.SHAS, matter_copies.WAITS)  # fmt: skip


class NotComparable(BaseException):  # so nothing that forgives an error takes it for an answer
    """This case cannot be replayed from what was saved; its code says why (a seat call's own name, for one)."""


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Replay:
    """The seat of one saved case, through both doors: ``call`` for the plumbing, itself for today's code. It answers a
    read from the case's own files, keeps what else it was asked, sends nothing, and raises for all it cannot answer."""

    def __init__(self, owed_id: str, matter_id: str, listed: list[dict[str, Any]] | None, shas: dict[str, Any]) -> None:
        self.row = {"id": owed_id, "matter_id": matter_id, "envelope": {}}
        self.listed, self.shas = listed, shas
        self.held: dict[str, Path] = {}  # each fetched file's saved copy, by its id
        self.sent, self.record = list[dict[str, Any]](), dict[str, Any]()  # what the new code gave it to save and say
        self.plain = {"handover_row": {"row": self.row}, "handover_stage": {"staged": True}}
        self.plain |= {
            "handover_answered": {"answered": False},
            "answer_thread": {"requester": "", "messages": [], "sent": []},
        }
        self.plain |= {} if listed is None else {"matter_listing": {"files": listed}}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op in self.plain:
            return {"ok": True, **json.loads(json.dumps(self.plain[op]))}
        answer = getattr(self, f"_{op}", None)
        if answer is None or (op == "matter_folders" and self.listed is None):
            raise NotComparable(op)
        return {"ok": True, **answer(**args)}

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        return self(op, args)

    def _matter_folders(self, **_: Any) -> dict[str, Any]:
        rows = self.listed or []
        if any(f.get("folderId") and "folder" not in f for f in rows):
            raise NotComparable("matter_folders")  # listed before a listing said its folders
        paths = {str(f["folderId"]): str(f["folder"]) for f in rows if f.get("folderId") and f.get("folder")}
        return {"folders": [{"id": i, "name": p.rsplit("/", 1)[-1], "path": p} for i, p in paths.items()],
                "files": [{"folderId": f.get("folderId"), "created": f.get("created")} for f in rows]}  # fmt: skip

    def _pull_files(self, files: dict[str, str], dest: str | Path, **_: Any) -> dict[str, Any]:
        if set(files) - set(self.held):
            raise NotComparable("pull_files")
        for fid, name in files.items():
            shutil.copyfile(self.held[fid], Path(dest) / name)
        return {"sha256": {fid: _sha(self.held[fid]) for fid in files}, "created": {}, "failed": {}}

    def _read_sha(self, file_id: str, **_: Any) -> dict[str, Any]:
        f = next((f for f in self.listed or [] if str(f.get("id")) == file_id), {})
        where = {"version": "1", "folder_id": str(f.get("folderId") or ""), "name": str(f.get("name"))}
        if made := next((s for s in reversed(self.sent) if s["file_id"] == file_id), None):
            return {"sha256": made["sha256"], **where}
        if file_id in self.held:
            return {"sha256": _sha(self.held[file_id]), **where}
        kept = self.shas.get(file_id)
        if not kept or not f.get("modified") or kept.get("version") != f"{f.get('size')}|{f['modified']}":
            raise NotComparable("read_sha")
        return {"sha256": kept["sha256"], **where}

    def _make_folder(self, name: str, parent_id: str, **_: Any) -> dict[str, Any]:
        return {"folder_id": f"{parent_id}/{name}"}

    def _send_file(self, name: str, folder_id: str, folder_name: str, path: str, **_: Any) -> dict[str, Any]:
        fid, data = f"new-{len(self.sent)}", Path(path)
        self.sent.append(
            {"kind": "new", "file_id": fid, "name": name, "folder_name": folder_name, "sha256": _sha(data)}
        )
        row = {"id": fid, "name": name, "ext": "", "size": data.stat().st_size, "folderId": folder_id}
        self.plain["matter_listing"]["files"] = [*self.plain["matter_listing"]["files"], row]
        return {"folder_id": folder_id}

    def _send_version(self, file_id: str, name: str, path: str, **_: Any) -> dict[str, Any]:
        base = _sha(self.held[file_id])
        self.sent.append(
            {"kind": "version", "file_id": file_id, "name": name, "base_sha256": base, "sha256": _sha(Path(path))}
        )
        return {}

    def _handover_deliver(self, record: dict[str, Any]) -> dict[str, Any]:
        self.record = record
        return {"delivered": True, "already": False, "reply": "sent"}


@dataclass
class Case:
    """One saved request, copied: side A's home, side B's, their seat, and the hand-back rebuilt from what was staged."""

    a: Path
    b: Path
    seat: Replay
    result: dict[str, Any]


def opened(a: Path, listed: list[dict[str, Any]] | None, scratch: Path) -> Case:
    """The case in ``a``, its finish taken away and its hand-back rebuilt."""
    kept = scratch / "staged"
    try:
        shutil.move(a / handover_staged.OUT, kept)
        record, manifest = _json(kept / "record.json"), _json(kept / FINISH)
        shas = _json(a / matter_copies.SHAS) if (a / matter_copies.SHAS).is_file() else {}
        measured = "chronology" in record or bool(result_bar.runs(a))
    except (OSError, ValueError) as exc:
        raise NotComparable("saved_files_unread") from exc
    if measured:
        raise NotComparable("ready_made_run")
    if record.get("form") not in KINDS or manifest.get("lane") != "handover":
        raise NotComparable("form")
    for p in [*(a / name for name in LEFT), *a.glob(f"{handover_staged.FINISH_HOME}-cut-*")]:
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    filings, _unheld = handover_staged.named_filings(record, manifest["filings"])
    if len(filings) != len(record.get("files") or []):
        raise NotComparable("filing_cut_short")  # some of it was filed by an earlier try, its bytes not kept here
    handed = []
    for f in filings:
        path = kept / "filed" / f["kept"]
        if not path.is_file():
            raise NotComparable("filed_bytes")
        new = {"name": f["name"], "folder_name": f.get("folder_name")}
        handed.append({"path": str(path)} | ({"file_id": f["file_id"]} if f["kind"] == "version" else new))
    result = {"form": record["form"], "answer": record.get("answer") or [], "files": handed}
    result |= {"message": record["message"]} if "message" in record else {}
    return Case(
        a,
        scratch / "b" / "workrunner" / a.name,
        Replay(a.name, str(manifest.get("matter_id") or ""), listed, shas),
        result,
    )


def names(listed: list[dict[str, Any]], ids: set[str], scratch: Path) -> tuple[dict[str, str], bool]:
    """The name today's fetch gives each file, by its id, and whether the standalone one gives every one the same.
    ``_shown`` reads the listing again for each file, so each is asked with only its own rows in it, every one of them
    where an id is listed twice."""
    rows: dict[str, list[dict[str, Any]]] = {fid: [] for fid in sorted(ids)}
    for f in listed:
        rows.setdefault(str(f.get("id")), []).append(f)
    home, today, same = scratch / "names", dict[str, str](), True
    (home / LISTING).parent.mkdir(parents=True)

    def seat(_op: str, args: dict[str, Any]) -> dict[str, Any]:
        today.update(args["files"])
        return {"ok": True, "sha256": {}, "failed": {}}

    for fid, own in rows.items():
        (home / LISTING).write_text(json.dumps(own), encoding="utf-8")
        row_tools.fetch(seat, home, {"matter_id": "any"}, [fid])
        same = files._shown(home, fid) == today[fid] and same
    return today, same


def fetched(home: Path) -> dict[str, list[Path]]:
    """Every fetched file in ``home``, by its id."""
    out: dict[str, list[Path]] = {}
    for p in sorted((home / CASE_FILES).glob("* *")):
        out.setdefault(p.name.partition(" ")[0], []).append(p)
    return out


def lay(case: Case) -> None:
    """Side B: the matter listed and its files fetched by the standalone tool's own functions."""
    row = Row(case.a.name, "", "", "", matter_id=case.seat.row["matter_id"])
    if (case.seat.listed is not None or case.seat.held) and not row.matter_id:
        raise NotComparable("no_matter")
    case.b.mkdir(parents=True)
    if case.seat.listed is not None:
        files.listing(case.seat, case.b, row, lambda _line: None)
    if case.seat.held:
        files.fetch(case.seat, case.b, row, list(case.seat.held), lambda _line: None)


def staged(case: Case) -> dict[str, Any]:
    """Side A: today's ``stage_result``, and everything of what it would save and say that is compared."""
    home, seat = case.a, case.seat
    try:
        end = handover_from_worker.stage_result(seat, home, seat.row["id"], case.result, check=finish.ready_to_save)
    except Exception as exc:  # noqa: BLE001 - one side raising where the other does not is a difference
        end = f"raised_{type(exc).__name__}"
    if not (home / result_check.CHECK_JSON).is_file():
        raise NotComparable("check_not_written")
    if end != handover_staged.ENDING:
        return {"ending": "refused"}
    record = _json(home / handover_staged.OUT / "record.json")
    held = _json(home / handover_staged.OUT / FINISH)["filings"]
    return {"ending": "saved", "saves": sorted(_save(**f) for f in held), **_said(record)}


def anew(case: Case) -> dict[str, Any]:
    """Side B: the new save and reply whole, from the Worker's hand-back to the reply, its sends kept and not sent."""
    ops_home = case.b.parent.parent
    route = finish_new.Route(Record(Place(REPO, "", "", ops_home), case.b.name), case.seat)
    route.settings = {"ready_made": []}  # no run was made, so none is judged
    route.rec.work.mkdir(parents=True)
    handed = []
    for n, f in enumerate(case.result["files"]):
        path = route.rec.work / f"{n} {Path(f['path']).name}"
        shutil.copyfile(f["path"], path)
        handed.append({**f, "path": str(path)})
    (route.rec.work / "result.json").write_text(json.dumps({**case.result, "files": handed}), encoding="utf-8")
    for at, text in ((ops_home / "inbox" / f"task-monitor-0-{case.b.name}.md", ""),
                     (take._record(case.b) / take.ROUTE, take.STANDALONE),
                     (case.b / AFTER_CLAIM, json.dumps({"requester": "", "read_to": "0", "messages": [], "sent": []}))):  # fmt: skip
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text, encoding="utf-8")
    try:
        code = route.finish()
    except Exception as exc:  # noqa: BLE001 - as on the other side
        code = f"raised_{type(exc).__name__}"
    if code != "delivered":
        return {"ending": "refused"}
    return {"ending": "saved", "saves": sorted(_save(**f) for f in case.seat.sent), **_said(case.seat.record)}


def _save(kind: str, sha256: str, name: str, folder_name: str = "", file_id: str = "", base_sha256: str = "",
          **_: Any) -> list[str]:  # fmt: skip
    """One file as it is saved. A version keeps the name the client's file has, whatever the Worker's copy is called."""
    return [kind, sha256, *((name, folder_name) if kind == "new" else (file_id, base_sha256))]


def _said(record: dict[str, Any]) -> dict[str, Any]:
    """The reply, and each file as its record names it; a new file's id is each side's own."""
    named = [[f["sha256"], f["bytes"], str(f.get("revises") or "")] for f in record["files"]]
    return {"form": record["form"], "reply": record.get("message"), "named": sorted(named)}


def compare(saved: Path, scratch: Path, seen: Counter[str]) -> tuple[str, list[str]]:
    """(the case's kind, the codes of what differs); raises :class:`NotComparable`. ``seen`` counts what was looked at."""
    a, listed = scratch / "a" / saved.name, None
    try:  # links followed, so that no copy leads back into the saved home
        shutil.copytree(saved, a, ignore_dangling_symlinks=True)
        listed = _json(a / LISTING) if (a / LISTING).is_file() else None
    except (OSError, ValueError) as exc:
        raise NotComparable("saved_files_unread") from exc
    here = fetched(a)
    today, same = names(listed or [], set(here), scratch)  # of every saved listing, whatever else can be compared
    seen["names"] += len(today)
    if not same:
        return "", ["shown_name"]
    case = opened(a, listed, scratch)
    revised, out = {f["file_id"] for f in case.result["files"] if f.get("file_id")}, list[str]()
    for fid, copies in here.items():  # one laid before the listing last changed has a name neither would give now
        if now := [p for p in copies if p.name == today[fid]]:
            case.seat.held[fid] = now[0]
            first_copy.keep(case.a, fid, _sha(now[0]))  # one saved before the record was kept has none
        elif fid in revised:
            raise NotComparable("named_by_an_older_listing")
        else:
            seen["left out"] += 1
    if revised - set(case.seat.held):
        raise NotComparable("pull_files")  # its base was laid some other way, and that is gone
    try:
        lay(case)
    except Exception as exc:  # noqa: BLE001 - the standalone tool could not lay what today's did
        return case.result["form"], [f"lay_raised_{type(exc).__name__}"]
    seen["fetched"] += len(case.seat.held)
    if case.seat.listed is not None:
        same = (case.b / LISTING).is_file() and (case.a / LISTING).read_bytes() == (case.b / LISTING).read_bytes()
        out += [] if same else ["listing"]
    theirs = {fid: [(p.name, _sha(p)) for p in ps] for fid, ps in fetched(case.b).items()}
    if theirs != {fid: [(p.name, _sha(p))] for fid, p in case.seat.held.items()}:
        out.append("fetched")
    ours, new = staged(case), anew(case)
    out += [k for k in {**ours, **new} if ours.get(k) != new.get(k)]
    if not out and ours["ending"] != "saved":
        raise NotComparable("refused_on_both_sides")  # nothing was staged, so nothing of the save was compared
    return case.result["form"], out


def run(home: Path, scratch: Path) -> int:
    kinds, why, seen, differ, undelivered = Counter[str](), Counter[str](), Counter[str](), list[str](), 0
    for saved in sorted(p for p in home.iterdir() if (p / handover_staged.OUT / "record.json").is_file()):
        if not (saved / "delivered.json").is_file():  # still in flight: never touched
            undelivered += 1
            continue
        at = Path(tempfile.mkdtemp(dir=scratch))
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                kind, found = compare(saved, at, seen)
        except NotComparable as exc:
            why[str(exc)] += 1
            continue
        finally:
            shutil.rmtree(at)  # the client's files
        kinds[kind] += 1
        differ += [f"differs {saved.name}: {', '.join(found)}"] if found else []
    lost = sum(why.values())
    print(f"compared {sum(kinds.values())}, differ {len(differ)}, skipped {undelivered + lost} "
          f"(not delivered {undelivered}, not comparable {lost})")  # fmt: skip
    for form, said in KINDS.items():
        print(f"{said}: {f'{kinds[form]} compared' if kinds[form] else 'not compared'}")
    print(f"listed names: {seen['names']}, fetched files: {seen['fetched']}, "
          f"left out, named by an older listing: {seen['left out']}")  # fmt: skip
    for line in [*(f"not comparable: {code} {n}" for code, n in sorted(why.items())), *differ]:
        print(line)
    return 1 if differ else 0 if all(kinds[form] for form in KINDS) else 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eight.tests.compare_saved")
    ap.add_argument("--home", required=True, type=Path)
    ap.add_argument("--scratch", required=True, type=Path)
    a = ap.parse_args(argv)
    home, scratch = a.home.resolve(), a.scratch.resolve()
    if not home.is_dir() or home == scratch or home in scratch.parents or scratch in home.parents:
        ap.exit(3, "refused: --home must be a folder, and --scratch outside it\n")
    if scratch.exists() and (not scratch.is_dir() or any(scratch.iterdir())):
        ap.exit(3, "refused: --scratch must be an empty folder\n")
    scratch.mkdir(parents=True, exist_ok=True)
    return run(home, scratch)


if __name__ == "__main__":
    raise SystemExit(main())
