"""The request's asks, read as the revise lane reads them, fixed before the
agent reads anything, and the check that every one is answered.

WHY (2026-11-30). The redo census of the drafting lane's later rounds found the
top real failure was an ask the earlier round missed (9 of 20), and never a
wrong fact (0). So the finisher's edits answer the request ask by ask.

WHY THE REVISE LANE'S READING (2026-12-04). The finisher finishes a revision
the revise lane began, so it reads the email exactly as that lane does
(``revise/instructions.py``: one model call listing every change he asks, in
his order, then code's checks of every quote and number) and never with a
reader of its own. A reader of its own, a finisher classifier with code's
"one simple ask" checks, held all 20 of the A&P revision requests in the $0
replay of 2026-12-04, 5 of them falsely. The agent still never chooses or
declares asks.

THE LIST (:func:`read`), fixed at pull time and frozen beside the base
(``finish.inputs``):

* the revise lane's own reading of this job when it made one
  (``data/instructions.json``, or the refused read it kept,
  ``instructions.refused.json``, checked again by the lane's own
  ``instructions.check`` at $0), and only when no later email was added to
  the thread; else the lane's ``instructions.read`` now, on the firm's audit
  model as the lane asks it, its cost on the job's ledger;
* a reading the lane itself refuses (a quote not in the email, a number no
  kept quote holds, two tries) is ``ask_unread``, as the lane holds it;
* every change becomes one ask, in his order, its numbers the ones code read
  in his quote: what the lane makes, what it leaves because no standard
  change writes it in a response, and a fact for several responses;
* two changes the lane leaves cannot be finished here, and hold before any
  session: one to no response's words (a caption, a table, a new response:
  ``ask_outside_responses``, as the lane's checks refuse any change outside
  the responses) and one naming no response (``ask_names_no_response``: no
  response may change for it, ``lane.py``'s ``response_unasked``);
* each ask names response numbers, and each must change (``lane.py``:
  ``ask_partly_done``); no response another ask does not name may change.

At finish (:func:`coverage`): every row names a frozen ask (``ask_missing`` /
``ask_unknown``) and every frozen ask has a row (``ask_uncovered``). The
RESIDUE (:func:`residue`) is every run of the own text's words no quote covers;
the hold-only reader (``reader.py``) reads it.

WHAT IS STILL TRUSTED TO A MODEL. The lane's reading lists the changes; code
checks each quote is his and every response number he names is inside one.
A change he asks with no response number that the reading leaves out of its
list is caught only by the reader's residue read, and a two-part change
inside one numbered quote only by the reader's ``met``: the same trust the
revise lane's own delivery carries.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..revise import instructions as ins_mod
from ..verify.items import parse_json
from .edits import Reason

#: Where the quoted history of a reply starts: nothing below it is this email's
#: (until a later email's attributed line, ``_ADDED``).
_HISTORY = re.compile(
    r"^\s*(?:>|on .{3,200} wrote:\s*$|from:\s|sent:\s|-{2,}\s*original message|_{5,}|sent from my )",
    re.I,
)
#: "On <date>, <name>" whose "wrote:" wraps onto the next line.
_ON = re.compile(r"^\s*on\s.{3,200}$", re.I)
_WROTE = re.compile(r"^.{0,200}\bwrote:\s*$", re.I)
#: The attributed line ``request_additions.attributed`` puts above a later
#: email's words: ours, not the attorney's, so never part of the own text.
_ADDED = re.compile(r"^\s*Added by .{1,200} in the same email thread:\s*$")
_WORD = re.compile(r"\w+")
MAX_ASKS = 60
#: The revise lane's saved reading (``revise/book_run.INSTRUCTIONS``) and its
#: kept refusal (``revise/instructions_replay.REFUSED``), in the job's data dir.
SAVED, REFUSED = "instructions.json", "instructions.refused.json"
OUTSIDE = "ask_outside_responses"
UNREAD, NO_RESPONSE = "ask_unread", "ask_names_no_response"
#: The lane's reasons for a change it leaves that the finisher cannot finish.
CANNOT = {"no_standard_change": OUTSIDE, "no_response_named": NO_RESPONSE}
ModelAsk = Callable[[str, str, str, int], str]


class Hold(Exception):
    """An ask list code will not hand to the agent: the job is held at pull."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def strip_history(text: str) -> list[str]:
    """The email's lines with every quoted history cut ("> " lines, and from
    an "On ... wrote:" or forwarded header to the next later email's
    attributed line, which is kept)."""
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    skipping = False
    for i, line in enumerate(lines):
        if _ADDED.match(line):
            skipping = False
            out.append(line)
            continue
        if skipping:
            continue
        wrapped = _ON.match(line) and i + 1 < len(lines) and _WROTE.match(lines[i + 1])
        if _HISTORY.match(line) or wrapped:
            skipping = True
            continue
        out.append(line)
    return out


def own_lines(request_text: str) -> list[str]:
    """The email's own lines that hold a word, in order: history cut, the
    attributed lines dropped, nothing else (a signature, a P.S., a greeting
    all stay; the reader's residue read sees what no quote covers)."""
    return [x.strip() for x in strip_history(request_text) if not _ADDED.match(x) and _WORD.search(x)]


def own_text(request_text: str) -> str:
    """The request's own words, quoted history cut: where a new fact may be
    found (``facts.py``), and what the frozen asks are tied to."""
    return "\n".join(own_lines(request_text))


@dataclass(frozen=True)
class Ask:
    """One frozen ask: its number, the attorney's words (``quote``), the own
    line it stands in (1-based) and the response numbers code read in it."""

    i: int
    quote: str
    line: int = 0
    numbers: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        return {"i": self.i, "quote": self.quote, "line": self.line, "numbers": list(self.numbers)}


def thawed(raw: Any) -> list[Ask]:
    """The frozen list as ``as_dict`` wrote it; [] for anything else."""
    out = []
    for a in raw if isinstance(raw, list) else []:
        if isinstance(a, dict) and isinstance(a.get("i"), int) and isinstance(a.get("quote"), str):
            nums = tuple(str(n) for n in a.get("numbers") or [])
            out.append(Ask(a["i"], a["quote"], int(a.get("line") or 0), nums))
    return out


# ---- the reading: the revise lane's, for this job ----------------------------------------
@dataclass(frozen=True)
class Reading:
    """What reading the email needs: the firm's phrase book and the audit
    model's call (paid, made only when the lane's own reading is not saved)."""

    book: Any
    ask: ModelAsk | None


def docs_of(data: Path, pre: Any) -> list[ins_mod.Doc]:
    """The documents in scope as the revise lane listed them
    (``units/NN/base.json``), else the finisher's base as the preflight read it."""
    out = []
    units = data / "units"
    for p in sorted(units.glob("*/base.json")) if units.is_dir() else []:
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
            out.append(ins_mod.Doc(p.parent.name, str(b["set_type"]), tuple(str(n) for n in b["numbers"])))
        except (OSError, ValueError, KeyError, TypeError):
            return []
    if out or pre is None:
        return out
    return [ins_mod.Doc("00", str(pre.set_type or ""), tuple(str(n) for n in pre.doc.by_number()))]


def _added(request: str) -> bool:
    return any(_ADDED.match(x) for x in str(request or "").splitlines())


def saved(data: Path, request: str, docs: list[ins_mod.Doc], book: Any) -> ins_mod.Read | None:
    """The revise lane's own reading of this job, when it kept one and no later
    email was added since; ``Hold(ask_unread)`` when the lane refused it."""
    if _added(request):
        return None
    try:
        return ins_mod.Read.from_dict(json.loads((data / SAVED).read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        body = json.loads((data / REFUSED).read_text(encoding="utf-8"))
        answer = str(body["answers"][-1])
        kept = [
            ins_mod.Doc(str(x["key"]), str(x["set_type"]), tuple(str(n) for n in x["numbers"])) for x in body["docs"]
        ]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None
    if str(body.get("email") or "") != str(request or ""):
        return None  # the email changed since the lane read it: read it again
    return _checked(parse_json(answer), request, kept or docs, book)


def _checked(raw: Any, request: str, docs: list[ins_mod.Doc], book: Any) -> ins_mod.Read:
    """The lane's own check of a reading (``instructions.check``, $0);
    ``Hold(ask_unread)`` for any problem it finds, as the lane refuses it."""
    got, problems = ins_mod.check(raw, request, docs, book)
    if problems:
        raise Hold(UNREAD, "the revise lane could not read the email: " + "; ".join(problems)[:240])
    return got


def answered(raw: Any, request: str, docs: list[ins_mod.Doc], book: Any) -> list[Ask]:
    """The asks a reading in the lane's shape (``{"items": [...]}``, a saved
    model answer or a hand answer key) makes, through the lane's own check ($0)."""
    return from_read(_checked(raw, request, docs, book), request)


def read(data: Path, request: str, docs: list[ins_mod.Doc], reading: Reading) -> list[Ask]:
    """The frozen ask list: the lane's saved reading, else the lane's reading
    now (paid); ``Hold`` when the lane refuses it or a change cannot be finished."""
    got = saved(data, request, docs, reading.book)
    if got is None:
        if reading.ask is None:
            raise Hold(UNREAD, "no model to read the email's changes with")
        try:
            got = ins_mod.read(request, docs, reading.book, reading.ask)
        except ins_mod.InstructionsLeft as exc:
            got = exc.read
        except ins_mod.InstructionsRefused as exc:
            raise Hold(UNREAD, f"the revise lane could not read the email: {exc}"[:300]) from None
        except Exception as exc:  # noqa: BLE001 - a failed reading holds; it never passes
            raise Hold(UNREAD, f"the email was not read ({type(exc).__name__})") from None
    return from_read(got, request)


def _where(quote: str, own: list[str]) -> int:
    """The own line (1-based) the quote stands in, else 0."""
    return next((n for n, x in enumerate(own, start=1) if quote in " ".join(x.split())), 0)


def from_read(got: ins_mod.Read, request: str) -> list[Ask]:
    """One ask per quote the reading kept, in his order, its numbers every
    response the reading placed under that quote; ``Hold`` for a change the
    finisher cannot finish (``CANNOT``) or a reading of no change."""
    items: list[tuple[str, tuple[str, ...]]] = []
    for x in got.left:
        if x.why in CANNOT:
            raise Hold(CANNOT[x.why], f"{ins_mod.LEFT_WHY.get(x.why, x.why)}: {x.quote[:160]!r}")
        items.append((x.quote, x.numbers))
    items += [(i.quote, i.numbers) for v in got.instructions.values() for i in v]
    items += [(f.quote, (f.number,)) for f in got.facts]
    merged: dict[str, tuple[str, ...]] = {}
    for quote, nums in items:
        merged[quote] = tuple(dict.fromkeys([*merged.get(quote, ()), *nums]))
    if not merged:
        raise Hold(UNREAD, "the email was read as asking no change")
    if len(merged) > MAX_ASKS:
        raise Hold(UNREAD, f"{len(merged)} asks; at most {MAX_ASKS} are finished")
    own = own_lines(request)
    words = [t[3] for t in _tokens(own)]

    def at(quote: str) -> int:
        p = _places(words, quote)
        return p[0] if p else len(words)

    order = sorted(merged, key=at)
    return [Ask(k, q, _where(q, own), merged[q]) for k, q in enumerate(order, start=1)]


def _tokens(lines: list[str]) -> list[tuple[int, int, int, str]]:
    """(line, start, end, lowercased word) for every word of the own lines."""
    return [(n, m.start(), m.end(), m.group(0).lower()) for n, x in enumerate(lines) for m in _WORD.finditer(x)]


def _places(words: list[str], quote: str) -> list[int]:
    """Where the quote's words start among ``words``, every occurrence."""
    q = [w.lower() for w in _WORD.findall(quote)]
    if not q:
        return []
    return [s for s in range(len(words) - len(q) + 1) if words[s : s + len(q)] == q]


def tied(asks: list[Ask], base_sha: str, request: str) -> dict[str, Any]:
    """The frozen list as ``inputs.json`` keeps it: tied to the base it was
    read against and to the email's own text (a later email re-reads)."""
    return {"base_sha256": base_sha, "request_sha256": request_sha(request), "list": [a.as_dict() for a in asks]}


def request_sha(request: str) -> str:
    import hashlib

    return hashlib.sha256(json.dumps(own_lines(request)).encode("utf-8")).hexdigest()


def frozen(kept: Any, base_sha: str, request: str) -> list[Ask] | None:
    """The frozen list when ``kept`` is tied to this base and this email; else None."""
    if not isinstance(kept, dict) or kept.get("base_sha256") != base_sha:
        return None
    if kept.get("request_sha256") != request_sha(request):
        return None
    got = thawed(kept.get("list"))
    return got or None


# ---- finish: coverage, the residue and the lines --------------------------------------------
def coverage(asks: list[Ask], served: list[int | None]) -> list[Reason]:
    """Every row names a frozen ask; every frozen ask has a row."""
    ids = {a.i for a in asks}
    why = []
    for i, a in enumerate(served):
        if a is None:
            why.append(Reason("ask_missing", i, "every row names the ask it serves"))
        elif a not in ids:
            why.append(Reason("ask_unknown", i, f"ask {a} is not one of the email's asks"))
    why += [
        Reason("ask_uncovered", None, f"ask {a.i} has no edit: {a.quote[:160]!r}") for a in asks if a.i not in served
    ]
    return why


def _cover(lines: list[str], asks: list[Ask]) -> list[set[int]]:
    """Per word of the own lines, the ask whose quote covers it (a quote placed once)."""
    toks = _tokens(lines)
    words = [t[3] for t in toks]
    by: list[set[int]] = [set() for _ in toks]
    for a in asks:
        at = _places(words, a.quote)
        if len(at) != 1:
            continue
        for k in range(at[0], at[0] + len(_WORD.findall(a.quote))):
            by[k].add(a.i)
    return by


def residue(lines: list[str], asks: list[Ask]) -> list[dict[str, Any]]:
    """Every run of own-text words no quote covers: {"line": n (1-based), "text"}."""
    toks, by = _tokens(lines), _cover(lines, asks)
    out: list[dict[str, Any]] = []
    run: list[int] = []

    def flush() -> None:
        if run:
            n = toks[run[0]][0]
            out.append({"line": n + 1, "text": lines[n][toks[run[0]][1] : toks[run[-1]][2]]})
            run.clear()

    for k, t in enumerate(toks):
        if by[k] and run:
            flush()
        if not by[k]:
            if run and toks[run[-1]][0] != t[0]:
                flush()
            run.append(k)
    flush()
    return out


def reassembles(lines: list[str], asks: list[Ask]) -> bool:
    """Every own-text word is covered by a quote or in the residue, once."""
    by = _cover(lines, asks)
    covered = sum(1 for b in by if b)
    left = sum(len(_WORD.findall(r["text"])) for r in residue(lines, asks))
    return covered + left == len(by)


def lines(own: list[str], asks: list[Ask], blocks_by_ask: dict[int, list[int]]) -> list[dict[str, Any]]:
    """Each own-text line, in order, with what answered it: ``edited`` (the
    blocks the rows of its asks touched) or ``not_asked`` (no ask's words)."""
    toks, by = _tokens(own), _cover(own, asks)
    out: list[dict[str, Any]] = []
    for n, text in enumerate(own):
        hit = set().union(*[by[k] for k, t in enumerate(toks) if t[0] == n] or [set()])
        edited = sorted({b for a in hit for b in blocks_by_ask.get(a, [])})
        out.append({"i": n + 1, "text": text, "status": "edited" if edited else "not_asked", "blocks": edited})
    return out


__all__ = [
    "NO_RESPONSE",
    "OUTSIDE",
    "UNREAD",
    "Ask",
    "Hold",
    "Reading",
    "docs_of",
    "answered",
    "from_read",
    "read",
    "saved",
    "coverage",
    "frozen",
    "lines",
    "own_lines",
    "own_text",
    "reassembles",
    "request_sha",
    "residue",
    "strip_history",
    "thawed",
    "tied",
]
