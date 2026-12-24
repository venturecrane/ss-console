"""A finished request's row home on a client's ops workspace, read as the control lays one, for bench/save.py.

THREE KINDS OF ROW. ``control``: ``homes/<request id>/`` with its ``passes/<request id>.json``
(control/workspace/home.py), taken as it stands. ``old``: ``~/workrunner/<row>/`` (workrunner_adapters), put into the
control's own words here. ``job``: a row of the older job frame (its ``delivered.json`` names a job), which is no
request for a document: it is listed, and never saved.

WHAT AN OLD ROW HOLDS ONCE DELIVERED. No ``result.json`` and no ``staged/``, so neither is looked for: what was filed is
``finish/finish-filed.json`` (one entry a file), its bytes are the one file in ``checked/<its sha256>/``, and the reply
is ``message`` of ``finish/record-sent.json``, whose ``files`` say which one replaced a file. One never delivered, saved
only as a known-bad, still has its ``result.json``, and ``staged/`` when it got so far.

Delivery removes the old route's request, thread and rules (seat_home ``keep_as_delivered``). bench/saved_fill.py reads
again what the workspace still keeps of them. What is still not there is a GAP, by its code, and is never filled with an
empty one: a check that found no rule to break would pass. The checks a gap stops are not run (bench/unshown.py).

Nothing here prints, and every refusal is a code. No link is followed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from control.workspace import lead
from workrunner_adapters.finish_from import FINISH_FILED
from workrunner_adapters.handover_finish import MESSAGE_JSON, SENT
from workrunner_adapters.handover_staged import FINISH_HOME
from workrunner_adapters.result_check import CHECKED
from workrunner_adapters.seat_errors import shown_name

CONTROL, OLD, JOB = "control", "old", "job"
#: What of a row home the checks read (control/items, control/supervisor_inputs.py). Nothing else is taken.
FOLDERS = ("inputs", "thread", "case-files", "library", "prepared", "pages")
FILES = ("requester", "matter", "exhibits.json")
MARK = ".DELIVERED"
REQUEST = Path("inputs") / "request" / "request.txt"
THREAD = Path("inputs") / "request" / "thread.txt"
AFTER = Path("thread") / "after-claim.json"
PROFILE = Path("inputs") / "profile.json"
BETWEEN = "\n\n---\n\n"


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
    shelf_kinds: list[str] = field(default_factory=list)  # what its lead asked the Library for
    gaps: list[str] = field(default_factory=list)
    sources: dict[str, Any] = field(default_factory=dict)  # by input, where the case has it from: codes only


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
    if "job" in (read(home / "delivered.json", {}) or {}):
        return JOB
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


def shelf_kinds(home: Path) -> list[str]:
    """The Library folders laid out for the row, each named by the kind its lead asked for."""
    root = home / "library"
    return [d.name for d in sorted(root.iterdir()) if d.is_dir() and not d.is_symlink()] if root.is_dir() else []


def result_files(home: Path) -> list[Path]:
    """The finished files, for a count."""
    at = route(home)
    if at == OLD and (filed := _filed(home)):
        return [Path(_checked(home, f) or str(f.get("name") or "")) for f in filed]
    if at == JOB:
        entries: Any = list((read(home / "filed.json", {}) or {}).values())
    else:
        entries = (read(home / "result.json", {}) or {}).get("files")
    return [Path(str(e.get("name") or e.get("path") or "")) for e in entries or [] if isinstance(e, dict)]


# -- what the old route's finish left --------------------------------------------------------------------------


def _filed(home: Path) -> list[dict[str, Any]]:
    """Each file the finish filed, in the order it filed them."""
    held = read(home / FINISH_HOME / FINISH_FILED, {})
    entries = held.values() if isinstance(held, dict) else []
    return [e for e in entries if isinstance(e, dict) and e.get("sha256") and not e.get("in_flight")]


def _checked(home: Path, filed: Mapping[str, Any]) -> str:
    """The filed bytes, from ``home``: the one file in the folder named by their sha256. "" when it is not there."""
    named = str(filed.get("sha256") or "")
    folder = home / CHECKED / named
    if not re.fullmatch(r"[0-9a-f]{64}", named) or folder.is_symlink() or not folder.is_dir():
        return ""
    there = [p for p in folder.iterdir() if p.is_file() and not p.is_symlink()]
    return _inside(home, there[0].relative_to(home)) if len(there) == 1 else ""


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
    if at == JOB:
        raise NotSavable("a_job_row_is_not_a_document_request")
    sent = read(home / FINISH_HOME / SENT) if at == OLD else None
    raw = {} if sent else read(home / "result.json")
    if not isinstance(raw, dict):
        raise NotSavable("no_result")
    row = Row(home, at, delivered(home), result=_from_home(raw, home), listing=_listing(home), starting=starting)
    if not isinstance(row.result.get("files") or [], list):
        raise NotSavable("no_result")
    row.shelf_kinds = shelf_kinds(home)
    if at == CONTROL:
        _take_control(row)
    else:
        _take_old(row, kind, sent)
    _gaps(row)
    return row


def _take_control(row: Row) -> None:
    home, made = row.home, _pass(row.home).get("manifest")
    row.build = _from_home(read(home / "build.json", {}), home)
    row.row, row.reply = dict(read(home / "row.json", {})), str(row.result.get("message") or "")
    for f in row.result.get("files") or []:
        f["path"] = _inside(home, f.get("path"))
    if isinstance(made, dict):
        row.filed_shas = [str(i.get("sha256")) for i in made.get("items") or []]


def _take_old(row: Row, kind: str | None, sent: Any) -> None:
    home = row.home
    files = _finished(row, sent) if isinstance(sent, dict) else _never_delivered(row)
    matter = str((read(home / "staged" / "staged.json", {}) or {}).get("matter_id") or words(home / "matter").strip())
    if not matter and row.filed_shas:  # the finish files on a matter only (handover_finish ``_begin``): there was one
        matter, row.sources["matter"] = "matter", "by_its_filing_alone"
    row.result |= {"files": files, "form": lead._form(files, {}), "message": row.reply, "matter_id": matter}
    row.row = {"request_id": home.name, "matter_id": matter}
    row.build = _old_build(row, kind)


def _finished(row: Row, sent: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The files as they were filed, by the finish's own two records."""
    home, filed = row.home, _filed(row.home)
    row.reply, row.filed_shas = str(sent.get("message") or ""), [str(f["sha256"]) for f in filed]
    named = {str(f.get("sha256")): f for f in sent.get("files") or [] if isinstance(f, dict)}
    if set(named) - set(row.filed_shas):
        row.gaps.append("reply_names_a_file_filed_before")
    if not row.reply.strip():  # its lead wrote none, and the seat sent a sentence of its own, kept nowhere here
        row.gaps.append("reply_text")
    folders = {f["folder_id"]: f["folder"] for f in row.listing if f["folder"]}
    _not_yet_there(row, filed, named)
    pulled = {p.name.partition(" ")[0]: p for p in _pulled(home)}
    out = []
    for f in filed:
        path = _checked(home, f)
        name = str(f.get("name") or Path(path).name)
        suffix = Path(path).suffix
        name = name if name.casefold().endswith(suffix.casefold()) else name + suffix  # the case system drops it
        one: dict[str, Any] = {"path": path, "name": name}
        if revises := str(named.get(str(f["sha256"]), {}).get("revises") or ""):
            one["revises"] = revises
            if revises in pulled:
                one["base_sha256"] = sha(pulled[revises])
        elif f.get("folder_id"):
            where = folders.get(str(f["folder_id"]))  # its path where it is known: a reader is shown it
            one["folder"] = {"path": where} if where else {"id": str(f["folder_id"])}
        out.append(one)
    return out


def _not_yet_there(row: Row, filed: list[dict[str, Any]], named: Mapping[str, Any]) -> None:
    """The matter as it was before this filing: a listing read again after it holds the new files themselves, and each
    would be found to be its own earlier copy."""
    new = {str(f.get("file_id") or "") for f in filed if not (named.get(str(f["sha256"])) or {}).get("revises")}
    before = [f for f in row.listing if f["id"] not in new]
    row.sources["its_own_files_listed"], row.listing = len(row.listing) - len(before), before


def _pulled(home: Path) -> list[Path]:
    """The matter's files its lead opened, each ``<file id> <name>``."""
    return [p for p in sorted((home / "case-files" / "files").glob("* *")) if p.is_file() and not p.is_symlink()]


def _never_delivered(row: Row) -> list[dict[str, Any]]:
    """The files a lead said were its result, as they were held for the finish when it got so far."""
    filed, entries = _filings(row.home), row.result.get("files") or []
    row.reply = str((read(row.home / MESSAGE_JSON, {}) or {}).get("message") or row.result.get("message") or "")
    if filed and len(filed) != len(entries):
        raise NotSavable("result_and_filings_differ")
    return [_old_file(row, e, filed[n] if filed else {}) for n, e in enumerate(entries)]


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
    exhibits = {sha(p): p for p in sorted((row.home / "exhibits").glob("*/*.pdf")) if not p.is_symlink()}
    shelf = _shelf(row, kind)
    files = []
    for f in row.result["files"]:
        made = exhibits.get(sha(row.home / f["path"])) if f["path"] else None
        if made:
            about = {"sha256": sha(made), "mark": made.parent.name, "pages": page_count(made)}
            files.append({"name": f["name"], "exhibit": True, **about})
        else:
            files.append({"name": f["name"], "exhibit": False, **shelf})
    return {"files": files}


def page_count(pdf: Path) -> int:
    """How many pages it has; 0 when that cannot be read."""
    try:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner

        with pymupdf.open(str(pdf)) as doc:
            return len(doc)
    except Exception:  # noqa: BLE001 - the PDF library raises many types
        return 0


def _shelf(row: Row, kind: str | None) -> dict[str, Any]:
    """The papers its lead was laid: the slot's own kind's, or, where the lead asked for others, all it was laid. Which
    of several the document began as was recorded nowhere, and is not guessed."""

    def there(sub: str, kinds: Sequence[str]) -> list[str]:
        found = [p for k in kinds for p in sorted((row.home / "library" / k / sub).glob("*.docx"))]
        return [str(p.relative_to(row.home)) for p in found if not p.is_symlink()]

    def papers(kinds: Sequence[str]) -> list[str]:
        return [p for sub in ("base", "examples", "others") for p in there(sub, kinds)]

    began = _inside(row.home, row.starting) if row.starting else ""
    if row.starting and began not in papers(row.shelf_kinds):
        raise NotSavable("starting_is_not_on_the_shelf")
    own = Path(began).parts[1] if began else kind
    kinds = [own] if own in row.shelf_kinds and papers([own]) else row.shelf_kinds
    every, base, examples = papers(kinds), there("base", kinds), there("examples", kinds)
    row.sources["starting_example"] = "by_hand" if began else {0: "none_laid", 1: "one_laid"}.get(len(every), "")
    if len(every) == 1:
        began = every[0]
    if every and not began and any(not f.get("revises") for f in row.result["files"]):
        row.gaps.append("starting_example")
        row.sources["starting_example"] = "not_recorded"
    return {"examples": examples} | ({"base": base[0]} if base else {}) | ({"starting": began} if began else {})


def _gaps(row: Row) -> None:
    """What the checks need and the row home does not have. A folder the filing made is on no listing: its id is the
    fact there is, and saved_mail.matter lists it by that."""
    home, files = row.home, row.result.get("files") or []
    if any(not f.get("path") for f in files):
        raise NotSavable("result_file_missing")
    if row.filed_shas is not None and row.delivered_at:
        if sorted(row.filed_shas) != sorted(sha(home / f["path"]) for f in files):
            raise NotSavable("result_is_not_what_was_filed")
    for name, there in (
        ("request_text", bool(words(home / REQUEST).strip())),
        ("profile_lines", isinstance(read(home / PROFILE), list)),
    ):
        row.sources[name] = "row" if there else "not_kept"
        row.gaps += [] if there else [name]
    if not row.listing or any(f["folder"] is None for f in row.listing):
        row.gaps.append("matter_listing")
    folders = [f.get("folder") or {} for f in files if not f.get("revises")]
    if not all(isinstance(f, dict) and (f.get("path") or f.get("same_as") or f.get("id")) for f in folders):
        row.gaps.append("folder_path")
    known = {f["folder_id"] for f in row.listing}
    row.sources["folders_known_by_id_alone"] = sum(bool(f.get("id")) and f["id"] not in known for f in folders)
    listed = {f["id"] for f in row.listing}
    if any(f.get("revises") and f["revises"] not in listed for f in files):
        row.gaps.append("revised_file_listing")
    copies = {p.name.partition(" ")[0] for p in _pulled(home)}
    if any(f.get("revises") and f["revises"] not in copies for f in files):
        row.gaps.append("revised_file")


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
        shutil.copy2(path, target)  # with its time: the Library papers' signer is the last one its lead asked for


__all__ = [
    "AFTER",
    "BETWEEN",
    "FINISH_FILED",
    "FINISH_HOME",
    "PROFILE",
    "REQUEST",
    "SENT",
    "THREAD",
    "NotSavable",
    "Row",
    "copy",
    "delivered",
    "iso",
    "page_count",
    "read",
    "result_files",
    "route",
    "rows",
    "sha",
    "shelf_kinds",
    "take",
    "taken",
    "words",
]
