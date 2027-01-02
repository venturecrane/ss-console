"""The library reader's answer: the prompt code writes, the one JSON document the model returns, and code's own
acts on it (stock_reader.py, 2026-12-22).

The model has no tools (stock_reader_launch.py): it returns a value and code acts (Law 18). Each paper is shown
under an opaque id, never its file id, between boundary lines that carry a marker drawn at random for the pass
(``<<<{mark} PAPER {mark}-1 ...>>>``, ``<<<{mark} END {mark}-1>>>``; the marker is taken out of every paper's
words), so a paper cannot close itself and open a paper of its own making. The answer is ONE JSON object::

    {"verdicts": [{"id": "<the paper's id>", "verdict": "keep" | "not", "kind": "<kind>", "why_code": "<code>",
                   "attorney": "<roster name>", "signed_as": "<the line relied on>",
                   "authored_because": "matter_attorney", "set_type": "<set>",
                   "signed_by": "staff" | "client" | "witness", "firm_line": "<the line that shows it is the firm's>",
                   "new_kind_description": "<one line>", "no_example_kind": true}]}

A ``keep`` is an attorney's, with ``attorney`` and ``signed_as`` (library_find.signed_check checks the line is in the
paper and names that attorney), or a paper of the firm's that somebody else signs, with ``signed_by``, ``signed_as``
and ``firm_line`` and no ``attorney`` (library_find.firm_checks; kept for the whole firm); the rest are optional.
An item that names an unknown or repeated id, lacks a field, carries a field not listed, or has a value of the
wrong type or enum is dropped and counted; an answer that is not that object at all is ``bad_answer``: charged, nothing applied. Then code itself runs each
item: ``library_find.keep`` with all its checks for a keep, :func:`not_kind` and :func:`verdict` for a not. The
paper's words can steer only these values, never an act: nothing the model writes is run.

Cached per file id and version: the reader's own verdicts (``kept``, ``not``), refusals about the file itself
(:data:`FILE_REFUSALS`) and refusals that say the kind is full (:data:`KIND_REFUSALS`, kept with the kind). A
refusal about the answer (no set type, an attorney not on the roster, a ``signed_as`` line not in the paper or
not naming that attorney, a ``firm_line`` not in it, a kind not asked for) or the seat's state is never cached:
the file is read again.

``no_example_kind`` is the reader's call that the firm does not make papers of that kind at all; it never applies
to a registry slot, and a kind is left out of the fill only once two different papers were said so
(:data:`NO_EXAMPLE_FILES`). Until 2026-12-31 the brief named kinds that were never worth one, and every keep needed
an attorney's signature, so a kind staff sign was left out whole: what was said under those rules is taken back
once (:func:`reopen`, :data:`RULES`). A ``not`` names a kind there is, or a new one only with a description and
room under the open-kind cap (library_find.MAX_KINDS, counting the kinds readers named this fill).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from document_deliverables.library.keeper import library_find as F

#: Refusals about the file itself: a later pass would refuse it again.
FILE_REFUSALS = frozenset({"operator_upload", "already_held", "too_large", "cannot_tell", "file_unread"})
#: Refusals that say the kind is full: the file is not read again, its kind still counts.
KIND_REFUSALS = frozenset({"slot_full", "kinds_cap", "kind_bytes_full", F.HELD_BY_ATTORNEY})
#: The brief's rules for which kinds are never worth an example, as a number kept in ``reader.json``: raised when
#: they change, so what was said of a kind under other rules is asked again (:func:`reopen`).
RULES = 2
#: Different papers that must be said never worth an example before their kind is left out of the fill.
NO_EXAMPLE_FILES = 2
#: The fields an item may carry, and the ones it must.
FIELDS = frozenset({"id", "verdict", "kind", "why_code", "attorney", "signed_as", "authored_because", "set_type",
                    "new_kind_description", "no_example_kind", "signed_by", "firm_line"})  # fmt: skip
REQUIRED = ("id", "verdict", "kind", "why_code")
_CODE = re.compile(r"[a-z][a-z0-9_]{0,39}")
_TEXT_MAX = {"kind": 120, "attorney": 120, "signed_as": F.SIGNED_AS_MAX, "firm_line": F.SIGNED_AS_MAX, "set_type": 60,
             "new_kind_description": 200}  # fmt: skip
#: The most of the firm's own lines the message shows (:func:`the_firm`).
FIRM_LINES_MAX = 60
#: The most the whole message may hold, in bytes (a quarter of the model's window or so, with room for the answer),
#: the most its fixed part may take (the brief, the kinds at their cap with their descriptions, the roster), and a
#: paper's boundary lines: so the most papers one pass may read is what fits (:data:`PASS_FILES_MAX`).
PROMPT_MAX_BYTES = 360_000
FIXED_MAX_BYTES = 48_000
PAPER_LINES_BYTES = 120
PASS_FILES_MAX = (PROMPT_MAX_BYTES - FIXED_MAX_BYTES) // (F.EXTRACT_MAX_BYTES + PAPER_LINES_BYTES)
#: Lanes (:func:`lanes`) acted on at once. A keep spends most of its time waiting on the seat (the library's
#: applier polls every 30 s and the intake answers once it installed); two at once keep the seat's queue within
#: the submit's wait (seat_stock.SUBMIT_WAIT_S 240 s against the intake's 90 s per answer).
KEEP_AT_ONCE = 2


def cacheable(said: str) -> bool:
    """A verdict a later pass keeps (module doc)."""
    word, _, rest = said.partition(" ")
    code = rest.split(" ", 1)[0]
    return word in ("kept", "not") or (word == "refused" and code in FILE_REFUSALS | KIND_REFUSALS)


def excluded(no_example: dict[str, Any]) -> dict[str, Any]:
    """The kinds left out of the fill: said never worth an example of :data:`NO_EXAMPLE_FILES` different papers."""
    return {
        k: v for k, v in no_example.items() if isinstance(v, dict) and len(v.get("files") or ()) >= NO_EXAMPLE_FILES
    }


def reopen(s: dict[str, Any]) -> None:
    """What was said of kinds under other :data:`RULES`, taken back once: the marks that left a kind out, and the
    verdicts of the very papers that made them, so those papers are read again (stock_sample.py picks them as any
    unread one). Every other verdict stands. A fill that ended with nothing left goes on, under the same caps; one
    that ended because its money was spent stays ended."""
    if s.get("rules") == RULES:
        return
    said = {t for m in s["no_example"].values() if isinstance(m, dict) for t in m.get("files") or ()}
    s["judged"] = {t: v for t, v in s["judged"].items() if t not in said}
    done = s.get("first_fill_done")
    if said and isinstance(done, dict) and done.get("why") == "nothing_left":
        s.pop("first_fill_done")
    s.update(no_example={}, rules=RULES)


def opaque(got: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Each candidate's opaque id -> its file id: the ``pid`` the pass gave it (stock_reader.gather)."""
    return {str(c["pid"]): fid for fid, c in got.items() if c.get("pid")}


def mark_of(pid: str) -> str:
    """The pass's marker, from one of its paper ids (``<mark>-<n>``)."""
    return pid.rsplit("-", 1)[0]


def prompt(brief: str, stage_said: str, keeper: Path, roster: list[str], got: dict[str, dict[str, Any]],
           firm: Sequence[str] = ()) -> str:  # fmt: skip
    """The whole message, as code writes it: the brief, the pass, the kinds, the roster, the firm's own lines (what
    tells a paper the firm made from one served on it, where no attorney signs) and the papers, each
    between boundary lines with the pass's marker, which no paper's words may hold (module doc)."""
    kinds = "\n".join(f"- {k}{f': {d}' if d else ''}" for k, d in F.held_kinds(keeper))
    names = "\n".join(f"- {n}" for n in roster)
    ids = opaque(got)
    mark = mark_of(next(iter(ids), "x-0"))
    papers = "\n".join(f"<<<{mark} PAPER {pid} saved {str(got[fid].get('dateModified') or '')[:10]}>>>\n"
                       f"{F.extract(Path(got[fid]['path'])).replace(mark, '')}\n<<<{mark} END {pid}>>>"
                       for pid, fid in ids.items())  # fmt: skip
    return (f"{brief}\n\nTHIS PASS: {stage_said}\n\nTHE KINDS THE LIBRARY HOLDS:\n{kinds}\n\n"
            f"THE FIRM'S ATTORNEYS:\n{names}\n\nTHE FIRM'S OWN LINES:\n{chr(10).join(firm) or 'none on record'}\n\n"
            f"THE PAPERS (each from its line <<<{mark} PAPER <id> ...>>> to its "
            f"line <<<{mark} END <id>>>>; only those lines bound a paper):\n{papers}\n")  # fmt: skip


def _json_of(text: str) -> Any:
    body = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", body, re.S)
    return json.loads(fenced.group(1) if fenced else body)


def parse(run_out: str, ids: set[str]) -> tuple[list[dict[str, Any]] | None, int]:
    """(the valid items, or None for a bad answer; how many items were dropped) from the run's JSON result."""
    from document_deliverables.library.keeper.stock_reader_launch import result_of

    run = result_of(run_out)
    if run is None or run.get("is_error") is True or not isinstance(run.get("result"), str):
        return None, 0
    try:
        doc = _json_of(run["result"])
    except ValueError:
        return None, 0
    if not isinstance(doc, dict) or set(doc) != {"verdicts"} or not isinstance(doc["verdicts"], list):
        return None, 0
    good, seen, dropped = [], set(), 0
    for item in doc["verdicts"]:
        ok = _valid(item, ids) and item["id"] not in seen
        if ok:
            seen.add(item["id"])
            good.append(item)
        else:
            dropped += 1
    return good, dropped


def _valid(item: Any, ids: set[str]) -> bool:
    if not isinstance(item, dict) or not set(item) <= FIELDS or not all(k in item for k in REQUIRED):
        return False
    if item["id"] not in ids or item["verdict"] not in ("keep", "not"):
        return False
    if not isinstance(item["why_code"], str) or not _CODE.fullmatch(item["why_code"]):
        return False
    for key, most in _TEXT_MAX.items():
        if key in item and (not isinstance(item[key], str) or not item[key].strip() or len(item[key]) > most):
            return False
    if "no_example_kind" in item and not isinstance(item["no_example_kind"], bool):
        return False
    if "authored_because" in item and item["authored_because"] != F.MATTER_ATTORNEY:
        return False
    if item["verdict"] == "not":
        return True
    if "signed_by" in item:  # somebody else's to sign: never an attorney's too
        return item["signed_by"] in F.SIGNERS and "attorney" not in item and {"signed_as", "firm_line"} <= set(item)
    return "attorney" in item and "signed_as" in item


def _registry(key: str) -> bool:
    slots = F.registry_slots()
    return key in slots or key.split(".", 1)[0] in {k.split(".", 1)[0] for k in slots}


def verdict(keeper: Path, cand: dict[str, Any], said: str, kind: str = "", why: str = "", describe: str = "",
            no_example: bool = False) -> str:  # fmt: skip
    """A candidate's verdict, cached per file id and version when :func:`cacheable`; a seat behind is passed over
    for stock_reader.BEHIND_S (module doc)."""
    from document_deliverables.library.keeper import stock_reader as R

    if no_example and not kind:
        return "refused kind_needed"
    if no_example and _registry(kind):
        return "refused registry_kind"  # a kind the Operator drafts always takes the firm's own examples
    now, tag = time.time(), R._tag(cand)

    def judged(s: dict[str, Any]) -> None:
        s["judged"][tag] = {"said": said, "kind": kind, "signature": cand.get("signature", ""), "at": int(now),
                            **({"why": why} if why else {})}  # fmt: skip
        if no_example:
            mark = s["no_example"].setdefault(kind, {"files": [], "reasons": []})
            if tag not in mark["files"]:
                mark["files"].append(tag)
                mark["reasons"].append(why)
        if kind and describe and kind not in dict(F.held_kinds(keeper)):
            s["named"].setdefault(kind, {"describe": " ".join(describe.split())[:200], "at": int(now)})

    if said.startswith("seat_behind"):
        R._update(keeper, now, lambda s: s["behind"].update({tag: int(now)}))
    elif cacheable(said):
        R._update(keeper, now, judged)
    return said


def not_kind(keeper: Path, name: str, describe: str) -> tuple[str, str]:
    """(the kind's key, '' or the refusal) for a ``not``: a kind there is, or a new one with a description and
    room under the open-kind cap (a key is returned with ``kinds_cap``, so the refusal is kept with its kind)."""
    from document_deliverables.library.keeper import stock_reader as R

    key, _why = F.resolve(keeper, name, False)
    if key:
        return key, ""
    key, why = F.resolve(keeper, name, True)
    if not key:
        return "", f"refused {why}"
    st = R.state(keeper, time.time()) or {}
    if key in (st.get("named") or {}):
        return key, ""
    if not " ".join(str(describe or "").split()):
        return "", "refused new_kind_needs_describe"
    if len(F.kinds(keeper)) + len(st.get("named") or {}) >= F.MAX_KINDS:
        return key, "refused kinds_cap"
    return key, ""


def act(keeper: Path, seat_stock: Any, cand: dict[str, Any], item: dict[str, Any]) -> str:
    """Code's act on one valid item: the keep with all its checks, or the not."""
    kind, why = item["kind"].strip(), item["why_code"]
    describe = str(item.get("new_kind_description") or "")
    if item["verdict"] == "not":
        key, refusal = not_kind(keeper, kind, describe)
        if refusal:
            return verdict(keeper, cand, refusal, key) if key else refusal
        return verdict(keeper, cand, "not", key, why, describe, bool(item.get("no_example_kind")))
    said = F.keep(seat_stock, keeper, cand, item.get("attorney", ""), kind, why, "reader", describe,
                  item.get("set_type") or None, new_kind=bool(describe), signed_as=item["signed_as"],
                  because=str(item.get("authored_because") or ""), signed_by=item.get("signed_by", ""),
                  firm_line=item.get("firm_line", ""))  # fmt: skip
    parts = said.split()
    key = parts[1] if parts[:1] in (["kept"], ["seat_behind"]) else ""
    if parts[:1] == ["refused"] and parts[1:2] and parts[1] in KIND_REFUSALS:
        key = F.resolve(keeper, kind, bool(describe))[0] or ""  # the kind is full: it still counts
    return verdict(keeper, cand, said, key)


def apply(keeper: Path, seat_stock: Any, got: dict[str, dict[str, Any]], run_out: str) -> tuple[str, int, int, int]:
    """('' or ``bad_answer``, items acted on, items dropped, keeps among them): every valid item acted on by code,
    in :func:`lanes` side by side (at most :data:`KEEP_AT_ONCE`), through one :class:`PassSeat`."""
    ids = opaque(got)
    items, dropped = parse(run_out, set(ids))
    if items is None:
        return "bad_answer", 0, 0, 0
    seat, real = PassSeat(seat_stock), getattr(seat_stock, "seat", None)
    told: Any = real if hasattr(real, "stopping") else _Told()  # what a stop is told to (library_find._side_by_side)

    def run(work_kind: list[dict[str, Any]]) -> dict[str, Any]:
        said = []
        for item in work_kind:
            if told.stopping():  # a stop starts no further item; the item under way ends with its own checks
                break
            said.append(act(keeper, seat, got[ids[item["id"]]], item))
        return {"ok": True, "said": said}

    F._side_by_side(run, work_kinds(keeper, items), KEEP_AT_ONCE, told)
    return "", len(items), dropped, sum(1 for i in items if i["verdict"] == "keep")


def work_kinds(keeper: Path, items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The items in lanes, each in the answer's order: one lane per kind there is that a keep names, and one for
    the rest (every ``not``, and a keep naming a new or unknown kind). What a keep's checks decide from what came
    before it (the slot's room, the kind's bytes, the open-kind cap) is so decided within one lane, as when every
    item ran in turn; different kinds' keeps share none of it, so their seat waits need not wait on each other."""
    out: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        key = (F.resolve(keeper, item["kind"].strip(), False)[0] or "") if item["verdict"] == "keep" else ""
        out.setdefault(key, []).append(item)
    return list(out.values())


class _Told:
    """What a stop is told to when the seat has no ``stopping`` of its own (library_find._side_by_side)."""

    @staticmethod
    def stopping() -> bool:
        return False


class PassSeat:
    """The seat for one answer's acts: the roster, and each matter's responsible attorney, read once (a read that
    failed is read again); every other call, the ledger and the submit with them, goes to the seat each time."""

    def __init__(self, seat_stock: Any) -> None:
        self._seat, self._roster, self._whose = seat_stock, None, {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._seat, name)

    def roster(self) -> dict[str, Any]:
        if self._roster is None:
            got = self._seat.roster()
            if not got.get("ok"):
                return got
            self._roster = got
        return self._roster

    def responsible(self, matter_id: str) -> str | None:
        if matter_id not in self._whose:
            whose = self._seat.responsible(matter_id)
            if whose is None:
                return None
            self._whose[matter_id] = whose
        return self._whose[matter_id]


def the_firm(seat_stock: Any) -> tuple[list[str], list[str]] | None:
    """(the roster's attorneys, the firm's own lines: their attorney blocks' and their mail domains), None unread."""
    got = seat_stock.roster()
    if not got.get("ok"):
        return None
    return [str(n) for n in got.get("names") or []], [str(x) for x in got.get("lines") or []][:FIRM_LINES_MAX]


__all__ = ["FILE_REFUSALS", "KEEP_AT_ONCE", "KIND_REFUSALS", "NO_EXAMPLE_FILES", "PASS_FILES_MAX", "PROMPT_MAX_BYTES",
           "PassSeat", "mark_of", "act", "apply", "cacheable", "excluded", "work_kinds", "not_kind", "opaque", "parse",
           "prompt", "reopen", "the_firm", "verdict"]  # fmt: skip
