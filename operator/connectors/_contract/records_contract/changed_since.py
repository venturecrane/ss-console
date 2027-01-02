"""What was changed in a paper of ours since we delivered it, listed for the Worker when it fetches that paper, so that
the person's own changes are kept (document_deliverables/worker/worker.md, step 12), and what one shows of how they want
such a paper is given to the seat as something learned (:func:`taught`, step 14).

Code says that a paper changed and what differs, paragraph by paragraph. It is put beside the last copy we saved of it,
which stands in the home of the request that saved it (bin/ops-sweep keeps that 30 days after delivery). A change of our
own must never read as theirs, so nothing is listed where the paper is, byte for byte, any copy of ours; where what the
seat has as delivered is no copy we hold (SMD corrected it, or the home is gone); where somebody worked on it between our
last save and our look at it; or where that last save was never delivered.

Not told: a change of layout alone, and a change to a file that is no Word file. Neither has words to put side by side.
"""

from __future__ import annotations

import contextlib
import glob
import hashlib
import html
import io
import json
import re
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from records_contract import case_words, first_copy
from records_contract.word_compare import compared

#: In a request's home: the lists, which go with the rest of the request at delivery.
FOLDER = "inputs/request/changed-since"
#: Beside them, who worked on each since: ``<id>.json``, the names the file gives.
BY = "inputs/request/changed-by"
#: What of a request's teaching did not reach the seat, for SMD's hourly list (support/result_preferences.py).
DROPPED = "preferences-dropped.json"
#: Each Word file as it came, ``<id> <name>``: the Worker may have changed the copy it works from.
AS_FETCHED = "case-files/as-fetched"
#: In the home of the request that delivered a paper: the reply's record, which names it, and its bytes as saved.
SENT, FILED = "saves/record-sent.json", "staged/filed"
#: Where a ready-made run leaves what it made (document_deliverables/checker/changes.py), and a request's saves that have no
#: reply yet: its plan, and the mark of each new version sent.
MADE, PLAN, WENT = "*/*/filed", "saves/plan.json", "saves/receipt-file-{}.json"
#: The most things learned that one request gives the seat, each of which it reads by itself.
LESSONS_MAX = 10
#: Who an Office file says made it and saved it last, and who made each tracked change and comment in it.
_MADE_BY = re.compile(r"<(?:\w+:)?creator\b[^<>]*>([^<]*)<")
_SAVED_BY = re.compile(r"<(?:\w+:)?lastModifiedBy\b[^<>]*>([^<]*)<")
_CHANGED_BY = re.compile(r"""\bw(?:15)?:author\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def path(home: Path, file_id: str) -> Path:
    return home / FOLDER / f"{file_id.replace('/', '_')}.txt"


def note(fetched: bool, home: Path, ids: list[str], row: dict[str, Any], say: Callable[[str], None]) -> bool:
    """After a fetch of ``ids``: what was changed in each we delivered, listed. ``row``: the request as the seat has it
    now, whose ``delivered`` is gone by, never the copy laid with the request, which a correction since is not in.
    ``fetched``, what the fetch came to, is given back as it was: nothing here is a reason to stop the work."""
    for fid in dict.fromkeys(ids):
        with contextlib.suppress(Exception):
            _note(home, fid, row, say)
    return fetched


def _is_learned(rule: Any) -> bool:
    return isinstance(rule, dict) and rule.get("how") == "learned"


def given(rules: Any) -> list[tuple[int, Any]]:
    """What the Worker handed back as ``rules``, each with its place in it: every stated one, and the first
    :data:`LESSONS_MAX` learned."""
    every = [*enumerate(rules if isinstance(rules, list) else [rules], 1)]
    over = {n for n, _ in [(n, r) for n, r in every if _is_learned(r)][LESSONS_MAX:]}
    return [(n, r) for n, r in every if n not in over]


def taught(home: Path, owed_id: str, rule: Any) -> Any:
    """What the Worker learned (worker.md, step 14) as the seat is given it: the request it was noticed on, and with a
    change to a paper of ours the lines of its list the Worker named, and who the file says worked on it. False when it
    rests on nothing code can show: a change in no list, or lines the list does not hold. Anything else is as it was.
    Raises when what shows it cannot be read."""
    return _shown(home, owed_id, rule) if _is_learned(rule) and isinstance(rule.get("evidence"), list) else rule


def not_kept(home: Path, places: list[int]) -> None:
    """What the seat did not take, each by its place in the hand-back; 0: the teaching itself broke. Nothing is
    written when all were taken. Never raises."""
    said = json.dumps([{"answer": n, "code": "not_kept"} for n in places])
    with contextlib.suppress(Exception):
        if places:
            first_copy._write(home / DROPPED, said)


@contextlib.contextmanager
def told_if_it_breaks(home: Path) -> Iterator[None]:
    """What is done in here is SMD's to know of when it breaks, and stops nothing after it."""
    try:
        yield
    except Exception:  # noqa: BLE001 - said on that list, whatever it was
        not_kept(home, [0])


def _shown(home: Path, owed_id: str, rule: dict[str, Any]) -> dict[str, Any] | bool:
    seen = []
    for e in rule["evidence"]:
        kind, fid = " ".join(str(e.get("kind") or "").split()), str(e.get("file"))  # as the seat reads it
        e = {**e, "kind": kind}
        if kind == "asked":
            e["request"] = owed_id
        if kind == "edit":
            if not (lines := _named(home, fid, e.get("changed"))):
                continue
            by = json.loads(_by(home, fid).read_text(encoding="utf-8"))
            e |= {"request": owed_id, "changed": lines, "by": by}
        seen.append(e)
    if any(e["kind"] == "said" for e in seen):
        # a correction in words is kept on those alone; a seat of an earlier release refuses one with an ask beside it
        seen = [e for e in seen if e["kind"] != "asked"]
    if {e["kind"] for e in seen} == {"edit"}:
        # the seat's own record says whose and of which kind; one of an earlier release, given a kind, would hold it
        # and ask nobody who made the change
        rule = {k: v for k, v in rule.items() if k not in ("kinds", "whose", "message_id")}
    return {**rule, "proof": rule.get("proof") or [], "evidence": seen} if seen else False


def _named(home: Path, fid: str, named: Any) -> list[str]:
    """The changes of the file's list that the Worker's quotes are from, each whole: as it was, and as it is now."""
    at = path(home, fid)
    changes: list[str] = []
    for line in at.read_text(encoding="utf-8").splitlines()[1:] if at.exists() else ():  # the first counts them
        if line.startswith("  ") and changes:
            changes[-1] += line  # what it says now, under what it said
        else:
            changes.append(line)
    said = [" ".join(str(q).split()) for q in named] if isinstance(named, list) else []
    said = [q for q in said if any(c.isalnum() for c in q)]
    return [c for c in changes if any(q in " ".join(c.split()) for q in said)]


def _by(home: Path, fid: str) -> Path:
    return home / BY / f"{fid.replace('/', '_')}.json"


def _parts(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")}


def _too_big(data: bytes) -> bool:
    """Whether it holds more inside than a document does (``case_words.MOST_BYTES``), or is damaged: never unpacked."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return sum(i.file_size for i in z.infolist() if i.filename.endswith(".xml")) > case_words.MOST_BYTES
    except zipfile.BadZipFile:
        return True


def _names(found: list[str]) -> set[str]:
    return {html.unescape(n).strip() for n in found if n.strip()}


def _worked_on_by(ours: bytes, now: bytes) -> list[str]:
    """Everybody the file ``now`` names as having saved it, marked it, or made it when ``ours`` does not say the same;
    [] when it does not say who saved it."""
    parts, core = _parts(now), "docProps/core.xml"
    said = parts.get(core, "")
    made = _names(_MADE_BY.findall(said)) - _names(_MADE_BY.findall(_parts(ours).get(core, "")))
    marked = {
        html.unescape(n)
        for name, xml in parts.items()
        if name.startswith("word/")
        for n in map("".join, _CHANGED_BY.findall(xml))
    }
    return sorted(saved | made | marked) if (saved := _names(_SAVED_BY.findall(said))) else []


def _note(home: Path, fid: str, row: dict[str, Any], say: Callable[[str], None]) -> None:
    for earlier in (path(home, fid), _by(home, fid)):
        earlier.unlink(missing_ok=True)  # an earlier fetch's: it is of the copy before this one
    given = [f for f in row.get("delivered") or [] if str(f.get("file_id")) == fid]
    delivered = [str(f.get("sha256")) for f in given]  # the newest is first
    came = next((home / AS_FETCHED).glob(f"{glob.escape(fid)} *"), None)
    if not delivered or came is None or _sha(now := came.read_bytes()) in delivered:
        return
    if _too_big(now) or _made_here(home, now) or (ours := _last_of_ours(home, fid, delivered)) is None:
        return
    both = compared(ours, now)
    if both.was and both.now and both.lines():
        first_copy._write(path(home, fid), "\n".join(both.listed()) + "\n")
        with contextlib.suppress(Exception):  # the list stands without it; then a lesson from it is not kept
            first_copy._write(_by(home, fid), json.dumps(_worked_on_by(ours, now)))
        say(f"CHANGED SINCE WE DELIVERED IT: {fid}. What was changed, paragraph by paragraph: {path(home, fid)}")


def _copies(at: Path) -> list[Path]:
    """Every paper one request saved or had made."""
    return [p for folder in (FILED, MADE) for p in sorted(at.glob(f"{folder}/*")) if p.is_file()]


def _made_here(home: Path, now: bytes) -> bool:
    """Whether the paper is a copy of ours, whichever request made it and whatever its record says or lacks."""
    ours = (p for at in home.parent.iterdir() for p in _copies(at) if p.stat().st_size == len(now))
    return any(p.read_bytes() == now for p in ours)


def _last_of_ours(home: Path, fid: str, delivered: list[str]) -> bytes | None:
    """The last copy we saved of the file, when it was delivered and so was what the seat has on record."""
    saved = [s for at in home.parent.iterdir() if (s := _saved(at, fid))]
    held = {_sha(data): data for _when, at, _sha256, _sent in saved for data in map(Path.read_bytes, _copies(at))}
    if not saved or delivered[0] not in held:
        return None
    _when, _at, sha, sent = max(saved, key=lambda s: s[0])
    return held.get(sha) if sent or sha in delivered else None


def _saved(at: Path, fid: str) -> tuple[float, Path, str, bool] | None:
    """When a request saved the file, as which bytes, and whether its reply said so. A record that is there and cannot be
    read raises, and nothing is listed: it may be of a later copy of ours."""
    sent = (at / SENT).exists()
    record = at / (SENT if sent else PLAN)
    kept = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    for n, f in enumerate(kept.get("files") or []):
        went = record if sent else at / WENT.format(n)
        if f.get("file_id") == fid and went.exists():
            return went.stat().st_mtime, at, str(f.get("sha256")), sent
    return None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
