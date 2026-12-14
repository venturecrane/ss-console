"""Form interrogatories in a discovery-set job: the court's own form (DISC-001), filled by code on the firm's
own served copy, beside the Word sets the drafter makes (2026-12-13).

Why. The firm serves form interrogatories in nearly every matter where it serves discovery, as the first set
to each defendant. Until now the job refused them, and "form rogs" was read as special interrogatories.

Who decides what. Nothing here calls a model, and nothing here decides a set. Whether the form is made, and
for whom, is the order's (documents/sets_decided.py, its lines: planned.py ``form_lines``), each line with its
source: the firm named it, or the usual sets brought it in because the library is ready. The filling is
the jobs runner's own code behind the Doorway's ``form_sets`` read (workrunner_adapters/form_sets.py, which
calls jobs/drafting/forms/propound.py ``fill_sets``): the boxes most of the firm's own served sets check for
the case and the party, the attorney block from the attorney's own copy, the county and case number the
planner quoted and code checked on the page, the set number counted from the matter's own files, and the
gate that reads the filled file back. A pack never imports the jobs runner: it asks the Doorway.

The steps, as kind.toml declares them:

* ``library`` (unpaid): never decides a set. A request that mentions the form and names no Word set (the one
  grammar, records_contract/set_names.py) leaves the Word base check to the plan (it may want Word sets, or none).
* ``order``: the one decision (documents/sets_decided.py); not settled, the firm is asked ``set_unclear``, once.
* ``forms`` (code, after ``order``, before ``draft``): when the firm asked for the form and the library holds
  no copy that fits, asks ``form_example_needed``; when the plan wants Word sets the library step left
  unchecked and the library holds none, ``example_needed``; both before any draft. Then one filled PDF per
  form line, kept with role ``form``.
  A line the Doorway holds stops the job on that hold's declared stop before anything is drafted only when its
  source is the firm's words or answer; a form the usual sets brought in ("send discovery") is dropped instead,
  with a note line saying it was not prepared and why in fixed words, and the Word sets go on (bug review of
  #4611: a request that never asked for the form must never lose its Word sets to it). A job with no form line
  does nothing here (an order planned on an earlier version has none).
* ``draft`` and ``check`` are skipped when every line is a form; otherwise they see the Word lines only.
* The note, "Check before serving", gets one section per form in the kind's fixed sentences (notes.toml):
  the boxes it checks, as numbers; 17.1's state; the lines left for the attorney; where its set number comes
  from; and that the short title was composed by code.

A revision never changes a filed form: a reply that names form interrogatories, or any reply to a delivery
that filed only forms, stops as ``revise_form_by_hand`` (``revise_stop``). Any other reply to a delivery that
filed forms beside Word sets revises the Word sets as before, and the note keeps every form's section. A reply
that also names a set the delivery never filed ("Fix RFA 5 and add FROGs.") stops as ``revise_asks_new_set``
before any paid run: that set is a new request, never half of a revision.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path
from typing import Any

from packs.law_ca.documents import planned, propounded, sets_decided
from records_contract import file_names, matters, set_clauses, set_names
from workrunner.api import Ask, Ctx, Done, NeedHelp, Outcome

FORMS = "forms"
#: The role a filed form carries: never a draft the Word lane revises, never an exhibit.
ROLE = "form"
#: The Doorway's read that fills the forms (workrunner_adapters/form_sets.py).
TARGET = "form_sets"
#: The kind's fixed question when the request names the form and the library holds no served set of it.
NEEDED = "form_example_needed"
#: A revision that would change a filed form: SMD makes it by hand (kind.toml [stops]).
REVISE_BY_HAND = "revise_form_by_hand"
#: A reply that changes a filed set and also names a set the delivery did not file (kind.toml [stops]).
REVISE_ASKS_NEW = "revise_asks_new_set"
#: The Doorway's answer could not be used (a line missing, a file not where it said, bytes that differ).
UNUSABLE = "form_sets_unusable"
#: The forms package's holds (jobs/drafting/forms: propound, pattern, caption, set_count, form_gate), each a
#: declared stop of the kind. Code names the boxes or roles in doubt, never a client's value.
HOLDS = (
    "form_current_copy_missing",
    "form_pattern_unsettled",
    "form_definition_custom",
    "form_attorney_block_missing",
    "form_caption_unverified",
    "form_set_number_unsure",
    "form_fill_mismatch",
)
STOPS = (*HOLDS, UNUSABLE, REVISE_BY_HAND, REVISE_ASKS_NEW)
#: The key the filed form's fill fingerprint travels under, to the filing record (workrunner_adapters/form_sets.py
#: ``FINGERPRINT``): what the form says, the attorney's date and signature aside.
FINGERPRINT = "form_fingerprint"
_HEX64 = re.compile(r"[0-9a-f]{64}")
#: A form-only request's draft and check: nothing to draft or check.
FORM_ONLY = "form_only"

# The note's codes, each a fixed sentence in the kind's notes.toml.
BOXES = "form_boxes"
SEVENTEEN_ON = "form_17_1_checked"
SEVENTEEN_NO_RFA = "form_17_1_without_admissions"
SEVENTEEN_OFF = "form_17_1_unchecked"
FOR_ATTORNEY = "form_left_for_attorney"
SET_ONE = "form_set_one"
SET_NEXT = "form_set_after_earlier"
SHORT_TITLE = "form_short_title"
NOT_PREPARED = "form_not_prepared"
#: A form the default sets brought in and code could not fill: dropped, the line names its party and why.
NOT_PREPARED_FOR = "form_not_prepared_for"
#: The note when the library holds current-form copies, none of them for this matter's attorney.
NOT_PREPARED_ATTORNEY = "form_not_prepared_attorney"
NOTE_CODES = (BOXES, SEVENTEEN_ON, SEVENTEEN_NO_RFA, SEVENTEEN_OFF, FOR_ATTORNEY, SET_ONE, SET_NEXT, SHORT_TITLE,
              NOT_PREPARED, NOT_PREPARED_FOR, NOT_PREPARED_ATTORNEY)  # fmt: skip
SEVENTEEN = "17.1"

#: An unambiguous legal-entity designator closing a printed name after a comma ("ACME HAULING, INC.",
#: "Beta Example, L.L.C."): the answering kind is then "company" when the planner gave none. Nothing else is
#: read: a word inside a name ("KEVIN NA", "MICHAEL CO", "MELISSA BANK", "JOHN TRUST") or a trustee's
#: capacity ("JOHN DOE, individually and as trustee of the DOE FAMILY TRUST") says nothing, and a kind not
#: shown is left unknown, never guessed (bug review of #4611).
_COMPANY = re.compile(
    r",\s*(?:inc\.?|incorporated|l\.?l\.?c\.?|corp\.?|corporation|company|l\.p\.|l\.?l\.?p\.?|p\.c\.)\s*$",
    re.I,
)


def _revising(ctx: Ctx) -> bool:
    return ctx.inputs().get("revise") is True


def answering_kind(party: dict[str, Any]) -> str | None:
    """The kind of party a form goes to: the planner's, checked on its page (records_contract.order
    ``kind_of``); else "company" when its printed name carries a designator; else unknown (None)."""
    kind = party.get("kind")
    if kind in ("person", "company"):
        return str(kind)
    name = " ".join(str(party.get("name_as_printed") or "").split())
    return "company" if _COMPANY.search(name) else None


# -- the library step's part ---------------------------------------------------------------------------------


def library(ctx: Ctx, held: dict[str, Any]) -> tuple[bool, bool]:
    """(whether the library step checks the Word base and examples now, whether the library is ready for the
    form). A request that mentions the form and names no Word set leaves both to the plan: whether it wants the
    form, and whether it wants Word sets, is the planner's checked read, so the forms step asks either question
    then, still before any draft is paid for. ``held``: the Doorway's ``library`` read."""
    ready = held.get("forms_ready") is True
    named = set(set_names.types(matters.new_text(str(ctx.inputs().get("ask") or ""))))
    # A mention only, never a decision: the form named with no Word set leaves the Word base check to the plan.
    return not (propounded.FROGS in named and not named & set(propounded.WORD_SETS)), ready


def _library_now(ctx: Ctx) -> dict[str, Any]:
    """The Doorway's library read now (a question answered by the library is answered by reading it again)."""
    got = ctx.read("library", {"matter": ctx.inputs()["matter"]})
    return got if isinstance(got, dict) else {}


def _deferred_word_check(ctx: Ctx) -> bool:
    """The library step left the Word base and examples to the plan (``library``)."""
    try:
        held = ctx.result_of("library")
    except Exception:  # noqa: BLE001 - no library result: nothing was deferred
        return False
    return isinstance(held, dict) and held.get("word_checked") is False


# -- the forms step ------------------------------------------------------------------------------------------


def _note(file: str | None, code: str, detail: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"file": file, "request": None, "code": code, "rule": None}
    if detail:
        out["detail"] = detail
    return out


def _order(ctx: Ctx) -> dict[str, Any] | None:
    try:
        made = ctx.result_of(planned.ORDER)
    except Exception:  # noqa: BLE001 - no order result (a revision, a stand-in)
        return None
    return made if isinstance(made, dict) else None


def _not_prepared(ctx: Ctx) -> list[dict[str, Any]]:
    """The note's line when the usual sets went out, the form was not among them because the library holds no
    served form set, and the firm never mentioned it, as the order recorded it (planned.py ``FORM_SKIPPED_KEY``;
    an order made before it recorded nothing: no line)."""
    made = _order(ctx)
    if made is None or made.get(planned.FORM_SKIPPED_KEY) is not True:
        return []
    # Each note says what the library holds, so it is said only after looking now (a job resumed from a version
    # whose library step recorded nothing of the form never read it), and only the fact the library read gave:
    # no copy on the current form, or current copies and none for this matter's attorney (never "holds none"
    # when it holds another attorney's). A read that gives no state claims nothing.
    try:
        state = _library_now(ctx).get("forms_state")
    except Exception:  # noqa: BLE001 - the library could not be read: not looked at, so nothing is claimed
        state = None
    code = {"none_current": NOT_PREPARED, "none_for_attorney": NOT_PREPARED_ATTORNEY}.get(str(state))
    return [_note(None, code)] if code else []


def _query(ctx: Ctx, made: dict[str, Any], lines: list[planned.Line]) -> dict[str, Any]:
    """What the Doorway fills the forms from: each form line's party as printed and its kind, our client(s) as
    the matter's records name them, the caption the planner quoted (checked by code), and who also gets
    requests for admission in this job (17.1 asks about them)."""
    parties = {str(p["name_as_printed"]): p for p in made.get("parties") or []}
    index = ctx.result_of(planned.INDEX)
    clients = [str(c) for c in ((index or {}).get("records") or {}).get("client") or []]
    admissions = sorted({ln.party for ln in planned.of(ctx) if ln.set_type == propounded.RFAS})
    return {
        "matter": ctx.inputs()["matter"],
        "lines": [
            {"n": ln.n, "party": ln.party, "answering_kind": answering_kind(parties.get(ln.party, {}))} for ln in lines
        ],  # fmt: skip
        "clients": clients,
        "case": dict(made.get("case") or {}),
        "caption": dict(made.get("caption") or {}),
        "admissions_to": admissions,
    }


def _notes(name: str, got: dict[str, Any], admissions: bool) -> list[dict[str, Any]]:
    """The form's section of the note, in the kind's fixed sentences; the details are numbers code wrote."""
    boxes = [str(b) for b in got.get("boxes") or []]
    out = [_note(name, BOXES, str(got.get("boxes_compact") or ", ".join(boxes)) + ".")]
    if SEVENTEEN in boxes:
        out.append(_note(name, SEVENTEEN_ON if admissions else SEVENTEEN_NO_RFA))
    else:
        out.append(_note(name, SEVENTEEN_OFF))
    out.append(_note(name, FOR_ATTORNEY))
    earlier = int(got.get("earlier") or 0)
    if earlier:
        out.append(_note(name, SET_NEXT, f"{earlier} earlier set{'s' if earlier != 1 else ''} found."))
    else:
        out.append(_note(name, SET_ONE))
    out.append(_note(name, SHORT_TITLE))
    return out


def _filled(ctx: Ctx, line: planned.Line, got: Any, admissions: bool) -> tuple[dict[str, Any], list] | NeedHelp:
    if not isinstance(got, dict):
        return NeedHelp(UNUSABLE, tried=f"line {line.n}: no answer")
    hold = got.get("hold")
    if hold is not None:
        code = str(hold) if hold in HOLDS else UNUSABLE
        return NeedHelp(code, tried=f"line {line.n}: {str(got.get('why') or code)}"[:300])
    try:
        data = Path(str(got["path"])).read_bytes()
    except (KeyError, OSError):
        return NeedHelp(UNUSABLE, tried=f"line {line.n}: the filled form is not where the answer says")
    given = str(got.get("name") or "")
    # One home for a file name's parts (records_contract.file_names): a "d/b/a" in a party's name is never folders.
    name = file_names.part(given[:-4] if given.lower().endswith(".pdf") else given) + ".pdf"
    if hashlib.sha256(data).hexdigest() != got.get("sha256") or not given.lower().endswith(".pdf"):
        return NeedHelp(UNUSABLE, tried=f"line {line.n}: the filled form is not the one the answer names")
    kept = dict(ctx.keep(name, data))
    doc = {**kept, "role": ROLE, "line": line.n, "set_number": got.get("set_number")}
    if isinstance(got.get(FINGERPRINT), str) and _HEX64.fullmatch(got[FINGERPRINT]):
        doc[FINGERPRINT] = got[FINGERPRINT]
    return doc, _notes(name, got, admissions)


#: The version 5 order's record that the firm did not itself ask for the form (an order made before lines
#: carried their source).
_V5_FORM_ASKED = "form_asked"


def _named(ctx: Ctx, line: planned.Line) -> bool:
    """Whether the firm itself asked for this form line: its source is the firm's words or its answer, never the
    usual sets the library brought it in with (sets_decided ``DEFAULT``). A line made before lines carried their
    source reads the version 5 order's record, and counts as asked when that is missing too: such a form holds
    rather than vanishing."""
    if line.source is not None:
        return line.source != sets_decided.DEFAULT
    made = _order(ctx)
    return not (made is not None and made.get(_V5_FORM_ASKED) is False)


def why_words(kind_dir: Path) -> dict[str, str]:
    """Each hold's reason in the kind's fixed words (notes.toml [form_hold]), for the note."""
    raw = tomllib.loads((kind_dir / "notes.toml").read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in raw.get("form_hold", {}).items()}


def step(ctx: Ctx, kind_dir: Path | None = None) -> Outcome:
    """One filled form per form line; a line that cannot be filled holds the job when the firm named the form,
    and is dropped with a note line when the default sets brought it in; nothing for a job with no form line."""
    if _revising(ctx):
        return Done({"skipped": "revision", "documents": [], "notes": []})
    plan = planned.of(ctx)
    lines = planned.form_lines(plan)
    if planned.word_lines(plan) and _deferred_word_check(ctx):
        held = _library_now(ctx)
        if not int(held.get("base") or 0) and not int(held.get("examples") or 0):
            return Ask("example_needed")  # the plan wants Word sets and the library holds none of the kind
    if not lines:
        return Done({"documents": [], "notes": _not_prepared(ctx)})
    if any(_named(ctx, ln) for ln in lines) and _library_now(ctx).get("forms_ready") is not True:
        return Ask(NEEDED)  # the firm asked for the form, and its library holds no copy that fits: nothing spent
    made = ctx.result_of(planned.ORDER)
    query = _query(ctx, made, lines)
    answer = ctx.read(TARGET, query)
    by_n = {r.get("n"): r for r in (answer or {}).get("lines") or [] if isinstance(r, dict)}
    docs: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    words = why_words(kind_dir) if kind_dir is not None else {}
    for line in lines:
        got = _filled(ctx, line, by_n.get(line.n), line.party in query["admissions_to"])
        if isinstance(got, NeedHelp):
            if _named(ctx, line):
                return got
            why = words.get(got.stop_code) or words.get(UNUSABLE, "")
            notes.append(_note(None, NOT_PREPARED_FOR, f"{line.party}: {why}"))
            continue
        docs.append(got[0])
        notes += got[1]
    return Done({"documents": docs, "notes": notes})


def of(ctx: Ctx) -> dict[str, Any]:
    """The forms step's result: its documents and note lines; nothing for a job run before the step existed."""
    try:
        got = ctx.result_of(FORMS)
    except Exception:  # noqa: BLE001 - a job past this step when it was added: no forms
        return {"documents": [], "notes": []}
    return got if isinstance(got, dict) else {"documents": [], "notes": []}


def form_only(ctx: Ctx) -> bool:
    """Every line of the job's plan is a form: nothing to draft or check."""
    plan = planned.of(ctx)
    return bool(plan) and not planned.word_lines(plan)


def lead(kind_dir: Path) -> str:
    """The note's opening sentence when no Word set was drafted (notes.toml [lead])."""
    raw = tomllib.loads((kind_dir / "notes.toml").read_text(encoding="utf-8"))
    return str(raw["lead"]["form_only"])


# -- a revision never changes a filed form ------------------------------------------------------------------


def revise_stop(ctx: Ctx, deliveries: dict[str, dict[str, str]]) -> NeedHelp | None:
    """The stop for a revision that would change a filed form: its words name form interrogatories, or the
    delivery it revises filed forms and no Word set. Any other reply ("fix request 5", about a Word set of a
    delivery that also filed a form) revises as before. ``deliveries``: each delivered file's role by name
    (documents/revise/exhibits.py ``deliveries``)."""
    # A revision has no order: the one grammar of set names (records_contract/set_names.py) reads what the reply
    # mentions, for a stop only, never a set decision.
    named = set(set_names.types(matters.new_text(str(ctx.inputs().get("ask") or ""))))
    roles = {str(v.get("role") or "") for v in deliveries.values()}
    if propounded.FROGS in named and (ROLE in roles or not deliveries):
        # The reply mentions the form on a delivery that filed one, or one the Doorway does not describe: SMD
        # makes the whole revision by hand, Word sets included, so it is never half applied.
        return NeedHelp(REVISE_BY_HAND, tried="the revision mentions form interrogatories")
    if ROLE in roles and "draft" not in roles:
        return NeedHelp(REVISE_BY_HAND, tried="the delivery filed only form interrogatories")
    filed = _filed(deliveries)
    # Only a set the reply asks for counts as new: one it names in a negated clause ("we already served form
    # interrogatories", "no FROGs this time") asks for nothing (records_contract.set_clauses ``asserted``).
    reply = matters.new_text(str(ctx.inputs().get("ask") or ""))
    asked = {m.set_type for m in set_clauses.asserted(reply)}
    if filed is not None and asked - filed:
        # "Fix RFA 5 and add FROGs.": a set the delivery never filed is a new request, never a revision; held before
        # any paid run, so neither half is made on a guess.
        new = ", ".join(propounded.NAMES[k] for k in propounded.SETS if k in asked - filed)
        return NeedHelp(REVISE_ASKS_NEW, tried=f"the revision also asks for {new}, which the delivery did not file")
    return None


def _filed(deliveries: dict[str, dict[str, str]]) -> frozenset[str] | None:
    """The kinds of set a delivery filed, each file's from what the job recorded of it (records_contract.set_names
    ``filed_kind``: the court's form by its role, a Word draft by its name); None when a draft's name names no kind
    (what it filed is then not known, and nothing is held on it)."""
    out: set[str] = set()
    for name, v in deliveries.items():
        role = str(v.get("role") or "")
        kinds = set(set_names.filed_kind(name, role))
        if role == set_names.DRAFT_ROLE and not kinds:
            return None
        out |= kinds
    return frozenset(out) if out else None


__all__ = [
    "FORMS",
    "FORM_ONLY",
    "HOLDS",
    "NEEDED",
    "NOTE_CODES",
    "REVISE_ASKS_NEW",
    "REVISE_BY_HAND",
    "ROLE",
    "STOPS",
    "TARGET",
    "UNUSABLE",
    "answering_kind",
    "why_words",
    "form_only",
    "lead",
    "library",
    "of",
    "revise_stop",
    "step",
]
