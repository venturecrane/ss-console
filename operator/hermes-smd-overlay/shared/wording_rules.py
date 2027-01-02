"""A firm's confirmed wording rules, rendered for the kinds of work and judged for the letter.

WHY (2026-11-06). Only chat turns read a firm's ``work_product`` rules, and every
document a firm receives is made by a queued task, so a confirmed wording rule
bound to nothing the firm got. Three halves, all code:

* the RECORD: an adjustment may carry the document kinds and the attorney it
  covers (:func:`reach_fields`), validated the same way by the intake and the
  spec applier, which both import this function;
* the FILE: the root spec applier renders every ``work_product`` adjustment that
  carries a recorded reach into ``classes/work_product/wording.json``
  (:func:`compile_adjustments`), committed by the root-computed manifest exactly
  as ``layout.json`` is; the runner reads it through its twin of
  :mod:`core.knowledge_base.wording_rules_store`.

A RULE WITH NO RECORDED REACH IS NOT READ BY A WORK_KIND. Rules confirmed before the
reach was recorded say nothing a task could select on except their words, and
reading a reach out of words is how a tone rule for briefs reached memos
(2026-11-05). Those rules keep the letter they were sent ("recorded") until the
firm restates them.

THE SWITCH is the seat's ``logic_in_code.wording_rules`` (ADR 0104). In
``observe``, the default and every seat's value until it is switched on, the file
is still written but no kind reads it and no letter calls a rule in effect.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from core.knowledge_base import wording_rules_store

from shared import layout_reach, layout_rules, logic_in_code, seat_config

#: The output class whose rules a kind reads for wording.
RULE_CLASS = wording_rules_store.RULE_CLASS
#: The two spec properties a wording rule may be installed under.
PROPERTIES = ("voice", "format")
#: The seat switch (``shared.logic_in_code``).
SWITCH = logic_in_code.WORDING_RULES
#: The readers of a seat that lists none.
READERS = wording_rules_store.READERS
#: Ceiling on one recorded name of a person or a piece of work.
MAX_ATTORNEY_CHARS = 120
#: Whose work a record is for: its first key, and the one it is kept under now.
_WHOSE = (("attorney", "the attorney"), ("person", "whose work it is"))


def reach_fields(
    item: dict[str, Any], where: str, readers: tuple[str, ...] | None = ()
) -> tuple[dict[str, Any], list[str]]:
    """``({doc_kinds, person, attorney, reader, subject, matter, ...}, errors)``, each only when present.

    ``doc_kinds`` is a non-empty list of distinct well-formed kinds
    (:data:`core.knowledge_base.wording_rules_store.KIND_SLUG`), known to this release or not; ``person`` is whose work it
    is for, ``attorney`` the same one as first kept; ``reader`` is one of ``readers``, the seat's list (none: :data:`READERS`), or with None any
    well-formed name (what is stored already: its reader leaves out what the seat does not list). A person
    or a reader with no kinds is refused: which documents, whose and for whom is
    one reach, and part of it is not a rule a task could select on. ``set_types``
    is :func:`_set_types`; ``replaces``, the rules a restatement replaces, is
    :func:`_replaces`, and ``refers_to`` :func:`_refers_to` (not reach, but
    checked here so the intake and the applier check them the same way).
    ``subject`` and ``matter`` are one line; how it came to be kept is :func:`_source`.
    """
    out: dict[str, Any] = {}
    errors: list[str] = []
    kinds = item.get("doc_kinds")
    if kinds is not None:
        ordered = wording_rules_store.in_order(kinds) if isinstance(kinds, list) else []
        if not ordered or len(ordered) != len(kinds):  # it leaves out a repeat and a malformed one
            errors.append(f"{where}.doc_kinds: must be a non-empty list of distinct kind names")
        else:
            out["doc_kinds"] = ordered
    for key, called in _WHOSE:
        named = item.get(key)
        if named is None:
            continue
        if not _line(named, MAX_ATTORNEY_CHARS):
            errors.append(f"{where}.{key}: must be one line naming {called}")
        elif kinds is None:
            errors.append(f"{where}.{key}: a rule naming a person must name its doc_kinds")
        else:
            out[key] = " ".join(named.split())
    reader = item.get("reader")
    if reader is not None:
        well_formed = isinstance(reader, str) and wording_rules_store.KIND_SLUG.match(reader)
        known = None if readers is None else readers or READERS
        if not well_formed or known is not None and reader not in known:
            errors.append(f"{where}.reader: must be one of {list(known or ())}")
        elif kinds is None:
            errors.append(f"{where}.reader: a rule naming a reader must name its doc_kinds")
        else:
            out["reader"] = reader
    set_types, set_error = _set_types(item.get("set_types"), out.get("doc_kinds"), kinds, where)
    replaces, replace_error = _replaces(item, where)
    refers_to, refers_error = _refers_to(item, where)
    errors.extend(e for e in (set_error, replace_error, refers_error) if e)
    if set_types:
        out["set_types"] = set_types
    if replaces:
        out["replaces"] = replaces
    if refers_to:
        out["refers_to"] = refers_to
    source, source_errors = _source(item, out, where)
    out.update(source)
    return out, errors + source_errors


#: The most learned items one property holds, of its whole ceiling.
LEARNED_CAP = 20
#: What an ``evidence`` entry says: something a person said of our work, or a change they made to it. Something they
#: asked for is given here as an ``edit`` with its email and no file: an earlier release refuses every rule there is
#: over one kind it does not know, so none is added while a seat can be put back to one.
EVIDENCE_KINDS = ("said", "edit")
_EVIDENCE_KEYS = ("kind", "file", "email", "request", "at")
#: The most entries one record keeps; a later one adds nothing it does not already show.
MAX_EVIDENCE = 50
MAX_PROOF_BYTES = 2000


def _line(value: Any, cap: int = 500) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= cap
        and not re.search(r"[\r\n]", value)
    )


def _source(
    item: dict[str, Any], reach: dict[str, Any], where: str
) -> tuple[dict[str, Any], list[str]]:
    """``({subject, matter, how, proof, evidence}, errors)``: the one piece of work it is for, whether it was stated
    or learned, the person's own words, and where it came from. A learned item is one named person's, for named
    kinds of document: only a person stating a rule makes it wider."""
    out: dict[str, Any] = {}
    errors: list[str] = []
    for key in ("matter", "subject"):
        if (work := item.get(key)) is None:
            continue
        if not _line(work, MAX_ATTORNEY_CHARS) or item.get("doc_kinds") is None:
            errors.append(f"{where}.{key}: must be one line, on a rule that names its doc_kinds")
        else:
            out[key] = " ".join(work.split())
    if (proof := item.get("proof")) not in (None, []):
        if (
            not isinstance(proof, list)
            or any(not _line(p, MAX_PROOF_BYTES) for p in proof)
            or len(" ".join(proof).encode("utf-8")) > MAX_PROOF_BYTES
        ):
            errors.append(f"{where}.proof: must be a non-empty list of lines")
        else:
            out["proof"] = list(proof)
    if (evidence := item.get("evidence")) not in (None, []):
        if (
            not isinstance(evidence, list)
            or len(evidence) > MAX_EVIDENCE
            or any(_evidence_problem(e) for e in evidence)
        ):
            errors.append(
                f"{where}.evidence: must be a list of {{kind, file or email[, request, at]}}"
            )
        else:
            out["evidence"] = [dict(e) for e in evidence]
    how = item.get("how")
    if how not in (None, wording_rules_store.STATED, wording_rules_store.LEARNED):
        errors.append(f"{where}.how: must be stated or learned")
    elif how == wording_rules_store.LEARNED:
        out["how"] = how
        wide = {wording_rules_store.EVERY, wording_rules_store.OPERATOR_EMAILS}
        if not wording_rules_store.owners(item) or wide & set(reach.get("doc_kinds") or wide):
            errors.append(f"{where}.how: a learned item names whose work it is and its kinds")
        if not item.get("evidence"):
            errors.append(f"{where}.how: a learned item says where it was learned")
    return out, errors


def _evidence_problem(entry: Any) -> bool:
    return (
        not isinstance(entry, dict)
        or bool(set(entry) - set(_EVIDENCE_KEYS))
        or entry.get("kind") not in EVIDENCE_KINDS
        or not (entry.get("file") or entry.get("email"))
        or any(v is not None and not _line(v) for v in entry.values())
    )


def _marks(entry: dict[str, Any]) -> set[tuple[str, Any]]:
    """What one thing seen is known by. Said: its email, whatever it says and of how many files. Changed or asked for:
    its request, its file and its email, any one of which makes two of them one instance."""
    if entry.get("kind") == "said":
        return {("said", entry.get("email") or entry.get("file"))}
    return {(k, entry[k]) for k in ("request", "file", "email") if entry.get(k)}


def instances(
    evidence: list[dict[str, Any]], had: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """The first of each instance in ``evidence`` that ``had`` does not show (the broker's ``rule_kept.instances``)."""
    seen: set[tuple[str, Any]] = set().union(*map(_marks, had or []))
    out = []
    for entry in evidence:
        if not (marks := _marks(entry)) & seen:
            out.append(entry)
        seen |= marks
    return out


def visible(adjustment: dict[str, Any]) -> bool:
    """Whether a learned item may be installed: a person said it, or it was seen twice. Until then it is a
    candidate, which the broker holds and no reader is ever shown."""
    if not wording_rules_store.learned(adjustment):
        return True
    evidence = adjustment.get("evidence") or []
    return any(e["kind"] == "said" for e in evidence) or len(instances(evidence)) > 1


def add_evidence(
    adjustments: list[Any], adjustment: dict[str, Any]
) -> tuple[list[Any] | None, bool]:
    """``(the list, whether anything was added)`` when the rule ``adjustment`` names is already kept: its
    evidence, with the instances it lacks after the ones it has, and nothing else of it changed. ``(None, False)``
    when no rule has that id."""
    held = next(
        (a for a in adjustments if isinstance(a, dict) and a.get("id") == adjustment["id"]), None
    )
    if held is None:
        return None, False
    had = list(held.get("evidence") or [])
    new = instances(adjustment.get("evidence") or [], had)
    room = new[: max(0, MAX_EVIDENCE - len(had))]
    if not room:
        return list(adjustments), False
    return [{**a, "evidence": had + room} if a is held else a for a in adjustments], True


def _refers_to(item: dict[str, Any], where: str) -> tuple[str, str]:
    """``(refers_to, "")`` or ``("", why refused)``: the earlier sentence a
    pointing rule ("This should stop.") stands on, one line, and the stored
    ``text`` must open with it and a space (the broker's ``refers_to`` + " " +
    the rule's own sentence), so the rule reads whole on its own."""
    raw = item.get("refers_to")
    if raw is None:
        return "", ""
    text = item.get("text")
    if not isinstance(raw, str) or not raw.strip() or "\n" in raw or "\r" in raw:
        return "", f"{where}.refers_to: must be one non-empty line"
    if (
        not isinstance(text, str)
        or not text.startswith(raw + " ")
        or not text[len(raw) + 1 :].strip()
    ):
        return (
            "",
            f"{where}.refers_to: the text must be the earlier sentence, a space, then the rule",
        )
    return raw, ""


def _set_types(raw: Any, kinds: Any, said: Any, where: str) -> tuple[list[str], str]:
    """``(set_types in the registry's order, "")`` or ``([], why refused)``.

    The served set types a discovery-response rule is limited to (2026-12-02),
    from the closed :data:`core.knowledge_base.wording_rules_store.SET_TYPES`. Only on a rule
    whose kinds include one whose units carry a set type: on a memo rule the
    limit would bind nothing, and a limit that binds nothing reads as one that
    holds. Absent, the rule covers every set, as before."""
    if raw is None:
        return [], ""
    if (
        not isinstance(raw, list)
        or not raw
        or len(set(raw)) != len(raw)
        or any(t not in wording_rules_store.SET_TYPES for t in raw)
    ):
        return [], (
            f"{where}.set_types: must be a non-empty list of distinct set types from "
            f"{list(wording_rules_store.SET_TYPES)}"
        )
    if said is None:
        return [], f"{where}.set_types: a rule naming set types must name its doc_kinds"
    if not kinds:
        return [], ""  # the doc_kinds error already refuses the item
    if not any(k in wording_rules_store.SET_TYPE_KINDS for k in kinds or ()):
        return [], (
            f"{where}.set_types: set types limit only "
            f"{list(wording_rules_store.SET_TYPE_KINDS)}, and this rule covers none"
        )
    return [t for t in wording_rules_store.SET_TYPES if t in raw], ""


#: The most rule ids one restatement may replace: a property's whole list.
MAX_REPLACES = 50
#: A rule id: the eight-hex proposal id (the intake's and the applier's pattern).
_RULE_ID = re.compile(r"\A[0-9a-f]{8}\Z")


def _replaces(item: dict[str, Any], where: str) -> tuple[list[str], str]:
    """``(replaces, "")`` or ``([], why refused)``: distinct eight-hex rule ids,
    never the rule's own (a rule that replaced itself would delete what it adds)."""
    raw = item.get("replaces")
    if raw is None:
        return [], ""
    if (
        not isinstance(raw, list)
        or not raw
        or len(raw) > MAX_REPLACES
        or len(set(raw)) != len(raw)
        or any(not isinstance(r, str) or not _RULE_ID.match(r) for r in raw)
    ):
        return [], f"{where}.replaces: must be a non-empty list of distinct rule ids"
    if item.get("id") in raw:
        return [], f"{where}.replaces: a rule cannot replace itself"
    return list(raw), ""


def _same_words(old: Any, new: dict[str, Any]) -> bool:
    """The replaced rule says what the new one says, or what the new one says
    without the earlier sentence it points back to (``refers_to``): a bare
    pointing rule replaced by its stand-alone twin."""
    was, text = fold_text(old), str(new.get("text") or "")
    refers_to = new.get("refers_to")
    own = text[len(refers_to) + 1 :] if isinstance(refers_to, str) and refers_to else text
    return bool(was) and was in (fold_text(text), fold_text(own))


def merge(
    adjustments: list[Any], adjustment: dict[str, Any], cap: int, evidence_only: bool = False
) -> tuple[list[Any] | None, list[str], list[str]]:
    """``(the property's list, notes, ids ended)`` with ``adjustment`` in it, or ``(None, refusals, [])``.

    Idempotent: a run that comes back (a result the broker never collected), or the
    same thing said or seen again, adds the evidence the kept rule lacks and nothing
    else, so the firm's sentence is never rendered twice (:func:`add_evidence`).
    ``ended``: the learned items a stated rule took the place of at the ceiling.
    ``evidence_only``: a run that only brings evidence for a kept rule. One taken back
    since the run was made is gone, whichever of the two runs is taken first: it is
    never put back from the run's copy of it.
    """
    told, more = add_evidence(adjustments, adjustment)
    if told is not None:
        note = "its evidence was added" if more else "nothing changed"
        return told, [f"this adjustment was already in effect; {note}"], []
    if evidence_only:
        return None, [f"rule {adjustment['id']} is no longer here; nothing was changed"], []
    added, refused = append_rule(adjustments, adjustment, cap)
    if added is None:
        return None, refused, []
    left = {a.get("id") for a in added if isinstance(a, dict)} | set(
        adjustment.get("replaces") or ()
    )
    return (
        added,
        [],
        [a["id"] for a in adjustments if isinstance(a, dict) and a.get("id") not in left],
    )


def append_rule(
    adjustments: list[Any], adjustment: dict[str, Any], cap: int
) -> tuple[list[Any] | None, list[str]]:
    """``(the property's list with ``adjustment`` appended, [])`` or ``(None, refusals)``.

    The rules ``adjustment`` replaces leave first (:func:`_drop_replaced`), and
    the ceiling of ``cap`` is counted after, so a restatement on a full property
    records and a new rule past the ceiling does not. Learned items take at most
    :data:`LEARNED_CAP` of it, and the oldest of them leaves for a stated rule that
    finds the property full: what somebody said is never refused for what was noticed.
    """
    kept, problems = _drop_replaced(adjustments, adjustment)
    if problems:
        return None, problems
    if wording_rules_store.learned(adjustment):
        if not visible(adjustment):
            return None, ["was seen once and nobody said it; it stays a candidate"]
        if sum(map(wording_rules_store.learned, kept)) >= LEARNED_CAP:
            return None, [f"already carries {LEARNED_CAP} learned items, the most it holds"]
    elif len(kept) >= cap:
        old = [a for a in kept if wording_rules_store.learned(a)]
        oldest = min(old, key=lambda a: str(a.get("at") or ""), default=None)
        kept = [a for a in kept if a is not oldest]
    if len(kept) >= cap:
        return None, [
            f"already carries {len(kept)} standing adjustments, the ceiling of {cap}; "
            "re-establish the property from documents rather than adding another sentence to it"
        ]
    return [*kept, adjustment], []


def _lesson_about(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Whether ``old`` was learned about the one person ``new``, which carries its proof, is for (or everyone)."""
    whose = wording_rules_store.owners(new)
    return (
        wording_rules_store.learned(old)
        and bool(new.get("proof"))
        and (not whose or bool(whose & wording_rules_store.owners(old)))
    )


def _drop_replaced(
    adjustments: list[Any], adjustment: dict[str, Any]
) -> tuple[list[Any], list[str]]:
    """``(adjustments without the ones ``adjustment`` replaces, refusals)``.

    ROOT RE-CHECKS (2026-12-02): the broker's word alone never deletes a rule
    the firm confirmed. Each replaced rule found in this property must be the
    same person's and say the same words (:func:`_same_words`), else the whole
    run is refused. One that carries its proof may say it in other words: the seat
    read both against that person's email (``shared/rule_reading.py``). A learned
    item never takes a stated rule's place. Somebody else's lesson leaves only for
    a record that carries its proof and is for the same person's documents, or
    everyone's: the broker checked, by a roster root has not, that its writer
    is that person. One no longer there is not an error: a
    retry, or a rule another restatement already replaced. The rules a replaced rule
    itself replaced are carried on to the new one's ``replaces``, so a hand list
    naming any of them still finds it.
    """
    gone = set(adjustment.get("replaces") or ())
    if not gone:
        return list(adjustments), []
    who = str(adjustment.get("instructed_by") or "").strip().casefold()
    kept: list[Any] = []
    carried: list[str] = []
    problems: list[str] = []
    for old in adjustments:
        if not isinstance(old, dict) or old.get("id") not in gone:
            kept.append(old)
            continue
        same = str(old.get("instructed_by") or "").strip().casefold() == who
        if not same and not _lesson_about(old, adjustment):
            problems.append(f"rule {old['id']} was stated by someone else; it is not replaced")
        elif wording_rules_store.learned(adjustment) and not wording_rules_store.learned(old):
            problems.append(f"rule {old['id']} was stated; a learned item does not replace it")
        elif not adjustment.get("proof") and not _same_words(old.get("text"), adjustment):
            problems.append(f"rule {old['id']} says something else; it is not replaced")
        carried.extend(str(r) for r in old.get("replaces") or ())
    if problems:
        return adjustments, problems
    own = adjustment.get("id")
    extra = [r for r in dict.fromkeys(carried) if r not in gone and r != own]
    if extra:
        adjustment["replaces"] = [*adjustment["replaces"], *extra][:MAX_REPLACES]
    return kept, []


_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})


def fold_text(text: Any) -> str:
    """A rule's words as two rules are compared: spacing, case, curly quotes
    and non-breaking spaces folded, the broker's ``_fold``."""
    return " ".join(str(text or "").translate(_QUOTES).split()).casefold()


def firm_zone(path: str | None = None) -> ZoneInfo | None:
    """The seat's ``business_hours.timezone`` from the live customer.yaml, or
    ``None`` when it is absent, unreadable or not a zone. The intake (its byte
    ceiling) and the applier (the installed bytes) both ask here, so the two
    measure the same string. The file is the one the seat switch is read from."""
    try:
        with open(path or logic_in_code.live_path(), encoding="utf-8") as fh:
            doc = seat_config.parse(fh)
        hours = doc.get("business_hours") if isinstance(doc, dict) else None
        name = hours.get("timezone") if isinstance(hours, dict) else None
        return ZoneInfo(name.strip()) if isinstance(name, str) and name.strip() else None
    except Exception:  # noqa: BLE001 - no readable zone keeps today's bytes
        return None


def seat_readers(path: str | None = None) -> tuple[str, ...] | None:
    """The readers the seat lists in its live customer.yaml; ``()`` when it lists none, ``None`` when it cannot be
    read now."""
    try:
        with open(path or logic_in_code.live_path(), encoding="utf-8") as fh:
            return wording_rules_store.readers_of(seat_config.parse(fh))
    except Exception:  # noqa: BLE001 - cannot be read: each caller says what that means there
        return None


def stated_on(at: Any, zone: ZoneInfo | None) -> str | None:
    """``December 1, 2026``: the UTC ``at`` as the firm's own calendar reads it,
    or ``None`` with no zone or an ``at`` that is not a time."""
    if zone is None or not isinstance(at, str):
        return None
    try:
        when = datetime.fromisoformat(at.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    day = when.astimezone(zone)
    return f"{day:%B} {day.day}, {day.year}"


def _wording(prop: str, adj: dict[str, Any]) -> list[str]:
    """What the rule says in words: the whole sentence for a voice rule, and for a
    format rule the clauses the layout compiler left as prose (the rest is applied
    by code, and saying it to the model too would apply it twice). One that carries
    its proof, or never compiles, is always said whole."""
    text = str(adj.get("text") or "")
    if prop != layout_rules.LAYOUT_PROPERTY or adj.get("proof") or not layout_reach.compiles(adj):
        return [text]
    return [c["text"] for c in layout_rules.compile_rule(text)["prose"]]


def _rule(prop: str, adj: dict[str, Any], zone: ZoneInfo | None = None) -> dict[str, Any] | None:
    kinds = adj.get("doc_kinds")
    if not kinds:
        return None
    text = str(adj.get("text") or "")
    rule = {
        "rule_id": str(adj.get("id") or ""),
        "text": text,
        "wording": _wording(prop, adj),
        "doc_kinds": list(kinds),
        "attorney": adj.get("attorney"),
        "reader": adj.get("reader"),
        "property": prop,
        "at": str(adj.get("at") or ""),
        "instructed_by": str(adj.get("instructed_by") or ""),
        "applied_by": adj.get("applied_by"),
    }
    # Each written only when there is one, so a rule recorded before they
    # existed renders the bytes it rendered then. The rules a restatement
    # replaced are its aliases: a hand list naming one still finds this rule.
    if adj.get("set_types"):
        rule["set_types"] = list(adj["set_types"])
    if adj.get("replaces"):
        rule["aliases"] = list(adj["replaces"])
    for key in ("person", "subject", "how", "matter", "proof", "evidence"):
        if adj.get(key):
            rule[key] = adj[key]
    if (day := stated_on(adj.get("at"), zone)) is not None:
        rule["stated_on"] = day
    return rule


def compile_adjustments(
    by_property: dict[str, Any], zone: ZoneInfo | None = None, readers: tuple[str, ...] = ()
) -> dict[str, Any] | None:
    """The ``wording.json`` document for the class's adjustments, or ``None``.

    ``by_property`` maps ``voice`` / ``format`` to that property's parsed
    adjustments. ``None`` when no adjustment carries a recorded reach: no file is
    then written, and a seat with none reads as having no wording rules.
    ``zone`` is the firm's (:func:`firm_zone`): each rule then carries the date
    it was stated as the firm's calendar reads it. ``readers`` is the seat's own list
    (:func:`seat_readers`), written only when it has one.
    """
    rules = [
        rule
        for prop in PROPERTIES
        for adj in by_property.get(prop) or ()
        if isinstance(adj, dict) and (rule := _rule(prop, adj, zone)) is not None
    ]
    if not rules:
        return None
    listed = {wording_rules_store.READERS_KEY: list(readers)} if readers else {}
    return {"schema_version": wording_rules_store.SCHEMA_VERSION, **listed, "rules": rules}


def render(doc: dict[str, Any]) -> bytes:
    """The bytes the applier writes, and hashes, for ``doc``."""
    return json.dumps(doc, indent=2, sort_keys=True).encode("utf-8") + b"\n"


def switched_on(path: str | None = None) -> bool:
    """True iff this seat's switch says the kinds read wording rules."""
    return logic_in_code.load_switch(SWITCH, path).enforcing


def reach_required(output_class: str, adjustment: dict[str, Any] | None) -> list[str]:
    """Why a confirmed rule may not install, switched on: a rule about the firm's
    documents that records no kinds would otherwise compile for every kind, the
    widening the reach rule ends. Off, ``[]`` always,
    so a seat installs exactly as before."""
    if adjustment is None or output_class != RULE_CLASS or not switched_on():
        return []
    if adjustment.get("doc_kinds"):
        return []
    return [
        "a rule about the firm's documents must name the kinds of document it covers; "
        "ask the person which documents it is for, then propose it again"
    ]


__all__ = [
    "EVIDENCE_KINDS",
    "LEARNED_CAP",
    "MAX_EVIDENCE",
    "MAX_ATTORNEY_CHARS",
    "MAX_REPLACES",
    "PROPERTIES",
    "READERS",
    "RULE_CLASS",
    "SWITCH",
    "add_evidence",
    "append_rule",
    "merge",
    "compile_adjustments",
    "firm_zone",
    "fold_text",
    "reach_fields",
    "reach_required",
    "render",
    "seat_readers",
    "stated_on",
    "switched_on",
    "visible",
]
