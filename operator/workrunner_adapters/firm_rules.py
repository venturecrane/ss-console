"""The firm's recorded rules for one document kind, as ONE plain numbered rules.txt for the agents.

Two stores on the seat hold them (under /var/lib/smd-config/specs):

- ``classes/work_product/wording.json``: wording rules,
  ``{"rules": [{"rule_id", "text", "wording", "doc_kinds", "attorney"?, "reader"?}]}``
  (runners/jobs/jobs/wording_rules_store.py);
- ``classes/work_product/layout.json``: layout rules,
  ``{"rules": [{"rule_id", "doc_classes", "compiled": [{"text", ...}], "prose": [{"text", ...}]}]}``,
  ``doc_classes`` empty meaning every kind (runners/jobs/jobs/drafting/layout_store.py,
  shared/layout_rules.py ``compile_rule``).

A rule goes in when its recorded reach covers this kind, or it is firm-wide. A
wording rule scoped to one attorney goes in only for that attorney's request,
and one scoped to a reader only when this kind is written for that reader: the
same call as the old route's (runners/jobs/jobs/wording_rules_store.py
``applicable``, names compared by ``name_key``'s fold), except that a rule all
of whose clauses are layout is kept here, because on this route no code lays
it and the agent must be told. A rule scoped to another attorney or reader is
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
from typing import Any

NONE_RECORDED = "The firm has recorded no rules for this kind of document."


def _rules(raw: bytes) -> list[dict[str, Any]]:
    try:
        doc = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (UnicodeDecodeError, ValueError):
        return []
    rules = doc.get("rules") if isinstance(doc, dict) else None
    return [r for r in rules or [] if isinstance(r, dict)]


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
    kind, its library files by slot. A name that is no slot is a kind as it is."""
    from operator_connector_sdk.library import ledger  # pyright: ignore[reportMissingImports] - the jobs venv's

    try:
        return ledger.parse_slot(slot)
    except ValueError:
        return slot, None


def reader_of(kind: str, variant: str | None = None) -> str | None:
    """Who a document of ``kind`` (and ``variant``) is written for (the document-kind registry), or None when it cannot
    be read."""
    try:
        from operator_connector_sdk.library import readers  # pyright: ignore[reportMissingImports] - the jobs venv's
    except ImportError:
        return None
    return readers.reader_for(kind, variant)


def _in_scope(rule: dict[str, Any], kind: str, attorney: str | None, reader: str | None) -> bool:
    named, scoped = rule.get("attorney"), rule.get("reader")
    if kind not in (rule.get("doc_kinds") or ()):
        return False
    if named is not None and (not _fold(attorney) or _fold(named) != _fold(attorney)):
        return False
    return scoped is None or (reader is not None and scoped == reader)


def _wording(rule: dict[str, Any], kind: str, attorney: str | None, reader: str | None) -> list[str]:
    """A wording rule's words, whole, as the attorney wrote them."""
    text = rule.get("text")
    said = isinstance(text, str) and text.strip() and _in_scope(rule, kind, attorney, reader)
    return [" ".join(str(text).split())] if said else []


def _clauses(rule: dict[str, Any]) -> list[str]:
    """A layout rule's clauses, each as it is stored."""
    stored = [c.get("text") for c in [*(rule.get("compiled") or []), *(rule.get("prose") or [])] if isinstance(c, dict)]
    return [" ".join(t.split()) for t in stored if isinstance(t, str) and t.strip()]


def _layout(rule: dict[str, Any], kind: str) -> list[str]:
    classes = rule.get("doc_classes")
    return _clauses(rule) if isinstance(classes, list) and (not classes or kind in classes) else []


def _printed(n: int, typ: str, clauses: list[str], of: str = "") -> list[str]:
    """Rule ``n``: on one line, or, where it is stored as several clauses, each on its own sub-line (3a, 3b), so an
    instruction is never buried in another's line."""
    if len(clauses) == 1:
        return [f"{n}. [{typ}] {of}{clauses[0]}"]
    marks = [(chr(96 + i // 26) if i >= 26 else "") + chr(97 + i % 26) for i in range(len(clauses))]
    return [f"{n}. [{typ}] {of}".rstrip(), *(f"   {n}{m}. {c}" for m, c in zip(marks, clauses, strict=True))]


HEAD = "The firm's recorded rules for this document. Follow every one; cite a rule by its number.\n\n"


def compose(
    kind: str, wording_json: bytes, layout_json: bytes, attorney: str | None = None, reader: str | None = None
) -> tuple[str, int]:
    """(rules.txt, how many rules) for documents of ``kind`` asked for by ``attorney``, written for ``reader``."""
    said = [("wording", _wording(r, kind, attorney, reader)) for r in _rules(wording_json)]
    said += [("layout", _layout(r, kind)) for r in _rules(layout_json)]
    held = [(typ, clauses) for typ, clauses in said if clauses]
    if not held:
        return NONE_RECORDED + "\n", 0
    lines = [x for n, (typ, clauses) in enumerate(held, 1) for x in _printed(n, typ, clauses)]
    return HEAD + "\n".join(lines) + "\n", len(held)


# -- every rule the lead may need: this kind's, then the other kinds' (``row_tools library``) ----------------------

OTHER_KINDS = (
    "Recorded for another kind of document. Follow the signer's own filed example first. Where it doesn't settle a "
    "point both documents share, such as the caption, use these, and say so in the attorney notes."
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


def for_lead(
    kind: str, stores: dict[str, bytes | None], attorney: str | None, reader: str | None
) -> tuple[str, dict[str, Any]]:
    """(rules.txt, what the lead is told of it): the rules of ``kind``, then, under :data:`OTHER_KINDS`, every other
    rule of ``attorney``'s and the firm's with the kinds it is recorded for, numbered on. Never another attorney's: a
    layout rule names none, so the wording rule of the same id says whose it is. ``{"rules", "recorded", "hidden",
    "unread"}``: how many are this kind's, the other kinds that have rules, how many of this kind are another
    attorney's or for another reader, and each store not read whole."""
    wording, all_wording = _stored(stores.get("wording"), "doc_kinds")
    layout, all_layout = _stored(stores.get("layout"), "doc_classes")
    owner = {r.get("rule_id"): r.get("attorney") for r in wording if r.get("rule_id")}
    mine: list[tuple[str, list[str]]] = []
    others: list[tuple[str, list[str], list[str]]] = []
    hidden = 0
    for typ, rule in [*(("wording", r) for r in wording), *(("layout", r) for r in layout)]:
        kinds = [str(k) for k in rule["doc_kinds" if typ == "wording" else "doc_classes"]]
        named = rule.get("attorney") if typ == "wording" else owner.get(rule.get("rule_id"))
        here = kind in kinds or (typ == "layout" and not kinds)
        if not _in_scope({**rule, "attorney": named, "doc_kinds": [kind]}, kind, attorney, reader):
            hidden += here
            continue
        clauses = _clauses(rule) if typ == "layout" else [" ".join(str(rule["text"]).split())]
        if here:
            mine.append((typ, clauses))
        else:
            others.append((typ, clauses, kinds))
    unread = [name for name, whole in (("wording", all_wording), ("layout", all_layout)) if not whole]
    recorded = sorted({k for _t, _c, kinds in others for k in kinds})
    lines = [x for n, (typ, clauses) in enumerate(mine, 1) for x in _printed(n, typ, clauses)]
    parts = [f"NOT ALL OF THE FIRM'S RULES COULD BE READ ({' and '.join(unread)}): ask again."] if unread else []
    if mine:
        parts.append(HEAD.strip())
    elif not unread:
        parts.append(f"No rule is recorded for this kind of document ({kind}).")
    parts += ["\n".join(lines)] if lines else []
    if others:
        more = [x for n, (typ, clauses, kinds) in enumerate(others, len(mine) + 1)
                for x in _printed(n, typ, clauses, f"(recorded for {', '.join(kinds)}) ")]  # fmt: skip
        parts += [OTHER_KINDS, "\n".join(more)]
    told = {"rules": len(mine), "recorded": recorded, "hidden": hidden, "unread": unread}
    return "\n\n".join(parts) + "\n", told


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
