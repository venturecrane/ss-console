"""Form interrogatories in a discovery-set job: the court's own form (DISC-001), filled by code on the firm's
own served copy, beside the Word sets the drafter makes (2026-12-13).

Why. The firm serves form interrogatories in nearly every matter where it serves discovery, as the first set
to each defendant. Until now the job refused them, and "form rogs" was read as special interrogatories.

Who decides what. Nothing here calls a model. The request's words say whether the form is asked for
(documents/propounded.py ``read``: named, or meant by a request that names no set once the firm's library is
ready for it); the planner says who each form goes to (documents/planned.py ``form_lines``). The filling is
the jobs runner's own code behind the Doorway's ``form_sets`` read (workrunner_adapters/form_sets.py, which
calls jobs/drafting/forms/propound.py ``fill_sets``): the boxes most of the firm's own served sets check for
the case and the party, the attorney block from the attorney's own copy, the county and case number the
planner quoted and code checked on the page, the set number counted from the matter's own files, and the
gate that reads the filled file back. A pack never imports the jobs runner: it asks the Doorway.

The steps, as kind.toml declares them:

* ``library`` (unpaid): a request that names the form, when the library holds none of the firm's own served
  sets on the current form, asks the firm one fixed question, ``form_example_needed`` (``library``), and
  nothing is spent. A request for the form alone needs no Word base or example.
* ``forms`` (code, after ``order``, before ``draft``): one filled PDF per form line, kept with role ``form``.
  A line the Doorway holds stops the job on that hold's declared stop before anything is drafted only when the
  firm's own words named the form; a form the default sets brought in ("send discovery") is dropped instead,
  with a note line saying it was not prepared and why in fixed words, and the Word sets go on (bug review of
  #4611: a request that never asked for the form must never lose its Word sets to it). A job with no form line
  does nothing here (an order planned on an earlier version has none).
* ``draft`` and ``check`` are skipped when every line is a form; otherwise they see the Word lines only.
* The note, "Check before serving", gets one section per form in the kind's fixed sentences (notes.toml):
  the boxes it checks, as numbers; 17.1's state; the lines left for the attorney; where its set number comes
  from; and that the short title was composed by code.

A revision never changes a filed form: a reply that names form interrogatories, or any reply to a delivery
that filed only forms, stops as ``revise_form_by_hand`` (``revise_stop``). Any other reply to a delivery that
filed forms beside Word sets revises the Word sets as before, and the note keeps every form's section.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path
from typing import Any

from packs.law_ca.documents import planned, propounded
from records_contract import matters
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
STOPS = (*HOLDS, UNUSABLE, REVISE_BY_HAND)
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
NOTE_CODES = (BOXES, SEVENTEEN_ON, SEVENTEEN_NO_RFA, SEVENTEEN_OFF, FOR_ATTORNEY, SET_ONE, SET_NEXT, SHORT_TITLE,
              NOT_PREPARED, NOT_PREPARED_FOR)  # fmt: skip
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


def library(ctx: Ctx, held: dict[str, Any]) -> tuple[Outcome | None, bool, bool]:
    """(the question to ask or None, whether the request needs a Word base or example, whether the library is
    ready for the form). ``held``: the Doorway's ``library`` read, with ``forms_ready`` where it counts the
    firm's served form sets on the current form (a Doorway that does not say: not ready)."""
    ready = held.get("forms_ready") is True
    asked = propounded.read(matters.new_text(str(ctx.inputs().get("ask") or "")), ready)
    if asked.form and not ready:
        return Ask(NEEDED), bool(asked.word_sets), ready
    return None, bool(asked.word_sets), ready


# -- the forms step ------------------------------------------------------------------------------------------


def _note(file: str | None, code: str, detail: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"file": file, "request": None, "code": code, "rule": None}
    if detail:
        out["detail"] = detail
    return out


def _not_prepared(ctx: Ctx) -> list[dict[str, Any]]:
    """The note's line when a request that names no set got the three Word sets because the library holds no
    served form set, as the index recorded it (an index of a version 4 job recorded nothing: no line)."""
    try:
        index = ctx.result_of(planned.INDEX)
    except Exception:  # noqa: BLE001 - no index result (a revision, a stand-in): nothing to say
        return []
    skipped = isinstance(index, dict) and index.get(planned.FORM_SKIPPED_KEY) is True
    return [_note(None, NOT_PREPARED)] if skipped else []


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
    name = Path(str(got.get("name") or "")).name
    if hashlib.sha256(data).hexdigest() != got.get("sha256") or not name.lower().endswith(".pdf"):
        return NeedHelp(UNUSABLE, tried=f"line {line.n}: the filled form is not the one the answer names")
    kept = dict(ctx.keep(name, data))
    doc = {**kept, "role": ROLE, "line": line.n, "set_number": got.get("set_number")}
    if isinstance(got.get(FINGERPRINT), str) and _HEX64.fullmatch(got[FINGERPRINT]):
        doc[FINGERPRINT] = got[FINGERPRINT]
    return doc, _notes(name, got, admissions)


def _named(ctx: Ctx) -> bool:
    """Whether the firm's own words named the form, as the index recorded it; an index that recorded nothing
    (planned before the record existed) counts as named, so such a form still holds rather than vanishing."""
    try:
        index = ctx.result_of(planned.INDEX)
    except Exception:  # noqa: BLE001 - no index result: treated as named, the stricter ending
        return True
    return not (isinstance(index, dict) and index.get(planned.FORM_NAMED_KEY) is False)


def why_words(kind_dir: Path) -> dict[str, str]:
    """Each hold's reason in the kind's fixed words (notes.toml [form_hold]), for the note."""
    raw = tomllib.loads((kind_dir / "notes.toml").read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in raw.get("form_hold", {}).items()}


def step(ctx: Ctx, kind_dir: Path | None = None) -> Outcome:
    """One filled form per form line; a line that cannot be filled holds the job when the firm named the form,
    and is dropped with a note line when the default sets brought it in; nothing for a job with no form line."""
    if _revising(ctx):
        return Done({"skipped": "revision", "documents": [], "notes": []})
    lines = planned.form_lines(planned.of(ctx))
    if not lines:
        return Done({"documents": [], "notes": _not_prepared(ctx)})
    made = ctx.result_of(planned.ORDER)
    query = _query(ctx, made, lines)
    answer = ctx.read(TARGET, query)
    by_n = {r.get("n"): r for r in (answer or {}).get("lines") or [] if isinstance(r, dict)}
    docs: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    named = _named(ctx)
    words = why_words(kind_dir) if kind_dir is not None else {}
    for line in lines:
        got = _filled(ctx, line, by_n.get(line.n), line.party in query["admissions_to"])
        if isinstance(got, NeedHelp):
            if named:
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
    asked = propounded.read(matters.new_text(str(ctx.inputs().get("ask") or "")))
    if asked.form:
        return NeedHelp(REVISE_BY_HAND, tried="the revision names form interrogatories")
    roles = {str(v.get("role") or "") for v in deliveries.values()}
    if ROLE in roles and "draft" not in roles:
        return NeedHelp(REVISE_BY_HAND, tried="the delivery filed only form interrogatories")
    return None


__all__ = [
    "FORMS",
    "FORM_ONLY",
    "HOLDS",
    "NEEDED",
    "NOTE_CODES",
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
