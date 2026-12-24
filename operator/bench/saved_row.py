"""A finished request's row home on a client's ops workspace, read as the control lays one, for bench/save.py.

TWO ROUTES. ``control``: ``homes/<request id>/`` with its ``passes/<request id>.json`` (control/workspace/home.py),
taken as it stands. ``old``: ``~/workrunner/<row>/`` (workrunner_adapters), whose result, filings and Library folder
are put into the control's own words here. Delivery removes the old route's request and rules (seat_home
``keep_as_delivered``), so both have to be handed in again; what is still not there is a GAP, by its code, and is
never filled with an empty one: a check that found no rule to break would pass.

Nothing here prints, and every refusal is a code. No link is followed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bench.case import epoch
from control.workspace import lead
from workrunner_adapters.handover_finish import MESSAGE_JSON, SENT
from workrunner_adapters.handover_staged import FINISH_HOME
from workrunner_adapters.seat_errors import shown_name

CONTROL, OLD = "control", "old"
#: What of a row home the checks read (control/items, control/supervisor_inputs.py). Nothing else is taken.
FOLDERS = ("inputs", "thread", "case-files", "library", "prepared", "pages")
FILES = ("requester", "matter", "exhibits.json")
MARK = ".DELIVERED"
REQUEST = Path("inputs") / "request" / "request.txt"
THREAD = Path("inputs") / "request" / "thread.txt"
AFTER = Path("thread") / "after-claim.json"
PROFILE = Path("inputs") / "profile.json"
BETWEEN = "\n\n---\n\n"
_HEAD = re.compile(r"From: (?P<sender>.*)\nReceived: (?P<at>.*)\nSubject: (?P<subject>.*)\n\n")


class NotSavable(ValueError):
    """This row cannot be saved as asked. Its text is a code."""


@dataclass
class Row:
    """What a case is made of. Paths in ``result`` and ``build`` are from the row home."""

    home: Path
    route: str
    delivered_at: str | None
    result: dict[str, Any] = field(default_factory=dict)
    build: dict[str, Any] = field(default_factory=dict)
    row: dict[str, Any] = field(default_factory=dict)
    reply: str = ""
    listing: list[dict[str, Any]] = field(default_factory=list)
    filed_shas: list[str] | None = None  # as the filing recorded them; None: no record
    starting: str = ""
    gaps: list[str] = field(default_factory=list)


def read(path: Path, empty: Any = None) -> Any:
    """The JSON there; ``empty`` when nothing readable is."""
    if path.is_symlink():
        return empty
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


def words(path: Path) -> str:
    try:
        return "" if path.is_symlink() else path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


# -- which rows there are --------------------------------------------------------------------------------------


def _pass(home: Path) -> dict[str, Any]:
    return read(home.parent.parent / "passes" / f"{home.name}.json", {}) if home.parent.name == "homes" else {}


def route(home: Path) -> str:
    """Which route's row home this is; "" for a folder that is none."""
    if home.is_symlink() or not home.is_dir() or home.name.startswith("."):
        return ""
    if home.parent.name == "homes":
        return CONTROL if (home / "row.json").is_file() or _pass(home) else ""
    marks = ("result.json", "requester", "delivered.json", MARK)
    return OLD if any((home / m).is_file() for m in marks) else ""


def delivered(home: Path) -> str | None:
    """When the row was delivered, or None."""
    if route(home) == CONTROL:
        at = _pass(home).get("accepted")
        return iso(float(at)) if at else None
    held = read(home / "delivered.json")
    if isinstance(held, dict) and held.get("at"):
        return iso(float(held["at"]))
    day = words(home / MARK).strip()
    return f"{day}T00:00:00+00:00" if re.fullmatch(r"\d{4}-\d\d-\d\d", day) else None


def rows(root: Path) -> Iterator[Path]:
    for home in sorted(root.iterdir()):
        if route(home):
            yield home


def result_files(home: Path) -> list[Path]:
    """The finished files, for a count."""
    entries = (read(home / "result.json", {}) or {}).get("files")
    return [Path(str(e.get("name") or e.get("path") or "")) for e in entries or [] if isinstance(e, dict)]


# -- one row, in the control's words ---------------------------------------------------------------------------


def _inside(home: Path, said: Any) -> str:
    """The path from ``home``, when a real file of its own is there; else ""."""
    if not said:
        return ""
    path, root = home / str(said), home.resolve()
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        return ""
    return str(path.resolve().relative_to(root))


def _from_home(value: Any, home: Path) -> Any:
    """The same record with every path under ``home`` said from it."""
    if isinstance(value, dict):
        return {k: _from_home(v, home) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_home(v, home) for v in value]
    if isinstance(value, str):
        for root in (str(home), str(home.resolve())):
            if value.startswith(f"{root}/"):
                return value[len(root) + 1 :]
    return value


def _listing(home: Path) -> list[dict[str, Any]]:
    held = read(home / "case-files" / "listing.json", [])
    out = []
    for f in held if isinstance(held, list) else []:
        i = str(f.get("file_id") or f.get("id") or "") if isinstance(f, dict) else ""
        if i:
            more = {k: str(f.get(k) or "") for k in ("created", "updated")} | {
                "folder_id": str(f.get("folderId") or "")
            }
            where = f["folder"] if isinstance(f.get("folder"), str) else None  # None: listed before folders were
            out.append(
                {"id": i, "name": shown_name({**f, "id": i}), "size": int(f.get("size") or 0), "folder": where, **more}
            )
    return out


def take(home: Path, kind: str | None, starting: str = "") -> Row:
    """``kind``: the slot's, to find an old row's own shelf by. ``starting``: the paper of the shelf its document began
    as, by its path in the row home, as whoever read the row found it: the old route kept no record of it."""
    at = route(home)
    if not at:
        raise NotSavable("not_a_row_home")
    raw = read(home / "result.json")
    if not isinstance(raw, dict):
        raise NotSavable("no_result")
    row = Row(home, at, delivered(home), result=_from_home(raw, home), listing=_listing(home), starting=starting)
    if not isinstance(row.result.get("files") or [], list):
        raise NotSavable("no_result")
    (_take_control if at == CONTROL else _take_old)(row, kind)
    _gaps(row)
    return row


def _take_control(row: Row, _kind: str | None) -> None:
    home, made = row.home, _pass(row.home).get("manifest")
    row.build = _from_home(read(home / "build.json", {}), home)
    row.row, row.reply = dict(read(home / "row.json", {})), str(row.result.get("message") or "")
    for f in row.result.get("files") or []:
        f["path"] = _inside(home, f.get("path"))
    if isinstance(made, dict):
        row.filed_shas = [str(i.get("sha256")) for i in made.get("items") or []]


def _take_old(row: Row, kind: str | None) -> None:
    home, filed = row.home, _filings(row.home)
    sent = read(home / FINISH_HOME / SENT, {}) or {}
    said = [d.get("message") for d in (sent, read(home / MESSAGE_JSON, {}) or {}, row.result)]
    row.reply = next((str(s) for s in said if s), "")
    entries = row.result.get("files") or []
    if filed and len(filed) != len(entries):
        raise NotSavable("result_and_filings_differ")
    files = [_old_file(row, e, filed[n] if filed else {}) for n, e in enumerate(entries)]
    matter = str(read(home / "staged" / "staged.json", {}).get("matter_id") or words(home / "matter").strip())
    row.result |= {"files": files, "form": lead._form(files, {}), "message": row.reply, "matter_id": matter}
    row.row = {"request_id": home.name, "matter_id": matter}
    row.build = _old_build(row, kind)
    done = read(home / FINISH_HOME / "finish-filed.json", {}) or {}
    if done or sent:
        row.filed_shas = [str(r.get("sha256")) for r in done.values() if isinstance(r, dict) and not r.get("in_flight")]


def _filings(home: Path) -> list[dict[str, Any]]:
    """What the finish was given to file, each with its kept bytes."""
    from workrunner_adapters.dry_sitting import FINISH

    held = (read(home / "staged" / FINISH, {}) or {}).get("filings")
    return [f for f in held or [] if isinstance(f, dict)]


def _old_file(row: Row, entry: Mapping[str, Any], filing: Mapping[str, Any]) -> dict[str, Any]:
    kept = str(filing.get("kept") or "")
    path = _inside(row.home, f"staged/filed/{Path(kept).name}") if kept else _inside(row.home, entry.get("path"))
    name = str(entry.get("name") or filing.get("name") or Path(str(entry.get("path") or path)).name)
    out: dict[str, Any] = {"path": path, "name": name}
    revises = str(filing.get("file_id") or entry.get("file_id") or "")
    if revises:
        out["revises"] = revises
        if base := filing.get("base_sha256"):
            out["base_sha256"] = str(base)
        return out
    folder = str(entry.get("folder_name") or filing.get("folder_name") or "")
    leaf = folder.strip("/").casefold()
    paths = sorted({f["folder"] for f in row.listing if f["folder"]})
    whole = next((p for p in paths if leaf and leaf in (p.casefold(), p.rpartition("/")[2].casefold())), folder)
    return out | ({"folder": {"path": whole}} if whole else {})


def _old_build(row: Row, kind: str | None) -> dict[str, Any]:
    """The build record the old route did not keep: which files are exhibits, by the tool's own record, and the shelf
    the others are held against. What a new document began as is said by hand, unless the shelf holds one paper only."""
    held = _from_home(read(row.home / "exhibits.json", {}) or {}, row.home)
    exhibits = {str(e.get("sha256")): e for e in held.get("files") or [] if isinstance(e, dict)}
    shelf = _shelf(row, kind)
    files = []
    for f in row.result["files"]:
        made = exhibits.get(sha(row.home / f["path"])) if f["path"] else None
        if made:
            files.append({"name": f["name"], "exhibit": True, **{k: made.get(k) for k in ("sha256", "mark", "pages")}})
        else:
            files.append({"name": f["name"], "exhibit": False, **shelf})
    return {"files": files} | ({"cover": held["cover"]} if held.get("cover") else {})


def _shelf(row: Row, kind: str | None) -> dict[str, Any]:
    root = row.home / "library"
    kinds = [d.name for d in sorted(root.iterdir()) if d.is_dir() and not d.is_symlink()] if root.is_dir() else []
    own = kind if kind in kinds else kinds[0] if len(kinds) == 1 else ""
    if kinds and not own:
        row.gaps.append("library_shelf")

    def there(sub: str) -> list[str]:
        folder = root / own / sub
        found = sorted(folder.glob("*.docx")) if own and folder.is_dir() else []
        return [str(p.relative_to(row.home)) for p in found if not p.is_symlink()]

    base, examples = there("base"), there("examples")
    every = [*base, *examples]
    began = _inside(row.home, row.starting) if row.starting else every[0] if len(every) == 1 else ""
    if row.starting and began not in every:
        raise NotSavable("starting_is_not_on_the_shelf")
    if every and not began and any(not f.get("revises") for f in row.result["files"]):
        row.gaps.append("starting_example")
    return {"examples": examples} | ({"base": base[0]} if base else {}) | ({"starting": began} if began else {})


def _gaps(row: Row) -> None:
    """What the checks need and the row home does not have. A folder named by an id alone cannot be shown to be there."""
    home, files = row.home, row.result.get("files") or []
    if any(not f.get("path") for f in files):
        raise NotSavable("result_file_missing")
    if row.filed_shas is not None and row.delivered_at:
        if sorted(row.filed_shas) != sorted(sha(home / f["path"]) for f in files):
            raise NotSavable("result_is_not_what_was_filed")
    if not words(home / REQUEST).strip():
        row.gaps.append("request_text")
    if not isinstance(read(home / PROFILE), list):
        row.gaps.append("profile_lines")
    if not row.listing or any(f["folder"] is None for f in row.listing):
        row.gaps.append("matter_listing")
    known = {f["folder_id"] for f in row.listing if f["folder"]}
    folders = [f.get("folder") or {} for f in files if not f.get("revises")]
    if not all(isinstance(f, dict) and (f.get("path") or f.get("same_as") or f.get("id") in known) for f in folders):
        row.gaps.append("folder_path")
    listed = {f["id"] for f in row.listing}
    if any(f.get("revises") and f["revises"] not in listed for f in files):
        row.gaps.append("revised_file_listing")
    copies = {p.name.partition(" ")[0] for p in (home / "case-files" / "files").glob("* *") if not p.is_symlink()}
    if any(f.get("revises") and f["revises"] not in copies for f in files):
        row.gaps.append("revised_file")


# -- the thread and the matter, as a case has them -------------------------------------------------------------


def messages(home: Path) -> list[dict[str, Any]]:
    """The thread's messages, the request first, each once. A text that opens with no head is part of the one before."""
    found: list[dict[str, Any]] = []
    for path in (REQUEST, THREAD):
        text = words(home / path).strip()
        for part in text.split(BETWEEN) if text else []:
            head = _HEAD.match(f"{part}\n\n")
            if head is None and found:
                found[-1]["text"] += BETWEEN + part
            elif head is None:
                found.append({"sender": words(home / "requester").strip(), "received_at": "", "text": part})
            else:
                rest = part[head.end() :].strip()
                found.append(
                    {"sender": head["sender"], "received_at": head["at"], "subject": head["subject"], "text": rest}
                )
    later = (read(home / AFTER, {}) or {}).get("messages") or []
    found += [{k: str(m.get(k) or "") for k in ("sender", "received_at", "text")} for m in later if isinstance(m, dict)]
    return list({(m["sender"], m["received_at"], m["text"].strip()): m for m in found}.values())


def mail(home: Path, conversation: str, claimed_at: str) -> dict[str, Any]:
    """``mail.json``. A message whose time was not kept is put at the claim: it had arrived by then."""
    out = []
    for n, m in enumerate(messages(home), 1):
        try:
            epoch(m["received_at"])
        except ValueError:
            m["received_at"] = claimed_at
        sender = m["sender"] or "unknown"
        out.append({**m, "id": f"message-{n}", "sender": sender, "conversation_id": conversation})
    nobody = {"id": "message-0", "sender": "unknown", "received_at": claimed_at, "text": ""}
    return {"mailbox": "operator", "request": out[0] if out else nobody, "thread": out[1:]}


def heads(said: Mapping[str, Any]) -> tuple[str, str]:
    """(request.txt, thread.txt) of a ``mail.json`` handed in, as every route writes them."""

    def one(m: Mapping[str, Any]) -> str:
        head = f"From: {m['sender']}\nReceived: {m['received_at']}\nSubject: {m.get('subject') or ''}"
        return f"{head}\n\n{str(m['text']).strip()}"

    return one(said["request"]) + "\n", BETWEEN.join(one(m) for m in said.get("thread") or []) + "\n"


def matter(row: Row, into: Path) -> dict[str, Any]:
    """``matter.json``: the matter as it was listed to the request, a folder whose id was not listed under one of the
    case's own."""
    own = {f["folder"].strip("/"): f["folder_id"] for f in row.listing if f["folder"] and f["folder_id"]}
    ids: dict[str, str] = {}
    folders = []

    def folder(said: str | None) -> str:
        path = (said or "").strip("/")
        if path and path not in ids:
            up, _, name = path.rpartition("/")
            parent = folder(up)
            ids[path] = own.get(path) or f"folder-{len(ids) + 1}"
            folders.append({"id": ids[path], "name": name, "parent_id": parent})
        return ids.get(path, "")

    shas = {str(f["revises"]): str(f.get("base_sha256") or "") for f in row.result["files"] if f.get("revises")}
    held = {p.name.partition(" ")[0]: p for p in sorted((into / "case-files" / "files").glob("* *")) if p.is_file()}
    files = []
    for f in row.listing:
        one = {"id": f["id"], "name": f["name"], "folder_id": folder(f["folder"]), "size": f["size"]}
        one |= {k: f[k] for k in ("created", "updated") if f[k]}
        base, copy = shas.get(f["id"]), held.get(f["id"])
        if copy is not None and base in (None, "", sha(copy)):
            one["path"] = str(copy.relative_to(into.parent))
        elif base:
            one["sha256"] = base
        files.append(one)
    number = str(row.result.get("matter_id") or row.row.get("matter_id") or "matter")
    return {"matters": [{"id": number, "number": "", "title": "", "folders": folders, "files": files}]}


# -- the copy --------------------------------------------------------------------------------------------------


def _walk(folder: Path) -> Iterator[Path]:
    for entry in sorted(os.scandir(folder), key=lambda e: e.name):
        if entry.is_symlink():
            continue
        if entry.is_dir(follow_symlinks=False):
            yield from _walk(Path(entry.path))
        elif entry.is_file(follow_symlinks=False):
            yield Path(entry.path)


def taken(row: Row) -> list[Path]:
    """Every file of the row home that a case keeps."""
    home = row.home
    out = [
        p for name in FOLDERS if (home / name).is_dir() and not (home / name).is_symlink() for p in _walk(home / name)
    ]
    out += [home / n for n in FILES if (home / n).is_file() and not (home / n).is_symlink()]
    out += [home / f["path"] for f in row.result.get("files") or []]
    noes = read(home / "control" / "noes.json", [])
    if noes:  # a later read is told what the earlier ones found, and reads what changed since the last of them
        out.append(home / "control" / "noes.json")
        reads = [home / "control" / "supervisor" / "reads" / str(n) for n in range(len(noes))]
        out += [p for folder in reads if folder.is_dir() and not folder.is_symlink() for p in _walk(folder)]
    return list(dict.fromkeys(out))


def copy(files: Iterable[Path], home: Path, into: Path) -> None:
    for path in files:
        target = into / path.relative_to(home)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


__all__ = [
    "AFTER",
    "PROFILE",
    "REQUEST",
    "THREAD",
    "NotSavable",
    "Row",
    "copy",
    "delivered",
    "heads",
    "iso",
    "mail",
    "matter",
    "read",
    "result_files",
    "route",
    "rows",
    "sha",
    "take",
    "taken",
]
