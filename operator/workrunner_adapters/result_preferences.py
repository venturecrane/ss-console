"""Standing rules become preferences: the sentences a signer states, in any message of theirs in the request's thread,
for every document of a kind (2026-12-22; any request, not only a revision, 2026-12-23).

The lead decides whether a message of the signer's says how they want EVERY document of a kind written (not only a
fix to this one), and gives the words of each such rule in result.json: ``"preferences": [{"quote", "kind"}]``, whatever
the result's form (a new document, a revision or an answer). ``quote`` is one text, or a list of pieces in the order
they stand, enough to be followed by someone who never sees the message (finisher.md, "Which words a rule needs").
Code never judges that. It checks only that each quote is the signer's own words, and the seat keeps it as their rule
for the kind (workspace_broker/preference_record.py, which checks it again against the mailbox and the roster), so
their next document of the kind is written that way the first time.

A quote is kept (:func:`checked`, run by result_check; the list in :data:`KEPT` beside check.json) only when:

* the requester (``<home>/requester``, else the request email's sender) is an attorney on the firm's roster, by that
  email, and is the attorney the row's files were laid for (attorney_marks ``signer``): never a paralegal, a staff
  signer, or one attorney's sentence on another attorney's document. A row with no signer laid (a question) takes the
  requester as signer when the roster names them an attorney (the row's kept roster, else the seat's, read after
  delivery: :data:`ASK_SEAT`); a paralegal's is dropped and not listed. The lead is never told to lay another kind's
  library for one, which would hand that kind's papers to this row's own checks;
* its pieces stand in order, verbatim (punctuation aside), in one message THE REQUESTER sent in the request's thread, their own words only (result_departure ``own``: quoted history, a forwarded message and ``>`` lines off, so
  what they wrote above a forwarded message counts), never anybody else's;
* it is at most :data:`MAX_CHARS` characters, joined, at most :data:`MAX_KEPT` of them, and says which documents it is
  for, laid for this row or not (:func:`canonical`): a kind the root's wording store holds, named as the store names it,
  or, for any others, plain words of at most the store's ``SCOPE_MAX`` characters. Code never judges those words;
* it is not for one matter alone (``"one_matter": true``): the seat keeps no rule for that;
* ``about``, when given, is ``wording`` or ``layout``: the lead says which (the seat keeps it under the store's
  property for it); code never classifies a sentence.

A quote that fails is a note (``preference_dropped``, the reason in ``what``) and is dropped: it never refuses the
request, and nothing in the check can raise into result_check (:func:`checked` catches and notes). After the
revision is filed, its reply has gone and the row is kept as delivered, the finish (handover_finish ``_deliver``)
asks the seat to keep each (:func:`after_delivery`), each call under seat_handover ``PREFER_TIMEOUT_S`` and all of
them under :data:`BUDGET_S`. What the seat answered is kept in :data:`RECORDED`; one it never answered (unreached,
a seat still on a release without the verb: ``usage``, or a store it could not read now) stays ``retry`` and is
asked again at the next delivery of any row, at most :data:`MAX_TRIES` times. Nothing here ever raises or changes
the delivery.

NOTHING DROPPED SILENTLY (2026-12-29). Every quote of the signer's that is dropped, whatever for, and a check that
could not run, is added to :data:`DROPPED` as it is dropped (its place, its code and a mark of its words, never the
words), where the Document Deliverables System leaves each one it did not get kept too (:data:`NOT_KEPT`). A later
check never empties it: a sentence taken out of the result was still said, and not kept. One leaves it only by being
kept. :func:`listed` prints
it with each preference the seat refused or never answered in :data:`MAX_TRIES`, and a row whose record cannot be
read (``unreadable``, never read as clean); both files are replaced whole (temp file, then rename): ``PREFERENCE <epoch> <row> <code>`` lines and ``PREFERENCESLISTED`` last, ids and codes
only, read by the hourly triage (bin/lib/work_health_workspace_preferences.py). Run as
``python -m workrunner_adapters.result_preferences listed <workrunner>``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Callable

from workrunner_adapters import attorney_marks, firm_rules, result_departure as rd

KEPT = "preferences.json"
RECORDED = "finish/preferences.json"
#: Each quote of the signer's not kept ({answer, code, quote: its mark}), for :func:`listed`.
DROPPED = "preferences-dropped.json"
#: MAX_KEPT pairs with the seat's PER_ATTORNEY_KIND (workspace_broker/preference_record.py), which this side cannot
#: import; test_result_preferences pins the two equal.
MAX_CHARS, MAX_KEPT = 300, 5
#: How many times one preference is asked of the seat in all, one try per delivery pass.
MAX_TRIES = 4
#: All of a pass's calls, this row's and the retries of others: the delivery is already done.
BUDGET_S = 300.0
ABOUT = ("wording", "layout")
NOT_SIGNER = "the requester is not the attorney who signs this document"
NOT_KIND = "a preference says in a few plain words which documents it is for"
ONE_MATTER = "a preference for one matter alone is not kept"
NOT_SHAPE = 'a preference is {"quote": text or a list of texts, "kind": name, "about": "wording" or "layout"}'
NOT_CHECKED = "the preferences could not be checked"
SIZE = f"a preference is at most {MAX_CHARS} characters"
NOT_THEIR_WORDS = "not the words of a message the requester sent in this thread, in order"
TOO_MANY = f"at most {MAX_KEPT} preferences are kept from one request"
#: The codes :func:`listed` prints: a drop at the check, a refusal by the seat, no answer in all its tries.
NOT_KEPT = "not_kept"  # any other drop's; the Document Deliverables System's one code (eight/finish.py), in DROPPED too
LISTED_CODES = {TOO_MANY: "too_many", NOT_CHECKED: "not_checked"}
SEAT_REFUSED, SEAT_UNANSWERED, UNREADABLE = "seat_refused", "seat_unanswered", "unreadable"
_ROW = re.compile(r"^[0-9A-Za-z_.-]{1,80}$")
KEPT_STATE, REFUSED_STATE, RETRY_STATE, NOT_THEIRS_STATE = "kept", "refused", "retry", "not_theirs"
#: The signer of a quote kept on a row with no signer laid and no roster in it: read from the seat after delivery.
ASK_SEAT = "?requester"
#: A seat's own refusal of the call's shape: asking again changes nothing.
_FINAL_ERRORS = frozenset({"bad_id"})


def canonical(name: Any) -> str:
    """The root wording store's kind for a library slot or a kind's name (``discovery_responses``,
    ``demand_letter.pre_suit``); for any other documents the words as they were given, on one line; "" for none, or
    more than a rule can hold. The kinds are the store's own list (jobs.wording_rules_store ``KINDS``, byte for byte
    the root's); the name is read by firm_rules ``kind_of``, the one map every rule is read by, so a kind kept here is
    one a row of that slot is given."""
    if not isinstance(name, str):
        return ""
    from jobs import wording_rules_store  # pyright: ignore[reportMissingImports] - the jobs runner, stdlib only

    kind = firm_rules.kind_of("_".join(name.replace("-", " ").lower().split()))[0]  # the map rules are read by
    return kind if kind in wording_rules_store.KINDS else wording_rules_store.scope_words(name)


def requester(home: Path) -> str:
    said = rd._read(home / "requester").strip().lower()
    return said or rd._sender(rd._read(home / "inputs" / "request" / rd.REQUEST))


def _their_texts(home: Path, who: str) -> list[str]:
    """Each message the requester sent in the thread, their own words only."""
    request = home / "inputs" / "request"
    try:
        got = json.loads((home / "thread" / "after-claim.json").read_text(encoding="utf-8"))
        received = [m for m in got.get("messages") or [] if isinstance(m, dict)]
    except (OSError, ValueError, AttributeError):
        received = []
    laid = [rd._read(request / rd.REQUEST), *rd._read(request / rd.ALSO).split(rd.SPLIT)]
    laid += rd._read(request / rd.THREAD).split(rd.SPLIT)
    out = [rd.body(m) for m in laid if m.strip() and rd._sender(m) == who]
    return out + [
        rd.own(str(m.get("text") or "")) for m in received if parseaddr(str(m.get("sender") or ""))[1].lower() == who
    ]


def pieces(quote: Any) -> list[str]:
    """The quote as its pieces, each on one line: one text is one piece."""
    return [" ".join(piece.split()) for piece in (quote if isinstance(quote, list) else [quote])]


def said(quote: list[str], text: str) -> bool:
    """Whether every piece's words stand in ``text``, whole words, each after the piece before it."""
    rest = f" {rd._run(text)} "
    for piece in quote:
        words = rd._run(piece)
        _before, found, after = rest.partition(f" {words} ")
        if not words or not found:
            return False
        rest = f" {after}"
    return bool(quote)


def _people(home: Path) -> list[dict[str, Any]] | None:
    """The roster the row's library call kept (attorney_marks ``PEOPLE``), None when no library call kept one."""
    try:
        people = json.loads((home / "library" / attorney_marks.PEOPLE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return [p for p in people if isinstance(p, dict)] if isinstance(people, list) else None


def _named(people: list[dict[str, Any]], who: str) -> str:
    """The roster attorney whose email is ``who``, by name; "" for nobody (a paralegal, a staff signer)."""
    mark = [attorney_marks.EMAIL, attorney_marks._fold(attorney_marks.EMAIL, who)]
    return next((str(p.get("name") or "") for p in people if who and mark in (p.get("marks") or [])), "")


def _signs(home: Path, who: str, signer: str) -> bool:
    named = _named(_people(home) or [], who)
    return bool(who and signer and named) and rd.norm(named) == rd.norm(signer)


def _signer_of(home: Path, who: str) -> tuple[str, str]:
    """(the signer a kept quote carries, why none is kept). The row's own laid signer, when the requester is them.
    On a row with no signer laid (a question): the requester, when the roster names them an attorney; with no roster
    in the row the name is read from the seat after delivery (:data:`ASK_SEAT`); a paralegal's is dropped, unlisted."""
    signer = attorney_marks.signer(home)
    if signer:
        return (signer, "") if _signs(home, who, signer) else ("", NOT_SIGNER)
    people = _people(home)
    if people is None:
        return (ASK_SEAT, "") if who else ("", NOT_SIGNER)
    named = _named(people, who)
    return (named, "") if named else ("", NOT_SIGNER)


def _shaped(entry: Any) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("quote"), (str, list))
        and all(isinstance(piece, str) for piece in entry["quote"])
        and isinstance(entry.get("kind"), str)
        and entry.get("about", "wording") in ABOUT
    )


def _why(entry: Any, texts: list[str]) -> str:
    if not _shaped(entry):
        return NOT_SHAPE
    quote = pieces(entry["quote"])
    if len(" ".join(quote)) > MAX_CHARS:
        return SIZE
    if entry.get("one_matter"):
        return ONE_MATTER
    if not canonical(entry["kind"]):
        return NOT_KIND
    return "" if any(said(quote, text) for text in texts) else NOT_THEIR_WORDS


def checked(home: Path, result: dict[str, Any]) -> list[dict[str, Any]]:
    """The notes for the preferences that are dropped; the kept ones written to :data:`KEPT`. Never raises: a
    check that cannot run keeps none and says so in one note."""
    try:
        return _checked(home, result)
    except Exception:  # noqa: BLE001 - a preference is never a reason the request is refused
        try:
            _whole(home / KEPT, [])
            _drop(home, {"": {"answer": 0, "code": LISTED_CODES[NOT_CHECKED], "quote": ""}})
        except OSError:
            pass
        return [{"code": "preference_dropped", "answer": 0, "what": NOT_CHECKED}]


def _checked(home: Path, result: dict[str, Any]) -> list[dict[str, Any]]:
    asked = result.get("preferences") if isinstance(result, dict) else None
    asked = asked if isinstance(asked, list) else ([] if asked is None else [asked])
    kept: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    who = requester(home)
    signer, whole_why = _signer_of(home, who)
    texts = _their_texts(home, who) if asked else []
    dropped: dict[str, dict[str, Any] | None] = {"": None} if asked else {}  # they are being checked now
    for i, entry in enumerate(asked):
        why = whole_why or (TOO_MANY if len(kept) >= MAX_KEPT else _why(entry, texts))
        mark = _mark(entry)
        if why:
            notes.append({"code": "preference_dropped", "answer": i + 1, "what": why})
            if why != NOT_SIGNER:
                dropped[mark] = {"answer": i + 1, "code": LISTED_CODES.get(why, NOT_KEPT), "quote": mark}
        else:
            dropped[mark] = None
            quote, about = pieces(entry["quote"]), entry.get("about", "wording")
            kept.append(
                {
                    "quote": quote if isinstance(entry["quote"], list) else quote[0],
                    "kind": canonical(entry["kind"]),
                    "about": about,
                    "signer": signer,
                }
            )
            kept[-1].update({"requester": who} if signer == ASK_SEAT else {})
    _whole(home / KEPT, kept)
    _drop(home, dropped)
    return notes


def _mark(entry: Any) -> str:
    """One mark for one sentence, however its pieces are cut; never its words, which outlive the request here."""
    words = " ".join(pieces(entry["quote"])) if _shaped(entry) else json.dumps(entry, sort_keys=True, default=str)
    return hashlib.sha256(words.encode("utf-8", "surrogatepass")).hexdigest()


def _drop(home: Path, now: dict[str, dict[str, Any] | None]) -> None:
    """:data:`DROPPED` with each mark of ``now`` in it once, a None taken out: that sentence is kept after all. Every
    other stays, and an older release's rows with no mark; not written when nothing changes, since its time says when
    it was last added to (:func:`listed`). One that cannot be read is left as it is, and listed so."""
    path = home / DROPPED
    try:
        was = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        told = [r for r in was if r.get("quote", "none") not in now] + [r for r in now.values() if r is not None]
    except (OSError, ValueError, AttributeError, TypeError):
        return
    if told != was:
        _whole(path, told)


def _whole(path: Path, data: Any) -> None:
    """A record replaced whole or not at all: a cut-off write leaves the old one, never half a file, and no temp."""
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


Seat = Callable[[str, dict[str, Any]], dict[str, Any]]


def _state(got: dict[str, Any]) -> str:
    """What one answer leaves: kept, refused for good, not the requester's to keep, or asked again later."""
    if got.get("not_theirs"):
        return NOT_THEIRS_STATE
    if got.get("ok") and got.get("accepted"):
        return KEPT_STATE
    if got.get("ok"):
        return RETRY_STATE if got.get("technical") else REFUSED_STATE
    return REFUSED_STATE if got.get("error") in _FINAL_ERRORS else RETRY_STATE


def _load(path: Path) -> list[Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return got if isinstance(got, list) else []


def _record(seat: Seat, home: Path, owed_id: str, deadline: float, clock: Callable[[], float]) -> list[dict[str, Any]]:
    """Each kept preference not yet answered for good asked once, while time is left; :data:`RECORDED` rewritten."""
    kept = [p for p in _load(home / KEPT) if isinstance(p, dict)]
    before = _load(home / RECORDED)
    out: list[dict[str, Any]] = []
    for i, p in enumerate(kept):
        was = before[i] if i < len(before) and isinstance(before[i], dict) else {}
        tries = int(was.get("tries") or 0)
        if was and (was.get("state") != RETRY_STATE or tries >= MAX_TRIES or clock() >= deadline):
            out.append(was)
            continue
        if not was and clock() >= deadline:
            out.append({"kind": p.get("kind"), "owed_id": owed_id, "state": RETRY_STATE, "tries": 0})
            continue
        got = _asked(seat, owed_id, p)
        said = {k: got.get(k) for k in ("ok", "accepted", "already_recorded", "proposal_id", "reason", "error")}
        row = {"kind": p.get("kind"), "owed_id": owed_id, **{k: v for k, v in said.items() if v is not None}}
        out.append({**row, "state": _state(got), "tries": tries + 1})
    if out:
        (home / RECORDED).parent.mkdir(parents=True, exist_ok=True)
        _whole(home / RECORDED, out)
    return out


def _call(seat: Seat, verb: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        got = seat(verb, body)
    except Exception as exc:  # noqa: BLE001 - recorded, never raised: the delivery already went
        return {"ok": False, "error": type(exc).__name__}
    return got if isinstance(got, dict) else {"ok": False, "error": "no_answer"}


def _asked(seat: Seat, owed_id: str, p: dict[str, Any]) -> dict[str, Any]:
    """The seat's answer for one kept preference. One kept on a row with no signer laid first has its requester's
    name read from the seat's roster (seat_handover ``attorney_of``): the seat keeps a rule only when the signer sent
    is the roster attorney of the requester's email (workspace_broker/preference_record.py ``record``), so that is
    the signer it accepts. A requester the roster names no attorney (a paralegal) is :data:`NOT_THEIRS_STATE`."""
    signer = p.get("signer")
    if signer == ASK_SEAT:
        found = _call(seat, "attorney_of", {"email": str(p.get("requester") or "")})
        if not found.get("ok"):
            return found
        if not (signer := str(found.get("attorney") or "")):
            return {"ok": True, "accepted": False, "not_theirs": True}
    ask = {"owed_id": owed_id, "quote": p.get("quote"), "kind": p.get("kind"), "signer": signer}
    return _call(seat, "handover_prefer", {**ask, "about": p.get("about") or "wording"})


def _waiting(home: Path) -> str:
    """The row's owed id when one of its preferences is still to be asked again, else ""."""
    for r in _load(home / RECORDED):
        if isinstance(r, dict) and r.get("state") == RETRY_STATE and int(r.get("tries") or 0) < MAX_TRIES:
            return str(r.get("owed_id") or "")
    return ""


def after_delivery(
    seat: Seat, home: Path, owed_id: str, *, budget_s: float = BUDGET_S, clock: Callable[[], float] = time.monotonic
) -> list[dict[str, Any]]:
    """This row's preferences asked of the seat, then every other row's still waiting (the siblings of
    ``home``), all under one ``budget_s``. What this row's seat said; never raises."""
    deadline = clock() + budget_s
    out: list[dict[str, Any]] = []
    try:
        out = _record(seat, home, owed_id, deadline, clock)
        for other in sorted(home.parent.glob(f"*/{RECORDED}")):
            row = other.parent.parent
            if row != home and clock() < deadline and (owed := _waiting(row)):
                _record(seat, row, owed, deadline, clock)
    except Exception:  # noqa: BLE001 - nothing here may touch the delivery that already went
        pass
    return out


def _listed_row(row: Path) -> list[str]:
    """The ``PREFERENCE`` lines of one row home: its drops at the check and the seat's refusals and silences."""
    out: list[str] = []
    for path, codes in ((row / DROPPED, None), (row / RECORDED, True)):
        at = int(time.time())  # a record whose time cannot be read is listed as of now, never as old
        try:
            at = int(path.stat().st_mtime)
            got = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            got = None
        if not isinstance(got, list):
            out.append(f"PREFERENCE {at} {row.name} {UNREADABLE}")
            continue
        for entry in got:
            if not isinstance(entry, dict):
                continue
            if codes is None:
                code = str(entry.get("code") or "")
            elif entry.get("state") == REFUSED_STATE:
                code = SEAT_REFUSED
            elif entry.get("state") == RETRY_STATE and int(entry.get("tries") or 0) >= MAX_TRIES:
                code = SEAT_UNANSWERED
            else:
                continue
            if code in {*LISTED_CODES.values(), NOT_KEPT, SEAT_REFUSED, SEAT_UNANSWERED}:
                out.append(f"PREFERENCE {at} {row.name} {code}")
    return out


def listed(workrunner: Path) -> list[str]:
    """Every row home's ``PREFERENCE`` lines, then ``PREFERENCESLISTED``."""
    rows = sorted(p for p in Path(workrunner).iterdir() if p.is_dir() and _ROW.match(p.name)) if Path(
        workrunner).is_dir() else []  # fmt: skip
    return [line for row in rows for line in _listed_row(row)] + ["PREFERENCESLISTED"]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] != "listed":
        print("usage: result_preferences listed <workrunner>", file=sys.stderr)
        return 2
    print("\n".join(listed(Path(args[1]).expanduser())))
    return 0


__all__ = [
    "ABOUT",
    "DROPPED",
    "ASK_SEAT",
    "LISTED_CODES",
    "BUDGET_S",
    "KEPT",
    "MAX_CHARS",
    "MAX_KEPT",
    "MAX_TRIES",
    "RECORDED",
    "after_delivery",
    "canonical",
    "checked",
    "listed",
    "main",
    "pieces",
    "said",
]


if __name__ == "__main__":
    raise SystemExit(main())
