"""Corrections become preferences: the sentences a signer's revision request states for every document of its kind
(2026-12-22).

The lead decides whether the signer's revision request says how they want EVERY document of the kind written (not
only a fix to this one), and names each such sentence in result.json: ``"preferences": [{"quote", "kind"}]``. Code
never judges that. It checks only that each quote is the signer's own sentence, and the seat keeps it as their rule
for the kind (workspace_broker/preference_record.py, which checks it again against the mailbox and the roster), so
their next document of the kind is written that way the first time.

A quote is kept (:func:`checked`, run by result_check; the list in :data:`KEPT` beside check.json) only when:

* the result is a ``revision``;
* the requester (``<home>/requester``, else the request email's sender) is an attorney on the firm's roster, by that
  email, and is the attorney the row's files were laid for (attorney_marks ``signer``): never a paralegal, a staff
  signer, or one attorney's sentence on another attorney's document;
* it is one or more whole sentences, verbatim (punctuation aside), of a message THE REQUESTER sent in the request's
  thread, their own words only (result_departure ``own``: quoted history and ``>`` lines off): never a forwarded or
  pasted message (a laid message whose subject opens with the protocol's forward prefix is skipped whole), never
  anybody else's;
* it is :data:`MIN_CHARS` to :data:`MAX_CHARS` characters, at most :data:`MAX_KEPT` of them, for a kind the row's
  library was laid for, named as the root's wording store names it (:func:`canonical`: a library slot or the
  pack's name for it maps to the store's kind, and a kind the store cannot hold, ``medical_chronology``, is
  dropped here, so nothing is asked of the seat that the root would refuse);
* ``about``, when given, is ``wording`` or ``layout``: the lead says which (the seat keeps it under the store's
  property for it); code never classifies a sentence.

A quote that fails is a note (``preference_dropped``, the reason in ``what``) and is dropped: it never refuses the
revision, and nothing in the check can raise into result_check (:func:`checked` catches and notes). After the
revision is filed, its reply has gone and the row is kept as delivered, the finish (handover_finish ``_deliver``)
asks the seat to keep each (:func:`after_delivery`), each call under seat_handover ``PREFER_TIMEOUT_S`` and all of
them under :data:`BUDGET_S`. What the seat answered is kept in :data:`RECORDED`; one it never answered (unreached,
a seat still on a release without the verb: ``usage``, or a store it could not read now) stays ``retry`` and is
asked again at the next delivery of any row, at most :data:`MAX_TRIES` times. Nothing here ever raises or changes
the delivery.
"""

from __future__ import annotations

import json
import re
import time
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Callable

from workrunner_adapters import attorney_marks, firm_rules, result_departure as rd

KEPT = "preferences.json"
RECORDED = "finish/preferences.json"
MIN_CHARS, MAX_CHARS, MAX_KEPT = 20, 300, 3
#: How many times one preference is asked of the seat in all, one try per delivery pass.
MAX_TRIES = 4
#: All of a pass's calls, this row's and the retries of others: the delivery is already done.
BUDGET_S = 300.0
ABOUT = ("wording", "layout")
NOT_REVISION = "only a revision request's sentences are kept"
NOT_SIGNER = "the requester is not the attorney who signs this document"
NOT_KIND = "not a kind this row's library was laid for"
NOT_STORE_KIND = "not a kind the firm's rules can be kept for"
NOT_SHAPE = 'a preference is {"quote": text, "kind": name, "about": "wording" or "layout"}'
NOT_CHECKED = "the preferences could not be checked"
SIZE = f"a preference is {MIN_CHARS} to {MAX_CHARS} characters"
NOT_SENTENCE = "not a whole sentence the requester wrote in this thread"
TOO_MANY = f"at most {MAX_KEPT} preferences are kept from one revision"
KEPT_STATE, REFUSED_STATE, RETRY_STATE = "kept", "refused", "retry"
#: A seat's own refusal of the call's shape: asking again changes nothing.
_FINAL_ERRORS = frozenset({"bad_id"})
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\s*\n\s*")
#: A forward's subject (the mail protocol's own prefix): its words are another message's, never the sender's.
_FORWARD = re.compile(r"(?im)^subject:\s*(?:fwd?|fw)\s*:")


def canonical(name: Any) -> str:
    """The root wording store's kind for a library slot or a kind's name (``discovery_responses``,
    ``demand_letter.pre_suit``), "" for one the store cannot hold. The kinds are the store's own list
    (jobs.wording_rules_store ``KINDS``, byte for byte the root's); the name is read by firm_rules ``kind_of``,
    the one map every rule is read by, so a kind kept here is one a row of that slot is given."""
    if not isinstance(name, str):
        return ""
    from jobs import wording_rules_store  # pyright: ignore[reportMissingImports] - the jobs runner, stdlib only

    kind = firm_rules.kind_of("_".join(name.replace("-", " ").lower().split()))[0]  # the map rules are read by
    return kind if kind in wording_rules_store.KINDS else ""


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
    out = [rd.body(m) for m in laid if m.strip() and rd._sender(m) == who and not _forwarded(m)]
    return out + [
        rd.own(str(m.get("text") or "")) for m in received if parseaddr(str(m.get("sender") or ""))[1].lower() == who
    ]


def _forwarded(message: str) -> bool:
    return bool(_FORWARD.search(message.partition("\n\n")[0]))


def sentences(texts: list[str]) -> list[list[str]]:
    """Each paragraph of the texts, as its sentences' words (punctuation off)."""
    paragraphs = [p for t in texts for p in re.split(r"\n\s*\n", t) if p.strip()]
    return [[rd._run(s) for s in _SENTENCES.split(p.strip()) if rd._run(s)] for p in paragraphs]


def whole(quote: str, said: list[list[str]]) -> bool:
    """Whether the quote's words are one sentence, or several in a row, of one paragraph."""
    want = rd._run(quote)
    return bool(want) and any(
        " ".join(p[i:j]) == want for p in said for i in range(len(p)) for j in range(i + 1, len(p) + 1)
    )


def _signs(home: Path, who: str, signer: str) -> bool:
    try:
        people = json.loads((home / "library" / attorney_marks.PEOPLE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    mark = [attorney_marks.EMAIL, attorney_marks._fold(attorney_marks.EMAIL, who)]
    return bool(who and signer) and any(
        isinstance(p, dict) and rd.norm(str(p.get("name") or "")) == rd.norm(signer) and mark in (p.get("marks") or [])
        for p in (people if isinstance(people, list) else [])
    )  # fmt: skip


def _kinds(home: Path) -> set[str]:
    """The store's kinds of the slots this row's library was laid for."""
    slots = [d.name for d in (home / "library").iterdir() if d.is_dir()] if (home / "library").is_dir() else []
    return {canonical(s) for s in slots} - {""}


def _shaped(entry: Any) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("quote"), str)
        and isinstance(entry.get("kind"), str)
        and entry.get("about", "wording") in ABOUT
    )


def _why(entry: Any, kinds: set[str], said: list[list[str]]) -> str:
    if not _shaped(entry):
        return NOT_SHAPE
    if not MIN_CHARS <= len(" ".join(entry["quote"].split())) <= MAX_CHARS:
        return SIZE
    kind = canonical(entry["kind"])
    if not kind:
        return NOT_STORE_KIND
    if kind not in kinds:
        return NOT_KIND
    return "" if whole(entry["quote"], said) else NOT_SENTENCE


def checked(home: Path, result: dict[str, Any]) -> list[dict[str, Any]]:
    """The notes for the preferences that are dropped; the kept ones written to :data:`KEPT`. Never raises: a
    check that cannot run keeps none and says so in one note."""
    try:
        return _checked(home, result)
    except Exception:  # noqa: BLE001 - a preference is never a reason the revision is refused
        try:
            (home / KEPT).write_text("[]", encoding="utf-8")
        except OSError:
            pass
        return [{"code": "preference_dropped", "answer": 0, "what": NOT_CHECKED}]


def _checked(home: Path, result: dict[str, Any]) -> list[dict[str, Any]]:
    asked = result.get("preferences") if isinstance(result, dict) else None
    asked = asked if isinstance(asked, list) else ([] if asked is None else [asked])
    kept: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    who, signer = requester(home), attorney_marks.signer(home)
    whole_why = (NOT_REVISION if result.get("form") != "revision" else "") or (
        "" if _signs(home, who, signer) else NOT_SIGNER
    )
    kinds, said = _kinds(home), sentences(_their_texts(home, who)) if asked else []
    for i, entry in enumerate(asked):
        why = whole_why or (TOO_MANY if len(kept) >= MAX_KEPT else _why(entry, kinds, said))
        if why:
            notes.append({"code": "preference_dropped", "answer": i + 1, "what": why})
        else:
            quote, about = " ".join(entry["quote"].split()), entry.get("about", "wording")
            kept.append({"quote": quote, "kind": canonical(entry["kind"]), "about": about, "signer": signer})
    (home / KEPT).write_text(json.dumps(kept, indent=1), encoding="utf-8")
    return notes


Seat = Callable[[str, dict[str, Any]], dict[str, Any]]


def _state(got: dict[str, Any]) -> str:
    """What one answer leaves: kept, refused for good, or asked again later."""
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
        try:
            ask = {"owed_id": owed_id, **{k: p.get(k) for k in ("quote", "kind", "signer")}}
            got = seat("handover_prefer", {**ask, "about": p.get("about") or "wording"})
            got = got if isinstance(got, dict) else {"ok": False, "error": "no_answer"}
        except Exception as exc:  # noqa: BLE001 - recorded, never raised: the delivery already went
            got = {"ok": False, "error": type(exc).__name__}
        said = {k: got.get(k) for k in ("ok", "accepted", "already_recorded", "proposal_id", "reason", "error")}
        row = {"kind": p.get("kind"), "owed_id": owed_id, **{k: v for k, v in said.items() if v is not None}}
        out.append({**row, "state": _state(got), "tries": tries + 1})
    if out:
        (home / RECORDED).parent.mkdir(parents=True, exist_ok=True)
        (home / RECORDED).write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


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


__all__ = [
    "ABOUT",
    "BUDGET_S",
    "KEPT",
    "MAX_CHARS",
    "MAX_KEPT",
    "MAX_TRIES",
    "MIN_CHARS",
    "RECORDED",
    "after_delivery",
    "canonical",
    "checked",
    "sentences",
    "whole",
]
