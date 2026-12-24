"""Everything looked at before the first send. What is saved is what the Checker passed, made from the file as the
client has it now, on the matter the work was done on; anything else is refused with nothing saved."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eight.plumbing import SAVES, File, Row, Seat, files, ops, strip
from eight.plumbing.save import STALE, Made, Stop, keep, let_go, load, refused, sha, stop_for

_Held = Callable[[bytes], bool]
PASSED, SHOWN = f"{SAVES}/passed.json", f"{SAVES}/shown.json"


class _Wrong(Exception):
    """What is wrong with one file: its codes."""


# -- what the Checker passed -------------------------------------------------------------------------------------------


def _matter(home: Path) -> str:
    """The matter the files the work was made from are of, "" when none was looked at."""
    mark = home / files.OF_MATTER
    return mark.read_text(encoding="utf-8").strip() if mark.is_file() else ""


def checked(home: Path, result: Path, step: str, run: Callable[[], str], right: Callable[[str], bool]) -> str:
    """The Checker's words, from ``run``. Its pass is kept only when ``right`` says so and the work is byte for byte
    what it was before the Checker started: nothing recorded afterwards, by anybody, can take in a later change. What
    the ``step`` was first shown stays on disk, because ``run`` may answer from a run that a restart cut us off from."""
    if (shown := load(home / SHOWN)).get("step") != step:
        shown = {"step": step, **_as_it_is(result), "matter": _matter(home)}
        keep(home / SHOWN, shown)
    (home / PASSED).unlink(missing_ok=True)
    words, matter = run(), _matter(home)
    now = {"step": step, **_as_it_is(result), "matter": shown["matter"] or matter}
    if right(words) and now["result"] and now == {**shown, "matter": matter}:
        keep(home / PASSED, now)
    return words


def _as_it_is(result: Path) -> dict[str, Any]:
    """The hand-back and each file it names, by sha256; "" for a hand-back that cannot be read."""
    try:
        raw = result.read_bytes()
        files_ = json.loads(raw).get("files") or []
        paths = [Path(str(f.get("path") or "")) for f in files_ if isinstance(f, dict)]
        return {"result": sha(raw), "files": {str(p): sha(p.read_bytes()) for p in paths if p.is_file()}}
    except (OSError, ValueError, AttributeError, TypeError):
        return {"result": "", "files": {}}


def handed_back(home: Path, result: Path, row: Row) -> dict[str, Any]:
    """The Worker's hand-back, only as the Checker passed it. Read once: what is checked here is what is used."""
    try:
        raw = result.read_bytes()
        given = json.loads(raw)
    except (OSError, ValueError):
        given, raw = None, b""
    if not isinstance(given, dict):
        raise refused(["result_unreadable"])
    held = load(home / PASSED)
    if held.get("result") != sha(raw):
        raise refused(["not_checked"])
    if any(m not in ("", row.matter_id) for m in (held["matter"], _matter(home))):
        raise refused(["made_on_another_matter"])
    return given


# -- the files ---------------------------------------------------------------------------------------------------------


def prepare(seat: Seat, home: Path, row: Row, form: str, given: Any) -> list[Made]:
    """The files handed back, stripped and checked: every fault of every file in one refusal, so one more try can mend
    them all. A file the matter already holds byte for byte is left out."""
    if not isinstance(given, list) or not given or not all(isinstance(f, dict) for f in given):
        raise refused(["files_missing"])
    if any(f.get("file_id") for f in given) != (form == "revision"):
        raise refused(["form_does_not_fit_files"])
    if not row.matter_id:
        raise refused(["no_matter_set"])
    wrong: list[str] = []
    made: list[Made] = []
    seen: set[tuple[str, ...]] = set()
    held = _held(seat, row.matter_id)
    for n, f in enumerate(given, start=1):
        try:
            one, same = _made(seat, home, row.matter_id, str(n), f, held)
        except _Wrong as exc:
            wrong += [f"{code}:{n}" for code in exc.args]
            continue
        target = (one.file.revises,) if one.file.revises else (one.folder_name.casefold(), one.file.name.casefold())
        if target in seen:
            wrong.append(f"same_place_twice:{n}")
        seen.add(target)
        made += [] if same else [one]
    if wrong or not made:
        raise refused(wrong or ["already_on_matter"])
    return made


def _made(seat: Seat, home: Path, matter_id: str, key: str, f: dict[str, Any], held: _Held) -> tuple[Made, bool]:
    """One file as it will be saved, and whether the matter holds it already."""
    path, target = Path(str(f.get("path") or "")), str(f.get("file_id") or "")
    raw = path.read_bytes() if path.is_file() else b""
    if not raw:
        raise _Wrong("file_missing_or_empty")
    if load(home / PASSED).get("files", {}).get(str(path)) != sha(raw):
        raise _Wrong("not_checked")
    folder, base = str(f.get("folder_name") or "").strip(), ""
    if target:
        name, base = _live(seat, home, matter_id, target, path.name, raw)
        if Path(name).suffix.lower() != path.suffix.lower():
            raise _Wrong("not_the_same_type")
    else:
        name = str(f.get("name") or path.name).strip()
        name += "" if name.lower().endswith(path.suffix.lower()) else path.suffix
        if "/" in name or not folder:
            raise _Wrong("bad_name" if folder else "no_folder_named")
    data, codes = strip.clean(name, raw)
    if codes:
        raise _Wrong(*codes)
    file = File(key, name, "", sha(data), len(data), revises=target, base_sha256=base)
    return Made(file, folder, data), file.sha256 == base if target else held(raw) or held(data)


def _live(seat: Seat, home: Path, matter_id: str, file_id: str, name: str, raw: bytes) -> tuple[str, str]:
    """The name and sha256 of the file being revised, which must still be the FIRST copy fetched here: a later fetch
    may bring the client's own newer words, and work made before it would be saved over them. Nobody hands this back:
    it is what ``fetch`` wrote down. Once the file has moved on, that copy is let go so the work can be made again from
    a new one, and the work already made is never taken for that."""
    try:
        base = files.first_sha(home, file_id)
    except ValueError as exc:
        raise Stop("for_smd:record_unreadable") from exc
    if not base:
        raise _Wrong("base_not_fetched")
    now, work = _now(seat, matter_id, file_id), sha(strip.clean(name, raw)[0])
    if now.get("sha256") != base:
        let_go(home, file_id, base, work)
        raise _Wrong("base_not_live")
    was = load(home / STALE).get(file_id)
    if was and was["work"] == work and was["base"] != base:
        raise _Wrong("base_not_live")
    return now["name"], base


def _now(seat: Seat, matter_id: str, file_id: str) -> dict[str, Any]:
    """The file as the matter has it now, {} when it is not there. Nobody able to look is never "not there"."""
    got = ops.read_sha(seat, matter_id=matter_id, file_id=file_id)
    if not got["ok"] and got["error"] != "not_readable":
        raise stop_for(got["error"])
    return got if got["ok"] else {}


def _held(seat: Seat, matter_id: str) -> _Held:
    """Whether the matter has a file of these very bytes, whatever it is called. Size first: only a few are read."""
    got = ops.matter_listing(seat, matter_id=matter_id)
    if not got["ok"]:
        raise stop_for(got["error"])

    def held(data: bytes) -> bool:
        same = [str(f["id"]) for f in got["files"] if f.get("size") == len(data)]
        return any(_now(seat, matter_id, i).get("sha256") == sha(data) for i in same)

    return held


# -- the reply's words ---------------------------------------------------------------------------------------------------


def message(given: Any, names: dict[str, str]) -> str:
    """The reply's words. Checked before the files are saved: a reply the seat refuses after that leaves them there
    with nobody told. Every document is named, so none is left for the client to find."""
    if not isinstance(given, str) or not given.strip():
        raise refused(["empty_message"])
    said = _flat(given)
    wrong = ["ssn_in_message"] if strip.has_ssn(given) else []
    wrong += [f"reply_misses_file:{n}" for n, name in names.items() if _flat(Path(name).stem) not in said]
    if wrong:
        raise refused(wrong)
    return given


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()
