"""The firm's recorded rules for one document kind, as ONE plain numbered rules.txt for the agents.

Two stores on the seat hold them (under /var/lib/smd-config/specs):

- ``classes/work_product/wording.json``: wording rules,
  ``{"rules": [{"rule_id", "text", "wording", "doc_kinds", "attorney"?, "reader"?}]}``
  (runners/tasks/tasks/wording_rules_store.py);
- ``classes/work_product/layout.json``: layout rules,
  ``{"rules": [{"rule_id", "doc_classes", "compiled": [{"text", ...}], "prose": [{"text", ...}]}]}``,
  ``doc_classes`` empty meaning every kind (runners/tasks/tasks/drafting/layout_store.py,
  shared/layout_rules.py ``compile_rule``).

A rule goes in when its recorded reach covers this kind, or it is firm-wide. A
wording rule scoped to one attorney goes in only for that attorney's request,
and one scoped to a reader only when this kind is written for that reader: the
same call as the old route's (runners/tasks/tasks/wording_rules_store.py
``applicable``, names compared by ``name_key``'s fold), except that a rule all
of whose clauses are layout is kept here, because on this route no code lays
it and the agent must be told. A rule recorded as it was said (``AS_SAID``) goes
in for every kind with the words for which documents it is, and the agent judges
whether this is one. A rule scoped to another attorney or reader is
never in it, and when the attorney cannot be told, only the rules that name
none are.

WHO ASKED (2026-12-09). Until then every attorney-scoped rule was left out,
and almost every rule a real firm had recorded was its requesting attorney's,
so its drafts followed none of them. The attorney is the firm's roster entry
whose email is the requester's (:func:`attorney_of`, the roster the old route's
documents read: jobs/attorneys/roster.py, byte twin of the connector SDK's).
No roster, an unreadable one, or no entry with that email: nobody, and only
the firm-wide rules go in.

Each line is the rule's number, its type and the rule's own text; a rule stored
as several clauses has each on its own sub-line (3a, 3b). The check agent cites
the number in a ``rule_broken`` finding (``3a`` is read as rule 3).

THE LEAD (``row_tools library``, :func:`for_lead`) is shown this kind's rules and
then the other kinds', and is told when none is recorded for the kind or a store
could not be read (2026-12-16).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

#: Why a rule of this kind is left out.
ATTORNEY, READER = "attorney", "reader"
NONE_RECORDED = "The firm has recorded no rules for this kind of document."


def _fold(name: Any) -> str:
    """A name as two sources are compared: spacing and case folded (wording_rules_store.name_key)."""
    return " ".join(str(name or "").split()).casefold()


def roster_path() -> str:
    """Where the seat installs the firm's roster: the roster module's own directory and file name."""
    from jobs.attorneys import roster  # pyright: ignore[reportMissingImports] - the jobs runner, stdlib only

    return f"{roster.DEFAULT_DIR}/{roster.FILE_NAME}"


def attorney_of(roster_json: bytes, email: str | None) -> str | None:
    """The roster's attorney whose email is ``email``, by name; None when there is no such one to be sure of."""
    from jobs.attorneys import roster  # pyright: ignore[reportMissingImports] - the jobs runner, stdlib only

    try:
        found = roster.parse(roster_json.decode("utf-8")) if roster_json.strip() else None
    except UnicodeDecodeError:
        return None
    person = found.by_email(email) if found is not None and found.status == roster.OK else None
    return person.name if person is not None else None


def kind_of(slot: str) -> tuple[str, str | None]:
    """(the kind, its variant) of a library slot's name (``demand_letter.pre_suit``): the firm's rules are recorded by
    kind, its library files by slot. A name that is no slot is the kind before its first dot. The pack's name for a
    document class (``discovery_responses``, ``legal_memo``) is that class (:func:`class_of`): rules are recorded
    under the class, and a row or a lead may name the pack's kind."""
    from operator_connector_sdk.library import ledger  # pyright: ignore[reportMissingImports] - the jobs venv's

    try:
        kind, variant = ledger.parse_slot(slot)
    except ValueError:  # a folder's name with a suffix (``discovery_response.1``) is its kind's
        kind, variant = slot.partition(".")[0], None
    return class_of(kind), variant


def class_of(kind: str) -> str:
    """The seat's document class a pack's kind does (seat_job ``KIND_OF``, read backwards); any other name as it is."""
    from workrunner_adapters.seat_job import KIND_OF  # the runner's driver, which imports this module

    return next((c for c, k in KIND_OF.items() if k == kind), kind)


def reader_of(kind: str, variant: str | None = None) -> str | None:
    """Who a document of ``kind`` (and ``variant``) is written for (the document-kind registry), or None when it cannot
    be read."""
    try:
        from operator_connector_sdk.library import readers  # pyright: ignore[reportMissingImports] - the jobs venv's
    except ImportError:
        return None
    return readers.reader_for(kind, variant)


def _out_of_scope(rule: dict[str, Any], attorney: str | None, reader: str | None) -> str | None:
    """Why a rule is not for ``attorney`` and ``reader``: ATTORNEY, it is another attorney's own, or READER, it is for
    another reader; None when it is for them, or for everyone."""
    named, scoped = rule.get("attorney"), rule.get("reader")
    if named is not None and (not _fold(attorney) or _fold(named) != _fold(attorney)):
        return ATTORNEY
    return None if scoped is None or (reader is not None and scoped == reader) else READER


def _clauses(rule: dict[str, Any]) -> list[str]:
    """A layout rule's clauses, each as it is stored."""
    stored = [c.get("text") for c in [*(rule.get("compiled") or []), *(rule.get("prose") or [])] if isinstance(c, dict)]
    return [" ".join(t.split()) for t in stored if isinstance(t, str) and t.strip()]


def _printed(n: int, typ: str, clauses: list[str], of: str = "") -> list[str]:
    """Rule ``n``: on one line, or, where it is stored as several clauses, each on its own sub-line (3a, 3b), so an
    instruction is never buried in another's line."""
    if len(clauses) == 1:
        return [f"{n}. [{typ}] {of}{clauses[0]}"]
    marks = [(chr(96 + i // 26) if i >= 26 else "") + chr(97 + i % 26) for i in range(len(clauses))]
    return [f"{n}. [{typ}] {of}".rstrip(), *(f"   {n}{m}. {c}" for m, c in zip(marks, clauses, strict=True))]


HEAD = (
    "The firm's recorded rules for this document. Follow every one; cite a rule by its number. "
    "Where two disagree, one marked as the attorney's own beats one for everyone; otherwise the one stated later wins; they are listed in that order.\n\n"
)


def _stored(raw: bytes | None, reach: str) -> tuple[list[dict[str, Any]], bool]:
    """(a store's rules, whether all of it was read). None: no such file on the seat, so nothing recorded in it.
    ``reach``: the field that says which kinds a rule is for; a rule without it, or with no words, was not read."""
    if raw is None:
        return [], True
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return [], False
    rules = doc.get("rules") if isinstance(doc, dict) else None
    if not isinstance(rules, list):
        return [], False
    good = [r for r in rules if isinstance(r, dict) and isinstance(r.get(reach), list)
            and (str(r.get("text") or "").strip() or _clauses(r))]  # fmt: skip
    return good, len(good) == len(rules)


@dataclass
class _Found:
    """The rules one document may need, each (its store, its clauses, the kinds it is recorded for)."""

    mine: list[tuple[str, list[str], list[str]]] = field(default_factory=list)  # this kind's
    others: list[tuple[str, list[str], list[str]]] = field(default_factory=list)  # another kind's
    unknown: list[tuple[str, list[str], list[str]]] = field(default_factory=list)  # nobody can say whose
    hidden: dict[Any, str] = field(default_factory=dict)  # this kind's, left out, and why (ATTORNEY, READER)
    unread: list[str] = field(default_factory=list)  # each store not read whole


def _find(
    kind: str, wording_raw: bytes | None, layout_raw: bytes | None, attorney: str | None, reader: str | None
) -> _Found:
    """Every rule of ``attorney``'s and the firm's. A layout rule does not say whose it is or for which reader: the
    wording rule of the same id does. With none of that id it is the firm's, unless the wording store was not read
    whole: then whose it is is not known, and it is never given as one to follow."""
    wording, all_wording = _stored(wording_raw, "doc_kinds")
    layout, all_layout = _stored(layout_raw, "doc_classes")
    out = _Found(unread=[n for n, whole in (("wording", all_wording), ("layout", all_layout)) if not whole])
    said = {r["rule_id"]: r for r in wording if r.get("rule_id")}
    unnamed = None if not all_wording else {}
    each = [("wording", r, r) for r in wording] + [("layout", r, said.get(r.get("rule_id"), unnamed)) for r in layout]
    for typ, rule, of in sorted(each, key=lambda e: str((e[2] or {}).get("at") or "")):  # the order they were stated in
        _place(out, typ, rule, of, kind, attorney, reader)
    return out


def _place(
    out: _Found, typ: str, rule: dict[str, Any], of: dict[str, Any] | None, kind: str, attorney: str | None,
    reader: str | None,
) -> None:  # fmt: skip
    """One rule put where it belongs; ``of``: the record that says whose it is, None when that is not known. Each
    rule says whether it is the attorney's own and when it was stated, so the lead can weigh two that disagree."""
    from jobs import wording_rules_store  # pyright: ignore[reportMissingImports] - the jobs runner, stdlib only

    clauses = _clauses(rule) if typ == "layout" else [" ".join(str(rule.get("text") or "").split())]
    if not any(clauses):
        return
    known = of or {}
    as_said = wording_rules_store.AS_SAID in (known.get("doc_kinds") or [])
    marks = [f"{' '.join(str(known['attorney']).split())}'s own"] if known.get("attorney") else []
    marks += [f"stated {known['stated_on']}"] if known.get("stated_on") else []
    marks += [f"said for: {known.get('scope') or 'not recorded'}; only those documents"] if as_said else []
    if marks:
        clauses = [*clauses[:-1], f"{clauses[-1]} ({', '.join(marks)})"]
    kinds = [str(k) for k in rule["doc_kinds" if typ == "wording" else "doc_classes"]]
    here = as_said or kind in kinds or (typ == "layout" and not kinds)
    if of is None:
        out.unknown.append((typ, clauses, kinds))
    elif why := _out_of_scope(of, attorney, reader):
        out.hidden |= {rule.get("rule_id") or id(rule): why} if here else {}
    else:
        (out.mine if here else out.others).append((typ, clauses, kinds))


def _numbered(rules: list[tuple[str, list[str], list[str]]], after: int, kinds: bool) -> str:
    """The rules' lines, numbered on from ``after``; with ``kinds``, each names the kinds it is recorded for."""
    said = ((t, c, f"(recorded for {', '.join(k) or 'every kind'}) " if kinds else "") for t, c, k in rules)
    return "\n".join(x for n, (typ, clauses, of) in enumerate(said, after + 1) for x in _printed(n, typ, clauses, of))


#: Layout rules nobody can say whose they are, because the store that says so was not read whole.
OWNER_UNKNOWN = "OWNER UNKNOWN, ask again before following. These may be another attorney's, or for another reader:"


def compose(
    kind: str, wording_json: bytes | None, layout_json: bytes | None, attorney: str | None = None,
    reader: str | None = None, unread: bool = False,
) -> tuple[str, int]:  # fmt: skip
    """(rules.txt, how many rules to follow) for documents of ``kind`` asked for by ``attorney``, written for
    ``reader``. Rules left out are counted with why when nobody knows the attorney, or when there is nothing else to
    say: the firm is never said to have none when it has. ``unread``: the matter's attorney could not be read."""
    found = _find(kind, wording_json, layout_json, attorney, reader)
    unknown = [r for r in found.unknown if kind in r[2] or not r[2]]
    parts = [HEAD.strip(), _numbered(found.mine, 0, False)] if found.mine else []
    parts += [OWNER_UNKNOWN, _numbered(unknown, len(found.mine), False)] if unknown else []
    if not _fold(attorney) or not parts:
        parts += _left_out(list(found.hidden.values()), attorney, unread)
    return "\n\n".join(parts or [NONE_RECORDED]) + "\n", len(found.mine)


def _left_out(why: list[str], attorney: str | None, unread: bool) -> list[str]:
    """One line: how many of the firm's rules for this kind are not given, and why."""
    theirs, readers = why.count(ATTORNEY), why.count(READER)
    if theirs and unread:
        more = f"; {readers} more recorded for another reader" if readers else ""
        what = f"{theirs} rule{'' if theirs == 1 else 's'} recorded for one attorney"
        return [f"LEFT OUT: {what}; this matter's attorney could not be read{more}."]
    reasons = [f"{theirs} recorded for one attorney only, and " + (f"{attorney} is not that attorney" if _fold(attorney)
               else "whose document this is could not be told")] if theirs else []  # fmt: skip
    reasons += [f"{readers} recorded for another reader"] if readers else []
    return [f"LEFT OUT of the firm's rules for this kind of document: {'; '.join(reasons)}."] if reasons else []


# -- every rule the lead may need: this kind's, then the other kinds' (``row_tools library``) ----------------------

OTHER_KINDS = (
    "Recorded for another kind of document. Follow the signer's own filed example first. Where it doesn't settle a "
    "point both documents share, such as the caption, use these, and say so in the attorney notes."
)


def for_lead(
    kind: str, stores: dict[str, bytes | None], attorney: str | None, reader: str | None
) -> tuple[str, dict[str, Any]]:
    """(rules.txt, what the lead is told of it): the rules of ``kind``, then, under :data:`OTHER_KINDS`, every other
    rule of ``attorney``'s and the firm's with the kinds it is recorded for, then, under :data:`OWNER_UNKNOWN`, the
    ones nobody can say whose they are, numbered on. Never another attorney's. ``{"rules", "recorded", "hidden",
    "unread"}``: how many are this kind's, the other kinds that have rules, how many of this kind are another
    attorney's or for another reader, and each store not read whole."""
    found = _find(kind, stores.get("wording"), stores.get("layout"), attorney, reader)
    n = len(found.mine)
    parts = (
        [f"NOT ALL OF THE FIRM'S RULES COULD BE READ ({' and '.join(found.unread)}): ask again."]
        if found.unread
        else []
    )
    if n:
        parts += [HEAD.strip(), _numbered(found.mine, 0, False)]
    elif not found.unread and kind:  # no kind (a request naming none): every rule is under the kinds it is for
        parts.append(f"No rule is recorded for this kind of document ({kind}).")
    if found.others:
        parts += [OTHER_KINDS, _numbered(found.others, n, True)]
    if found.unknown:
        parts += [OWNER_UNKNOWN, _numbered(found.unknown, n + len(found.others), True)]
    recorded = sorted({k for _t, _c, kinds in found.others for k in kinds})
    return "\n\n".join(parts) + "\n", {
        "rules": n, "recorded": recorded, "hidden": len(found.hidden), "unread": found.unread
    }  # fmt: skip


def said(kind: str, got: dict[str, Any]) -> list[str]:
    """What the lead is told of a rules lookup that found none for the kind, or was not read whole; [] else."""
    if not got.get("ok") or got.get("unread"):
        which = f" ({' and '.join(got['unread'])})" if got.get("unread") else ""
        return [f"THE RULES COULD NOT BE READ{which}: ask again"]
    if got.get("rules") != 0:
        return []
    held = f"; {got['hidden']} recorded for another attorney or another reader" if got.get("hidden") else ""
    return [
        f"NO RULES recorded for {kind_of(kind)[0]}; recorded: {', '.join(got.get('recorded') or []) or 'none'}{held}"
    ]
