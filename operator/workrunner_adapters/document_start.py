"""What each document the lead drafts began from, recorded by code in ``<row home>/build.json``: the one writer of it.

WHY (2026-12-23). Every document the firm's Operator makes is to come out in the firm's own format and the signing
attorney's own voice the first time, and the job runner's control holds a draft against the paper it began as. Until
now only the lead's own word said what that paper was. Code knows what it laid out (``row_tools library``,
library_lead.py's ``choice.json``) and can see which of those files a draft was made from, so code says it.

THE RECORD (version 1), every path under the row home:

    {"version": 1,
     "laid":  [{"asked", "slot", "folder", "listed", "signer", "signer_why",
                "starts": [{"set_type", "from", "sha256", "starting"}]}],
     "files": [{"name", "exhibit": false, "starting", "starting_sha256", "started", "tied", "examples", "base"}
             | {"name", "exhibit": true, "sha256", "mark", "pages"}],
     "cover": null, "cover_why": "no_cover_on_shelf"}

* ``laid``, by :func:`note_laid` on every ending of ``row_tools library`` that laid a slot out: for each kind of set,
  the paper a document of it starts from (:func:`start`), by ``FROM``: the signer's own example, the firm's, the
  firm's blank form, or none. ``others/`` is never a start. ``listed`` says whether the kind is in the registry;
  it gates nothing. ``signer_why`` is one of ``SIGNER_WHY``.
* ``files``, by :func:`bind` before the check runs (``row_tools check``, handover_from_worker): one entry for every
  file of the result. A drafted Word file's look (``LOOK_PARTS``, read by look_only's own reader) is compared with
  every Word file code laid in the row home; the best share at or above ``MATCH_SHARE`` is what it ``started`` from,
  a tie going to :func:`start`'s pick, then to the most body paragraphs shared. ``STARTED`` names every ending.
  Those endings are facts the control reports: nothing here holds or refuses work for any of them, and ``bind``
  never raises.
* ``cover``: the firm's exhibit cover is not yet taken from its shelf, so it is null with that reason.

Nothing of ours is put inside any of the firm's documents. ``replay`` (below) reads delivered rows, writes nothing,
calls no seat or model, and prints ids, counts and codes only.

    python -m workrunner_adapters.document_start replay <workrunner home>
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import sys
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from workrunner_adapters import look_only
from workrunner_adapters.seat_home import write_whole

VERSION = 1
BUILD, LOCK = "build.json", ".build.lock"
#: The parts compared: styles, theme, numbering, headers and footers, each read by look_only's reader, which leaves
#: out what the library's re-clean changes in them (look_only ``UNLOOKED``: a field's lock). Not ``word/settings.xml``,
#: left out whole: what the re-clean removes from it (look_only ``RESET``) look_only drops too, but every save
#: rewrites the rest of it (zoom, proofing state, revision ids). Not docProps, not customXml, not the body.
LOOK_PARTS = ("word/styles.xml", "word/theme/", "word/numbering.xml", "word/header", "word/footer")
#: The least share of look items another file must hold with a draft to be what it began from. Measured 2026-12-23:
#: a draft made from a file (its body rewritten, a style added, every revision id renumbered, saved again by another
#: program) holds 0.95 or more with it, on the repo's eight real Word forms (one firm's templates) and on the test kit
#: alike; two different files hold 0.48 or less on the forms (0.18 on the kit), a blank document 0.02 or less. The
#: line sits between the two.
MATCH_SHARE = Fraction(7, 10)
#: Where each start comes from, nearest first.
SIGNER, FIRM, FORM, ANY_ATTORNEY, NONE = "signer_example", "firm_example", "form", "attorney_example", "none"
FROM = (SIGNER, FIRM, FORM, ANY_ATTORNEY, NONE)
#: Why the signer is who it is: the matter's responsible attorney, named in the request, no attorney (the firm's
#: own), or the signer could not be read. library_choice ``FROM_MATTER``, ``FROM_REQUEST``, ``NOBODY``.
SIGNER_WHY = ("matter", "request", "none", "unread")
#: What a drafted file's entry says it began from.
MATCHED, NOT_MATCHED, REVISION, UNREADABLE, STALE = "matched", "not_matched", "revision", "unreadable", "stale"
STARTED = (MATCHED, NOT_MATCHED, NONE, REVISION, UNREADABLE, STALE)
NO_COVER = "no_cover_on_shelf"
#: The folders code lays Word files in, under the row home.
LAID_GLOBS = ("library/*/examples/*.docx", "library/*/base/*.docx", "library/*/others/*.docx",
              "library/*/candidates/*.docx", "inputs/examples/**/*.docx", "inputs/base/**/*.docx",
              "case-files/files/*.docx")  # fmt: skip
_SIGNER_TIERS = ("attorney", "attorney_any_set")  # operator_connector_sdk.library.pick ATTORNEY, ATTORNEY_ANY_SET
_FIRM_TIERS = ("firm", "firm_any_set", "other_set_type")


@dataclass(frozen=True)
class Start:
    """What a document of one kind of set starts from: a file in the slot's ``examples/`` or ``base/``, or none."""

    set_type: str | None
    source: str  # one of FROM
    sub: str = ""  # "examples" or "base"
    name: str = ""


# -- the pick ----------------------------------------------------------------------------------------------------


def _from(row: Mapping[str, Any]) -> str:
    from workrunner_adapters.seat_calls import library_whose, whose_word

    tier = str(row.get("tier") or "")
    if tier in _SIGNER_TIERS:
        return SIGNER
    if tier in _FIRM_TIERS:
        return FIRM
    return FIRM if library_whose(str(row.get("name") or "")) == whose_word(None) else ANY_ATTORNEY


def _rows(choice: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    got = choice.get(key)
    return [r for r in got if isinstance(r, dict) and r.get("name")] if isinstance(got, list) else []


def start(choice: Mapping[str, Any]) -> list[Start]:
    """The paper each kind of set in a slot starts from, by the slot's choice record (library_lead ``lay_out``): the
    signer's own example, else the firm's (of the kind of set, of none, of another kind), else the firm's blank form,
    else none. Each kind of set once, in the record's order; with nothing laid, one start of none."""
    examples, base = _rows(choice, "examples"), _rows(choice, "base")
    out: list[Start] = []
    for s in dict.fromkeys(r.get("set_type") for r in examples):
        ranked = sorted((r for r in examples if r.get("set_type") == s), key=lambda r: FROM.index(_from(r)))
        out.append(Start(s, _from(ranked[0]), "examples", str(ranked[0]["name"])))
    if not out:
        out = [Start(s, FORM, "base", str(next(r for r in base if r.get("set_type") == s)["name"]))
               for s in dict.fromkeys(r.get("set_type") for r in base)]  # fmt: skip
    return out or [Start(None, NONE)]


def listed(kind: str) -> bool:
    from workrunner_adapters.library_find import registry_keys

    return kind.partition(".")[0] in registry_keys()


def _why(choice: Mapping[str, Any], unread: bool) -> tuple[str | None, str]:
    raw = choice.get("attorney")
    who: Mapping[str, Any] = raw if isinstance(raw, dict) else {}
    source = str(who.get("source") or "none")
    name = str(who.get("name") or who.get("key") or "") or None
    return name, "unread" if unread or choice.get("signer_unread") else (source if source in SIGNER_WHY else "none")


# -- the record ---------------------------------------------------------------------------------------------------


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rel(home: Path, path: Path) -> str:
    return str(path.relative_to(home))


def read(home: Path) -> dict[str, Any]:
    """The record, or a new one where there is none or it is not in form."""
    try:
        got = json.loads((home / BUILD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        got = None
    if not isinstance(got, dict) or got.get("version") != VERSION:
        got = {}
    laid = [x for x in got.get("laid") or [] if isinstance(x, dict)]
    files = [x for x in got.get("files") or [] if isinstance(x, dict)]
    return {"version": VERSION, "laid": laid, "files": files, "cover": None, "cover_why": NO_COVER}


def _update(home: Path, change: Any) -> dict[str, Any]:
    """The record read, changed and written whole, under the row's lock, so two writers lose nothing."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / LOCK, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            record = change(read(home))
            write_whole(home / BUILD, json.dumps(record, indent=1, ensure_ascii=False))
            return record
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _laid_entry(home: Path, asked: str, kind: str, folder: Path, whose: Mapping[str, Any] | None,
                unread: bool) -> dict[str, Any]:  # fmt: skip
    from packs.law_ca.documents import chosen

    choice = chosen.read(folder / "examples") or {"attorney": dict(whose or {})}
    signer, why = _why(choice, unread)
    starts = []
    for s in start(choice):
        path = folder / s.sub / s.name if s.name else None
        there = path is not None and path.is_file()
        starts.append({"set_type": s.set_type, "from": s.source if there else NONE,
                       "sha256": _sha(path) if path and there else None,
                       "starting": _rel(home, path) if path and there else None})  # fmt: skip
    return {"asked": asked, "slot": kind, "folder": _rel(home, folder), "listed": listed(kind), "signer": signer,
            "signer_why": why, "starts": starts}  # fmt: skip


def _fresh(home: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """A drafted file's entry as the disk is now: one whose start is gone or changed is stale until bound again, and
    no path it names is one that is not there."""
    if entry.get("exhibit") is True:
        return entry
    began = entry.get("starting")
    out = dict(entry)
    if began and (not (home / began).is_file() or _sha(home / began) != entry.get("starting_sha256")):
        out |= {"starting": None, "starting_sha256": None, "started": STALE, "tied": False}
    out["examples"] = [p for p in entry.get("examples") or [] if (home / str(p)).is_file()]
    out["base"] = entry.get("base") if entry.get("base") and (home / str(entry["base"])).is_file() else None
    return out


def note_laid(home: Path, asked: str, slots: Sequence[tuple[str, Path]], whose: Mapping[str, Any] | None = None,
              *, unread: bool = False) -> list[str]:  # fmt: skip
    """After ``row_tools library`` laid ``slots`` out (each a kind and its folder): their starts recorded, each slot's
    entry replacing its last, and every file already bound made to agree with the disk. Prints, and returns, one
    line for each slot: the paper to start from, or that nothing was laid to start from."""
    try:
        news = [_laid_entry(home, asked, kind, folder, whose, unread) for kind, folder in slots]
    except Exception:  # noqa: BLE001 - the record is a fact beside the library, never a reason it fails
        return []

    def change(record: dict[str, Any]) -> dict[str, Any]:
        mine = {n["folder"] for n in news}
        record["laid"] = [x for x in record["laid"] if x.get("folder") not in mine] + news
        record["files"] = [_fresh(home, f) for f in record["files"]]
        return record

    try:
        _update(home, change)
    except Exception:  # noqa: BLE001 - the same: the files are laid out whatever the record says
        return []
    lines = [line for n in news for line in _said(home, n)]
    for line in lines:
        print(line)
    return lines


def _said(home: Path, entry: Mapping[str, Any]) -> list[str]:
    paths = list(dict.fromkeys(s["starting"] for s in entry["starts"] if s.get("starting")))
    if not paths:
        return [f"NOTHING LAID TO START FROM under {entry['slot']}"]
    if len(paths) == 1:
        return [f"START FROM {home / paths[0]}"]
    kinds = {p: [str(s["set_type"] or "any set").replace("_", " ") for s in entry["starts"] if s.get("starting") == p]
             for p in paths}  # fmt: skip
    return [f"START FROM {home / p} ({', '.join(kinds[p])})" for p in paths]


# -- what a draft began from ---------------------------------------------------------------------------------------


@dataclass
class _Look:
    items: Counter[str]
    paras: frozenset[str]


def look(data: bytes) -> _Look:
    """A Word file's look items: each top-level element of each part in ``LOOK_PARTS``, as canonical XML without its
    revision ids (look_only's reader), and its body paragraphs' words. Raises on a file code cannot open."""
    f = look_only._File(data)  # pyright: ignore[reportPrivateUsage] - the one Word reader, shared on purpose
    items: Counter[str] = Counter()
    for name, root in sorted(f.roots.items()):
        family = next((p for p in LOOK_PARTS if name.startswith(p)), None)
        if family is not None:
            items.update(f"{family}\0{look_only._xml(el)}" for el in root)  # pyright: ignore[reportPrivateUsage]
    body = f.roots.get(look_only.DOCUMENT)
    paras = [" ".join("".join(w).split()) for w in look_only._words(body)] if body is not None else []  # pyright: ignore[reportPrivateUsage]
    return _Look(items, frozenset(p for p in paras if p))


def share(a: _Look, b: _Look) -> Fraction:
    """How much of two files' look they hold in common: the items both hold over the items either holds."""
    union = sum((a.items | b.items).values())
    return Fraction(sum((a.items & b.items).values()), union) if union else Fraction(0)


def laid_files(home: Path) -> list[Path]:
    """Every Word file code laid in the row home, in one order."""
    return sorted(dict.fromkeys(p for g in LAID_GLOBS for p in sorted(home.glob(g)) if p.is_file()))


class _Shelf:
    """The laid files, each read once in a run."""

    def __init__(self, home: Path) -> None:
        self.home, self.files, self._read = home, laid_files(home), dict[Path, _Look | None]()

    def look(self, path: Path) -> _Look | None:
        if path not in self._read:
            try:
                self._read[path] = look(path.read_bytes())
            except (OSError, ValueError, KeyError, zipfile.BadZipFile, SyntaxError):
                self._read[path] = None
        return self._read[path]


def _picks(home: Path, laid: Iterable[Mapping[str, Any]]) -> list[Path]:
    return [home / s["starting"] for x in laid for s in x.get("starts") or [] if s.get("starting")]


def match(shelf: _Shelf, draft: Path, laid: Sequence[Mapping[str, Any]]) -> tuple[Path | None, str, bool]:
    """(what the draft began from, ``STARTED``, whether others shared its best share)."""
    if not shelf.files:
        return None, NONE, False
    try:
        mine = look(draft.read_bytes())
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, SyntaxError):
        return None, UNREADABLE, False
    scored = [(share(mine, got), p) for p in shelf.files if p.resolve() != draft.resolve() if (got := shelf.look(p))]
    best = max((s for s, _p in scored), default=Fraction(0))
    if best < MATCH_SHARE:
        return None, NOT_MATCHED, False
    top = [p for s, p in scored if s == best]
    picks = [p for p in _picks(shelf.home, laid) if p in top]
    if len(top) == 1 or picks:
        return (picks or top)[0], MATCHED, len(top) > 1
    body = {p: len(mine.paras & shelf.look(p).paras) for p in top}  # type: ignore[union-attr]
    return max(top, key=lambda p: body[p]), MATCHED, True


def _slot_of(home: Path, began: Path | None, laid: Sequence[Mapping[str, Any]]) -> Path | None:
    library = home / "library"
    if began is not None and began.is_relative_to(library):
        return library / began.relative_to(library).parts[0]
    if laid:
        return home / str(laid[0]["folder"])
    found = sorted(p for p in library.iterdir() if p.is_dir()) if library.is_dir() else []
    return found[0] if found else None


def _shelf_of(home: Path, folder: Path | None, began: Path | None) -> dict[str, Any]:
    examples = sorted((folder / "examples").glob("*.docx")) if folder else []
    base = sorted((folder / "base").glob("*.docx")) if folder else []
    first = began if began in base else (base[0] if base else None)
    return {"examples": [_rel(home, p) for p in examples], "base": _rel(home, first) if first else None}


def _exhibit(home: Path, path: Path) -> dict[str, Any] | None:
    from workrunner_adapters.records_rehearsal import pdf_pages

    marks = {
        p.parent.name: p
        for p in sorted(home.glob("exhibits/*/Exhibit *.pdf"))
        if p.name == f"Exhibit {p.parent.name}.pdf"
    }
    sha = _sha(path) if path.is_file() else ""
    for mark, pdf in marks.items():
        if sha and _sha(pdf) == sha:
            return {"exhibit": True, "sha256": sha, "mark": mark, "pages": pdf_pages(pdf) or 0}
    return None


def _src(home: Path, said: Any) -> Path:
    path = Path(str(said or ""))
    return path if path.is_absolute() else home / path


def _revises(f: Mapping[str, Any]) -> bool:
    """A new version of a file on the matter: what it began from is that file (result_check ``resolve``)."""
    return bool(f.get("file_id") or f.get("revises"))


def entries(home: Path, result: Mapping[str, Any], laid: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One entry for each file of ``result`` (its ``files``: ``path`` and, as the lead gave them, ``name``,
    ``file_id`` or ``revises``). Reads only."""
    shelf, out = _Shelf(home), []
    for f in [x for x in result.get("files") or [] if isinstance(x, dict)]:
        path = _src(home, f.get("path"))
        name = Path(str(f.get("name") or "")).name or path.name
        if (made := _exhibit(home, path)) is not None:
            out.append({"name": name, **made})
            continue
        if _revises(f):
            began, started, tied = None, REVISION, False
        else:
            began, started, tied = match(shelf, path, laid)
        out.append({"name": name, "exhibit": False, "starting": _rel(home, began) if began else None,
                    "starting_sha256": _sha(began) if began else None, "started": started, "tied": tied,
                    **_shelf_of(home, _slot_of(home, began, laid), began)})  # fmt: skip
    return out


def bind(home: Path, result: Mapping[str, Any]) -> dict[str, Any] | None:
    """``files`` rewritten whole for ``result``, one entry for each of its files. Never raises and never refuses: a
    record that cannot be made is left as it was, and the check that follows is the same either way. The record
    written, or None."""
    try:
        home = home.resolve()

        def change(record: dict[str, Any]) -> dict[str, Any]:
            record["files"] = entries(home, result, record["laid"])
            return record

        return _update(home, change)
    except Exception:  # noqa: BLE001 - a record that cannot be made is a fact for the control, never a refusal here
        return None


# -- replay -------------------------------------------------------------------------------------------------------


def _delivered(row: Path) -> dict[str, Any] | None:
    """A delivered row's result as it was filed (staged/staged.json, the bytes held in staged/filed/), or None."""
    try:
        staged = json.loads((row / "staged" / "staged.json").read_text(encoding="utf-8"))
        held = json.loads((row / "staged" / "held.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    kept = {str(h.get("sha256")): str(h.get("kept")) for h in held.values() if isinstance(h, dict)}
    files = [{"path": str(row / "staged" / "filed" / kept.get(str(f.get("sha256")), "")), "name": f.get("name"),
              **({"file_id": f.get("target")} if f.get("kind") == "version" else {})}
             for f in staged.get("files") or [] if isinstance(f, dict)]  # fmt: skip
    return {"files": files}


def _slots(row: Path) -> list[dict[str, Any]]:
    """Each slot's starts as code would record them now, read only."""
    from packs.law_ca.documents import chosen

    out = []
    for folder in sorted(p.parent for p in row.glob("library/*/examples")):
        out.append({"folder": _rel(row, folder), "starts": [
            {"from": s.source, "starting": _rel(row, folder / s.sub / s.name) if s.name else None}
            for s in start(chosen.read(folder / "examples"))]})  # fmt: skip
    return out


def replay(workrunner: Path) -> list[str]:
    """Per delivered row: how many of its filed files code finds began from a laid file, and every start by where it
    comes from. Ids, counts and codes only. Writes nothing."""
    lines, totals, froms = [], Counter[str](), Counter[str]()
    for row in sorted(p for p in workrunner.iterdir() if (p / ".DELIVERED").is_file()):
        result = _delivered(row)
        if result is None:
            continue
        laid = read(row)["laid"] or _slots(row)
        got = Counter(str(e.get("started") or "exhibit") for e in entries(row, result, laid))
        froms.update(str(s.get("from")) for x in laid for s in x.get("starts") or [])
        totals.update(got)
        totals["files"] += len(result["files"])
        lines.append(_counted(f"START {row.name}", len(result["files"]), got))
    lines.append(_counted("TOTAL", totals["files"], totals))
    lines += [f"FROM {k}={froms[k]}" for k in FROM]
    return lines


def _counted(head: str, n: int, got: Mapping[str, int]) -> str:
    codes = (MATCHED, NOT_MATCHED, NONE, UNREADABLE, REVISION, "exhibit")
    return f"{head} files={n} " + " ".join(f"{c}={got.get(c, 0)}" for c in codes)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.document_start")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("replay").add_argument("workrunner", type=Path)
    args = ap.parse_args(argv)
    for line in replay(args.workrunner):
        print(line)
    return 0


__all__ = ["BUILD", "FROM", "LOOK_PARTS", "MATCH_SHARE", "NO_COVER", "SIGNER_WHY", "STARTED", "Start", "bind",
           "entries", "laid_files", "listed", "look", "match", "note_laid", "read", "replay", "share", "start"]  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
