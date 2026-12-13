"""A document kind that plans its request before it drafts (planner design v2, PR 2): the request planner's
order (packs/law_ca/work_order), read inside the kind's own job, and one document drafted per line of it.

Why. Drafting took a request whole: "to each defendant still in the action" was one request, so a request
that named several parties, or none by name, was finished by hand (two requests on 2026-12-09).

The steps, declared in the kind's kind.toml before ``draft``:

- ``order_index`` (code, unpaid): the planner's index (work_order ``index_step``): the matter's listing, its
  party records and the request's own words, and the sets code reads from them: the sets the request names,
  form interrogatories among them (2026-12-13), or, when it names none, the default sets
  (propounded.default_sets: the form beside the three only where the library step found the firm's own
  served form sets). A request code reads no set from asks the kind's one fixed question, ``set_unclear``.
- ``order`` (agent): the planner's read (work_order ``read``), checked by code (records_contract.order). An
  order code holds (``order.HELD``) drafts nothing and asks the firm nothing: the seat driver ends it
  ``needs_smd:<code>`` (workrunner_adapters/seat_order.py). Who the parties are is never a question to the
  firm. The order's set types must be the sets code reads from the request (documents/propounded.py ``read``,
  which the drafter is told), else it holds ``order_sets_differ``: the two never disagree in one draft.

A revision skips both: the delivered documents already name their parties (documents/revise/flow.py).

The draft (documents/job.py): the drafter is told the plan (``brief``): one document per line, its party as
the papers print it, its role where the order gives one, and the line's number in result.json. Code then
names each Word file for its party and role (``rename``), so two sets never share a name, and checks that
every line has exactly one document and every document one line (``findings``, held after its one revision
as ``plan_not_followed``). The reply's words about who is covered are the order's own fixed lines
(records_contract.order ``reply_lines``), carried to the seat in the delivery record.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.documents import propounded
from packs.law_ca.work_order import job as work_order
from records_contract import order
from workrunner.api import Ask, Ctx, Done, NeedHelp, Outcome

INDEX, ORDER = "order_index", "order"
#: The order's set types are not the sets code read from the request: held, nothing drafted (kind.toml).
SETS_DIFFER = "order_sets_differ"
#: A draft that left a line of the plan without its document, or made one for no line: held after one revision.
NOT_FOLLOWED = "plan_not_followed"
#: Every stop of the plan that waits on SMD and never on the firm.
NEEDS_SMD = (*order.HELD, SETS_DIFFER)
#: Characters a file name in the firm's system never carries.
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
MAX_NAME = 180


@dataclass(frozen=True)
class Line:
    """One line of the order: its number, the set it makes, the party as the papers print it, and its role."""

    n: int
    set_type: str
    party: str
    role: str | None


def _revising(ctx: Ctx) -> bool:
    return ctx.inputs().get("revise") is True


SKIPPED = {"skipped": "revision"}


#: The kind's one fixed question when the request names no set the planner can plan (form interrogatories only):
#: asked exactly as the drafter asked it before the plan (kind.toml ``[questions.set_unclear]``), never held.
NO_SET = "set_unclear"


#: The index result's record of the sets code read from the request and the firm's answer.
SETS_KEY = "sets"
#: The index result's record of what a request that names no set means for this job (the planner is told it).
DEFAULT_KEY = "default_sets"
#: The index result's record that the request named no set and the library was not ready for the form, so the
#: form was not prepared (the note says so: documents/forms_step.py).
FORM_SKIPPED_KEY = "form_not_prepared"
#: The index result's record that the firm's own words named form interrogatories: only then does a form that
#: cannot be filled hold the job; a form the default sets brought in is dropped with a note line instead.
FORM_NAMED_KEY = "form_named"


def forms_ready(ctx: Ctx) -> bool:
    """Whether the job's library step found the firm's own served form sets on the current form; a library
    step run before it recorded this (an in-flight job of version 4) says no."""
    try:
        held = ctx.result_of("library")
    except Exception:  # noqa: BLE001 - no library result (a stand-in, or a step that never ran): not ready
        return False
    return isinstance(held, dict) and held.get("forms_ready") is True


def index_step(ctx: Ctx) -> Outcome:
    """The planner's index; a revision plans nothing. A request that names no set this kind makes (form
    interrogatories only) asks the kind's fixed question before anything is read or paid for. Once the firm
    has answered it, the sets are read from the request's words and the answer together (propounded.words,
    the drafter's own reading), the planner reads the answer with the request, and the sets read are kept
    for the order step's comparison."""
    if _revising(ctx):
        return Done(dict(SKIPPED))
    answer = ctx.answer(NO_SET)
    ready = forms_ready(ctx)
    asked = propounded.answered(str(ctx.inputs().get("ask") or ""), answer, ready)
    if not asked.sets:
        return Ask(NO_SET)
    got = work_order.index_step(ctx, answer=answer)
    if isinstance(got, Done) and isinstance(got.result, dict):
        kept = {SETS_KEY: list(asked.sets), DEFAULT_KEY: list(propounded.default_sets(ready))}
        return Done({**got.result, **kept, FORM_SKIPPED_KEY: asked.form_skipped, FORM_NAMED_KEY: asked.form})
    return got


def _asked_sets(ctx: Ctx) -> set[str]:
    """The sets the index read (request and answer); a job indexed before it kept them reads the request."""
    try:
        kept = ctx.result_of(INDEX)
    except KeyError:
        kept = None
    if isinstance(kept, dict) and isinstance(kept.get(SETS_KEY), list):
        return {str(s) for s in kept[SETS_KEY]}
    return set(propounded.read(propounded.words(str(ctx.inputs().get("ask") or ""), {})).sets)


#: The order result's record of whether the firm itself asked for the form (its request mentioned it and the
#: planner's checked read wants it, or its answer to the fixed question named it): a form that cannot be filled
#: then holds the job; a form the default sets brought in is dropped with a note line (forms_step.py).
FORM_ASKED_KEY = "form_asked"


def _flat(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def _quoted(quote: Any, request: str) -> bool:
    """Words the read quotes from the request: in it as written (spacing and case aside) and mentioning the form."""
    return bool(_flat(quote)) and _flat(quote) in _flat(request) and propounded.read(str(quote)).form


def _covers(value: Any, name: str) -> bool:
    return value == "all" or (
        isinstance(value, list) and any(isinstance(v, str) and order.same(name, v) for v in value)
    )


def form_wanted(read: Any, parties: list[dict[str, Any]], request: str) -> dict[str, bool] | None:
    """Per planned party, whether the form is wanted, from the planner's declared read of a request that mentions
    the form (``form_interrogatories``: ``for`` and ``not_for``, each "all" or names, each with the request's own
    words that mention the form), checked by code: a list must carry its quote, in the request and mentioning the
    form; each party must be in exactly one list. None when the read is missing, unquoted or leaves a party in
    neither or both: the firm is asked (``set_unclear``), never guessed for. Code reads no "no" from verbs."""
    if not isinstance(read, dict):
        return None
    for key, quote in (("for", "for_quote"), ("not_for", "not_for_quote")):
        value = read.get(key)
        if value not in (None, [], "all") and not isinstance(value, list):
            return None
        if value not in (None, []) and not _quoted(read.get(quote), request):
            return None
    out: dict[str, bool] = {}
    for p in parties:
        wanted, refused = (
            _covers(read.get("for"), p["name_as_printed"]),
            _covers(read.get("not_for"), p["name_as_printed"]),
        )
        if wanted == refused:
            return None
        out[str(p["id"])] = wanted
    return out


def _rebuilt(made: dict[str, Any], word: tuple[str, ...], wanted: dict[str, bool]) -> list[dict[str, Any]]:
    """The order's lines, one per party and set, by code: the Word sets, then the form where it is wanted."""
    head = (made.get("lines") or [{}])[0]
    out: list[dict[str, Any]] = []
    for p in made.get("parties") or []:
        for set_type in (*word, *((propounded.FROGS,) if wanted.get(str(p["id"])) else ())):
            out.append({"n": len(out) + 1, "kind": head.get("kind"), "matter": head.get("matter"),
                        "to_party": p["id"], "set_type": set_type})  # fmt: skip
    return out


def _differ(planned: set[str], asked: set[str]) -> NeedHelp:
    said = f"{SETS_DIFFER}: the order plans {sorted(planned)}, the request reads as {sorted(asked)}"
    return NeedHelp(SETS_DIFFER, tried=said[:300])


#: A request whose form decision two answers to the fixed question still do not settle: held, never guessed.
STILL_UNCLEAR = "set_still_unclear"
#: The order step's own record of how many times it asked the fixed question.
ASKED_KEY = "unclear_asked"
#: The most times the order step asks the fixed question before it holds.
MAX_ASKS = 2


def _asked_before(ctx: Ctx) -> int:
    try:
        kept = ctx.saved()
    except Exception:  # noqa: BLE001 - a Ctx with no checkpoint: never asked
        return 0
    return int(kept.get(ASKED_KEY) or 0) if isinstance(kept, dict) else 0


def _unclear(ctx: Ctx, made: dict[str, Any], asked: int) -> Outcome:
    """The fixed question, once and once more; a third unsettled read is a declared hold, never a guess."""
    if asked >= MAX_ASKS:
        return NeedHelp(STILL_UNCLEAR, tried=f"{asked} answers to set_unclear left the sets unsettled")
    ctx.save({**made, ASKED_KEY: asked + 1})
    return Ask(NO_SET)


def order_step(ctx: Ctx, kind: str) -> Outcome:
    """The planner's read and code's checks; a held order drafts nothing; a revision plans nothing.

    The Word sets are code's read (named, or the default three), checked against the planner's (else held
    ``order_sets_differ``). The form: a request that does not mention it gets the default rule (beside the three
    only when the library is ready); a request that mentions it gets the planner's quoted per-party read, checked
    by code (``form_wanted``), and the fixed question when that read is not clear; the firm's answer to that
    question decides both. The lines are then rebuilt by code, one per party and set."""
    if _revising(ctx):
        return Done(dict(SKIPPED))
    answer = ctx.answer(NO_SET)
    asked_before = _asked_before(ctx)
    try:
        got = work_order.read(ctx, kind, INDEX, answer=answer)
    except common.BriefTooNew as exc:
        return NeedHelp(common.BRIEF_TOO_NEW, tried=str(exc))
    if not isinstance(got, Done):
        return got
    made = dict(got.result)
    try:
        index = ctx.result_of(INDEX)
    except Exception:  # noqa: BLE001 - no index result (a stand-in): the request alone
        index = {}
    index = index if isinstance(index, dict) else {}
    ready = propounded.FROGS in (index.get(DEFAULT_KEY) or [])
    ask = str(ctx.inputs().get("ask") or "")
    # One meaning for the firm's words, in its request and in its answer to the fixed question alike: code reads
    # the sets each NAMES and whether each MENTIONS the form; whether a mentioned form is wanted, and for whom, is
    # the planner's quoted read of both, checked by code (``form_wanted``). Mention is never choice.
    request = str(index.get("request") or ask)
    text = (
        f"{request}\n\n{work_order.ANSWER_HEAD}\n{answer}"
        if answer and work_order.ANSWER_HEAD not in request
        else request
    )
    asked = propounded.read(propounded.words(ask, {}), ready)
    said = propounded.read(str(answer or ""))
    planned = {ln["set_type"] for ln in made.get("lines") or []}
    parties = list(made.get("parties") or [])
    mentioned = asked.form or said.form
    if not mentioned:  # no mention anywhere: the default rule, the planner's sets checked whole
        expected = (
            set(said.sets)
            if said.named
            else (set(index[SETS_KEY]) if isinstance(index.get(SETS_KEY), list) else set(asked.sets))
        )
        if planned != expected:
            return _differ(planned, expected)
        word = tuple(k for k in propounded.WORD_SETS if k in expected)
        wanted = {str(p["id"]): propounded.FROGS in expected for p in parties}
    else:
        planned_word = planned - {propounded.FROGS}
        named = said if said.named else asked  # the answer's named Word sets replace the request's
        allowed = [set(named.word_sets)] if named.named else [set(), set(propounded.DEFAULT_SETS)]
        if planned_word not in allowed:
            return _differ(planned_word, allowed[0])
        word = tuple(k for k in propounded.WORD_SETS if k in planned_word)
        found = form_wanted(made.get("form_read"), parties, text)
        if found is None:
            return _unclear(ctx, made, asked_before)
        wanted = found
    lines = _rebuilt(made, word, wanted)
    if not lines:
        return _unclear(ctx, made, asked_before)  # read as asking for nothing: which sets is the firm's to say
    if len(lines) > work_order.MAX_LINES:
        return NeedHelp(order.TOO_MANY_LINES, tried=f"{len(lines)} lines")
    asked_form = any(wanted.values()) and mentioned
    made = {**made, "lines": lines, FORM_ASKED_KEY: asked_form}
    common.keep_json(ctx, "order.json", made)
    return Done(made)


def lines(made: Any) -> list[Line]:
    """The order's lines, each with its party's printed name and role; [] for none (a revision, no order)."""
    if not isinstance(made, dict) or made.get("ending") not in (order.PLANNED, order.NOT_PLANNED):
        return []
    parties = {p["id"]: p for p in made.get("parties") or []}
    out = []
    for ln in made.get("lines") or []:
        p = parties[ln["to_party"]]
        role = p.get("role")
        out.append(Line(int(ln["n"]), str(ln["set_type"]), str(p["name_as_printed"]), role and str(role["value"])))
    return out


def of(ctx: Ctx) -> list[Line]:
    """The job's plan: the order step's lines, or [] when the job has none (a revision, or a job run before
    the step existed, which a test's stand-in plays)."""
    try:
        return lines(ctx.result_of(ORDER))
    except KeyError:
        return []


def reply_lines(made: Any) -> list[str]:
    """The reply's fixed lines for a job's order (records_contract.order ``reply_lines``); [] when it has none."""
    return order.reply_lines(made) if lines(made) else []


def _who(line: Line) -> str:
    return f"{line.party} (the {line.role})" if line.role else line.party


def word_lines(plan: list[Line]) -> list[Line]:
    """The lines the drafter makes in Word: every line but the court's form, which code fills
    (documents/forms_step.py). The briefs, the names and the line check see only these."""
    return [ln for ln in plan if ln.set_type in propounded.WORD_SETS]


def form_lines(plan: list[Line]) -> list[Line]:
    """The lines code fills on the court's form (documents/forms_step.py)."""
    return [ln for ln in plan if ln.set_type == propounded.FROGS]


def _rows(plan: list[Line]) -> str:
    return "\n".join(f"- Line {ln.n}: {propounded.NAMES[ln.set_type]} to {_who(ln)}." for ln in word_lines(plan))


def check_brief(plan: list[Line]) -> str:
    """What the checker is told of the plan: who each set goes to, so it confirms the addressee by the plan."""
    if not word_lines(plan):
        return ""
    return (
        "\n\nCode read the request and the matter's papers and planned who the sets go to, one document per "
        f"line:\n{_rows(plan)}\nEach document's file name carries its party. Where this says who a set goes to, "
        "it is the party the request names: confirm each document is addressed to its line's party, as printed, "
        "and to no other."
    )


def brief(plan: list[Line]) -> str:
    """What the drafter is told of the plan: one document per line, and the party it goes to."""
    if not word_lines(plan):
        return ""
    rows = _rows(plan)
    return (
        "\n\nCode read the request and the matter's papers and decided who the sets go to; do not decide it "
        'yourself, and do not stop with "set_unclear" over which party a set goes to. Make one document for '
        "each line below, and no other, each addressed to that line's party as printed:\n"
        f"{rows}\n"
        'In result.json give each document "line": <its line number>. Name each Word file as the firm names '
        "its own sets in the matter's file, with the party's name in it. Write each set from the firm's base and "
        "its example of that kind of set. A later party's set may start from an earlier party's set of the same "
        "kind only where nothing turns on who responds: change the party's name, the definition of YOU and "
        "YOUR, and every request about that party's own conduct. Where the firm's examples ask a party in one "
        "role (the driver, the owner, the employer) different requests, follow the example for that party's "
        "role; never add requests for a role the examples do not show."
    )


def _clean(text: str) -> str:
    return " ".join(_UNSAFE.sub(" ", text).split()).strip(" .")


def file_name(current: str, line: Line, taken: set[str]) -> str:
    """The file's name with its party (and role) in it, as the drafter named it where it already names them;
    never one ``taken`` holds (case aside)."""
    path = Path(current)
    stem = path.stem
    if not order.same(line.party, stem):
        stem = f"{stem} - {_clean(line.party)}"
    if line.role and line.role not in re.findall(r"[a-z]+", stem.lower()):
        stem = f"{stem} ({line.role})"
    stem = stem[: MAX_NAME - len(path.suffix)].rstrip(" .")
    name = f"{stem}{path.suffix}"
    if name.casefold() in taken:
        name = f"{stem} - line {line.n}{path.suffix}"
    taken.add(name.casefold())
    return name


def _line_of(entry: dict[str, Any], plan: list[Line]) -> Line | None:
    n = entry.get("line")
    return next((ln for ln in word_lines(plan) if type(n) is int and ln.n == n), None)


def rename(
    result: dict[str, Any],
    docs: list[dict[str, Any]],
    plan: list[Line],
    read: Callable[[dict[str, Any]], bytes],
    keep: Callable[[str, bytes], Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """result.json and the made Word files with each document named for its line's party: a file it cannot
    read whole keeps its name (the line check still holds it if it has none)."""
    listed = [d for d in result.get("documents") or [] if isinstance(d, dict)]
    by_name = {str(d.get("name")): d for d in docs}
    taken = {str(d.get("file", "")).casefold() for d in listed if _line_of(d, plan) is None}
    names: dict[str, str] = {}
    moved: dict[str, dict[str, Any]] = {}
    for entry in listed:
        line, doc = _line_of(entry, plan), by_name.get(str(entry.get("file")))
        data = read(doc) if line is not None and doc is not None else b""
        if line is None or doc is None or not data:
            continue
        names[doc["name"]] = file_name(doc["name"], line, taken)
        moved[doc["name"]] = _kept_as(doc, names[doc["name"]], data, keep)
    if not names:
        return result, docs
    entries = [_entry_as(d, names) for d in result.get("documents") or []]
    return {**result, "documents": entries}, [moved.get(d["name"], d) for d in docs]


def _kept_as(doc: dict[str, Any], name: str, data: bytes, keep: Callable[[str, bytes], Any]) -> dict[str, Any]:
    """The same bytes kept under the new name, with whatever else the job noted of the document."""
    rest = {k: v for k, v in doc.items() if k not in ("name", "sha256", "size")}
    return {**rest, **dict(keep(name, data))}


def _entry_as(entry: Any, names: dict[str, str]) -> Any:
    if not isinstance(entry, dict):
        return entry
    return {**entry, "file": names.get(str(entry.get("file")), entry.get("file"))}


def _finding(file: str | None, say: str) -> dict[str, Any]:
    return {"file": file, "request": None, "code": NOT_FOLLOWED, "rule": None, "say": say}


def findings(plan: list[Line], listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Code's own findings on a planned draft: a line with no document, a line made twice, a document for no line.
    The court's form lines are code's to fill, never the drafter's: they are not looked for here."""
    plan = word_lines(plan)
    if not plan:
        return []
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for entry in listed:
        line = _line_of(entry, plan)
        if line is None:
            say = 'This document is for no line of the plan: give its "line", or leave it out.'
            out.append(_finding(entry["file"], say))
            continue
        if line.n in seen:
            out.append(_finding(entry["file"], f"Line {line.n} has more than one document: make one."))
        seen.add(line.n)
    for ln in plan:
        if ln.n not in seen:
            say = f"Line {ln.n} ({propounded.NAMES[ln.set_type]} to {_who(ln)}) has no document: make it."
            out.append(_finding(None, say))
    return out


__all__ = [
    "DEFAULT_KEY",
    "FORM_ASKED_KEY",
    "STILL_UNCLEAR",
    "FORM_NAMED_KEY",
    "FORM_SKIPPED_KEY",
    "INDEX",
    "NO_SET",
    "NEEDS_SMD",
    "NOT_FOLLOWED",
    "ORDER",
    "SETS_DIFFER",
    "Line",
    "brief",
    "check_brief",
    "file_name",
    "findings",
    "form_lines",
    "form_wanted",
    "forms_ready",
    "index_step",
    "lines",
    "of",
    "order_step",
    "rename",
    "reply_lines",
    "word_lines",
]
