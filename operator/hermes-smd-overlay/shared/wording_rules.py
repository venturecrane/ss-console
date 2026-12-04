"""A firm's confirmed wording rules, rendered for the job lanes and judged for the letter.

WHY (2026-11-06). Only chat turns read a firm's ``work_product`` rules, and every
document a firm receives is made by a queued job, so a confirmed wording rule
bound to nothing the firm got. Three halves, all code:

* the RECORD: an adjustment may carry the document kinds and the attorney it
  covers (:func:`reach_fields`), validated the same way by the intake and the
  spec applier, which both import this function;
* the FILE: the root spec applier renders every ``work_product`` adjustment that
  carries a recorded reach into ``classes/work_product/wording.json``
  (:func:`compile_adjustments`), committed by the root-computed manifest exactly
  as ``layout.json`` is; the jobs runner reads it through its twin of
  :mod:`shared.wording_rules_store`;
* the TRUTH: :func:`lane_truth` answers, from the installed file read the way the
  lanes read it and from the seat's switch, which of the rule's kinds a job now
  writes to. The install letter says "in effect" from that and nothing else.

A RULE WITH NO RECORDED REACH IS NOT READ BY A LANE. Rules confirmed before the
reach was recorded say nothing a job could select on except their words, and
reading a reach out of words is how a tone rule for briefs reached memos
(2026-11-05). Those rules keep the letter they were sent ("recorded") until the
firm restates them.

THE SWITCH is the seat's ``logic_in_code.wording_rules`` (ADR 0104). In
``observe``, the default and every seat's value until it is switched on, the file
is still written but no lane reads it and no letter calls a rule in effect.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from shared import layout_rules, logic_in_code, seat_config, wording_rules_store

#: The output class whose rules a job lane reads for wording.
RULE_CLASS = wording_rules_store.RULE_CLASS
#: The two spec properties a wording rule may be installed under.
PROPERTIES = ("voice", "format")
#: The seat switch (``shared.logic_in_code``).
SWITCH = logic_in_code.WORDING_RULES
#: Ceiling on one recorded attorney name.
MAX_ATTORNEY_CHARS = 120


def reach_fields(
    item: dict[str, Any], where: str, prop: str | None = None
) -> tuple[dict[str, Any], list[str]]:
    """``({doc_kinds, attorney, reader, set_types, replaces, kind}, errors)``, each only when present.

    ``doc_kinds`` is a non-empty list of distinct kinds from
    :data:`shared.wording_rules_store.KINDS`; ``attorney`` is a non-empty name;
    ``reader`` is one of :data:`shared.wording_rules_store.READERS`. An attorney
    or a reader with no kinds is refused: which documents, whose and for whom is
    one reach, and part of it is not a rule a job could select on. ``set_types``
    is :func:`_set_types`; ``replaces``, the rules a restatement replaces, is
    :func:`_replaces`, and ``refers_to`` :func:`_refers_to` (not reach, but
    checked here so the intake and the applier check them the same way).
    ``kind``, the kind of rule (2026-12-03), is optional: a slug outside
    :data:`shared.wording_rules_store.RULE_KINDS` is refused, and a known one is
    stored as :func:`kind_checked` leaves it for the rule's text and ``prop``.
    """
    out: dict[str, Any] = {}
    errors: list[str] = []
    kinds = item.get("doc_kinds")
    if kinds is not None:
        if (
            not isinstance(kinds, list)
            or not kinds
            or len(set(kinds)) != len(kinds)
            or any(k not in wording_rules_store.KINDS for k in kinds)
        ):
            errors.append(
                f"{where}.doc_kinds: must be a non-empty list of distinct kinds from "
                f"{list(wording_rules_store.KINDS)}"
            )
        else:
            out["doc_kinds"] = [k for k in wording_rules_store.KINDS if k in kinds]
    attorney = item.get("attorney")
    if attorney is not None:
        if (
            not isinstance(attorney, str)
            or not attorney.strip()
            or len(attorney) > MAX_ATTORNEY_CHARS
            or "\n" in attorney
        ):
            errors.append(f"{where}.attorney: must be one line naming the attorney")
        elif kinds is None:
            errors.append(f"{where}.attorney: a rule naming an attorney must name its doc_kinds")
        else:
            out["attorney"] = " ".join(attorney.split())
    reader = item.get("reader")
    if reader is not None:
        if reader not in wording_rules_store.READERS:
            errors.append(f"{where}.reader: must be one of {list(wording_rules_store.READERS)}")
        elif kinds is None:
            errors.append(f"{where}.reader: a rule naming a reader must name its doc_kinds")
        else:
            out["reader"] = reader
    set_types, set_error = _set_types(item.get("set_types"), out.get("doc_kinds"), kinds, where)
    replaces, replace_error = _replaces(item, where)
    refers_to, refers_error = _refers_to(item, where)
    kind, kind_error = _kind(item, kinds, where, prop)
    errors.extend(e for e in (set_error, replace_error, refers_error, kind_error) if e)
    if kind:
        out["kind"] = kind
    if set_types:
        out["set_types"] = set_types
    if replaces:
        out["replaces"] = replaces
    if refers_to:
        out["refers_to"] = refers_to
    return out, errors


def _kind(item: dict[str, Any], kinds: Any, where: str, prop: str | None) -> tuple[str, str]:
    """``(the kind as code leaves it, "")``, ``("", "")`` absent, or ``("", why refused)``."""
    raw = item.get("kind")
    if raw is None:
        return "", ""
    if not isinstance(raw, str) or raw not in wording_rules_store.RULE_KINDS:
        return "", f"{where}.kind: must be one of {list(wording_rules_store.RULE_KINDS)}"
    if kinds is None:
        return "", f"{where}.kind: a rule naming its kind must name its doc_kinds"
    return kind_checked(raw, item.get("text"), prop), ""


#: The kind stored when code finds a rule is not the kind proposed.
KIND_NONE = "none"
#: The things a rule can ask a job to MAKE, a closed list (2026-12-03). A rule
#: named ``written``, ``judgment`` or ``word_search`` that names one asks for a
#: thing no drafter's words make, so it is stored as ``none`` and the job it
#: rides on stops before spend rather than delivering without it.
MADE_THINGS: tuple[str, ...] = (
    "exhibit",
    "index",
    "attachment",
    "table",
    "declaration",
    "proof of service",
    "verification",
    "caption",
    "signature block",
)
_MADE = re.compile(
    r"\b(?:exhibits?|ind(?:ex|exes|ices)|attachments?|tables?|declarations?"
    r"|proofs? of service|verifications?|captions?|signature blocks?)\b",
    re.IGNORECASE,
)
_EXHIBIT = re.compile(r"\bexhibits?\b", re.IGNORECASE)
#: A quoted passage: the drafting lane's ``drafting/rulebook/reading.py``
#: ``_QUOTED``, which an overlay test pins equal to this one.
_QUOTED = re.compile(r"[\"“]([^\"“”]{12,600})[\"”]")
#: The kinds a named made thing demotes.
_WORDS_ONLY = frozenset({"written", "judgment", "word_search"})


def names_made_thing(text: Any) -> bool:
    """Whether ``text`` names a thing from :data:`MADE_THINGS`."""
    return isinstance(text, str) and bool(_MADE.search(text))


def kind_checked(kind: Any, text: Any, prop: Any) -> str:
    """The kind a rule is stored with: the kind proposed, or ``none`` when code
    finds the rule is not that kind. Pure; it demotes, never refuses.

    ``layout`` stands only on a ``format`` rule the layout compiler compiles;
    ``word_search`` only when the text holds a quoted passage; ``exhibits`` only
    when it names an exhibit; ``written``, ``judgment`` and ``word_search`` fall
    to ``none`` when it names a made thing (:data:`MADE_THINGS`); ``none``
    always stands. A kind outside the closed list is ``none``."""
    words = text if isinstance(text, str) else ""
    if not isinstance(kind, str) or kind not in wording_rules_store.RULE_KINDS:
        return KIND_NONE
    if kind == "layout":
        compiled = (
            prop == layout_rules.LAYOUT_PROPERTY and layout_rules.compile_rule(words)["compiled"]
        )
        return kind if compiled else KIND_NONE
    if kind == "exhibits":
        return kind if _EXHIBIT.search(words) else KIND_NONE
    if kind == "word_search" and not _QUOTED.search(words):
        return KIND_NONE
    if kind in _WORDS_ONLY and names_made_thing(words):
        return KIND_NONE
    return kind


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
    from the closed :data:`shared.wording_rules_store.SET_TYPES`. Only on a rule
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


def append_rule(
    adjustments: list[Any], adjustment: dict[str, Any], cap: int
) -> tuple[list[Any] | None, list[str]]:
    """``(the property's list with ``adjustment`` appended, [])`` or ``(None, refusals)``.

    The rules ``adjustment`` replaces leave first (:func:`_drop_replaced`), and
    the ceiling of ``cap`` is counted after, so a restatement on a full property
    records and a new rule past the ceiling does not.
    """
    kept, problems = _drop_replaced(adjustments, adjustment)
    if problems:
        return None, problems
    if len(kept) >= cap:
        return None, [
            f"already carries {len(kept)} standing adjustments, the ceiling of {cap}; "
            "re-establish the property from documents rather than adding another sentence to it"
        ]
    return [*kept, adjustment], []


def _drop_replaced(
    adjustments: list[Any], adjustment: dict[str, Any]
) -> tuple[list[Any], list[str]]:
    """``(adjustments without the ones ``adjustment`` replaces, refusals)``.

    ROOT RE-CHECKS (2026-12-02): the broker's word alone never deletes a rule
    the firm confirmed. Each replaced rule found in this property must be the
    same person's and say the same words (:func:`_same_words`), else the whole
    run is refused. One no longer there is not an error: a retry, or a rule
    another restatement already replaced. The rules a replaced rule itself replaced are carried on to the new
    one's ``replaces``, so a hand list naming any of them still finds it.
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
        if str(old.get("instructed_by") or "").strip().casefold() != who:
            problems.append(f"rule {old['id']} was stated by someone else; it is not replaced")
        elif not _same_words(old.get("text"), adjustment):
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


def _wording(prop: str, text: str) -> list[str]:
    """What the rule says in words: the whole sentence for a voice rule, and for a
    format rule the clauses the layout compiler left as prose (the rest is applied
    by code, and saying it to the model too would apply it twice)."""
    if prop != layout_rules.LAYOUT_PROPERTY:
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
        "wording": _wording(prop, text),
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
    if adj.get("kind"):
        rule["kind"] = adj["kind"]
    if adj.get("replaces"):
        rule["aliases"] = list(adj["replaces"])
    if (day := stated_on(adj.get("at"), zone)) is not None:
        rule["stated_on"] = day
    return rule


def compile_adjustments(
    by_property: dict[str, Any], zone: ZoneInfo | None = None
) -> dict[str, Any] | None:
    """The ``wording.json`` document for the class's adjustments, or ``None``.

    ``by_property`` maps ``voice`` / ``format`` to that property's parsed
    adjustments. ``None`` when no adjustment carries a recorded reach: no file is
    then written, and a seat with none reads as having no wording rules.
    ``zone`` is the firm's (:func:`firm_zone`): each rule then carries the date
    it was stated as the firm's calendar reads it.
    """
    rules = [
        rule
        for prop in PROPERTIES
        for adj in by_property.get(prop) or ()
        if isinstance(adj, dict) and (rule := _rule(prop, adj, zone)) is not None
    ]
    if not rules:
        return None
    return {"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": rules}


def render(doc: dict[str, Any]) -> bytes:
    """The bytes the applier writes, and hashes, for ``doc``."""
    return json.dumps(doc, indent=2, sort_keys=True).encode("utf-8") + b"\n"


def switched_on(path: str | None = None) -> bool:
    """True iff this seat's switch says the lanes read wording rules."""
    return logic_in_code.load_switch(SWITCH, path).enforcing


def reach_required(output_class: str, adjustment: dict[str, Any] | None) -> list[str]:
    """Why a confirmed rule may not install, switched on: a rule about the firm's
    documents that records no kinds would otherwise compile for every kind, the
    widening the reach rule ends (``shared/rule_reach.py``). Off, ``[]`` always,
    so a seat installs exactly as before."""
    if adjustment is None or output_class != RULE_CLASS or not switched_on():
        return []
    if adjustment.get("doc_kinds"):
        return []
    return [
        "a rule about the firm's documents must name the kinds of document it covers; "
        "ask the person which documents it is for, then propose it again"
    ]


def install_required(output_class: str, adjustment: dict[str, Any] | None) -> list[str]:
    """Every reason a confirmed rule may not install, switched on: its reach
    (:func:`reach_required`) and its kind of rule (:func:`kind_required`)."""
    return reach_required(output_class, adjustment) + kind_required(output_class, adjustment)


def kind_required(output_class: str, adjustment: dict[str, Any] | None) -> list[str]:
    """Why a confirmed rule may not install, switched on (2026-12-03): a new rule
    about the firm's documents covering a kind a queued job makes must record its
    kind of rule, so one no code applies stops that job before spend instead of
    riding on it in silence. Off, ``[]`` always, as :func:`reach_required`."""
    if adjustment is None or output_class != RULE_CLASS or not switched_on():
        return []
    lane = any(k in wording_rules_store.LANE_KINDS for k in adjustment.get("doc_kinds") or ())
    if adjustment.get("kind") or not lane:
        return []
    return [
        "a rule about the firm's documents must record its kind of rule "
        f"(one of {list(wording_rules_store.RULE_KINDS)}); propose it again with subject.kind"
    ]


def lane_truth(
    rule_id: str, output_class: str, spec_dir: str | Path | None = None
) -> dict[str, Any] | None:
    """``{read, unread, attorney}`` for an installed rule a lane now reads, else ``None``.

    ``read`` is the rule's kinds a queued job makes and now writes to; ``unread``
    the rest. ``None`` when the switch is off, the class is not the lanes', the
    store is absent or untrustworthy, the rule is not in it, it says nothing in
    words, or no kind it covers is a lane's: the letter then says what it said
    before. Read through the same reader the lanes use, digest included.
    """
    if str(output_class or "").strip().lower() != RULE_CLASS or not rule_id:
        return None
    if not switched_on():
        return None
    root = spec_dir or os.environ.get("SMD_SPEC_DIR") or ""
    if not root:
        return None
    store = wording_rules_store.read(root)
    if store.status != wording_rules_store.OK:
        return None
    for rule in store.rules:
        if rule.get("rule_id") != rule_id or not rule.get("wording"):
            continue
        kinds = list(rule["doc_kinds"])
        read = [k for k in kinds if k in wording_rules_store.LANE_KINDS]
        if not read:
            return None
        unread = [k for k in kinds if k not in wording_rules_store.LANE_KINDS]
        return {"read": read, "unread": unread, "attorney": rule.get("attorney")}
    return None


def lane_reads(output_class: Any, doc_kinds: Any, on: bool | None = None) -> tuple[str, ...]:
    """The kinds whose NEXT draft on this seat reads a rule just committed, in
    the registry's order; ``()`` when none will (2026-11-19).

    Pure, from the committed row and the switch, and deliberately NOT from the
    installed file: the reply to a person who just said yes is written before the
    root applier has polled, so reading ``wording.json`` here would answer "not
    yet" every time (critic issue 8). A later install that fails is the applier's
    to page. ``on`` is the seat's switch (:func:`switched_on` when ``None``).
    A rule outside ``work_product``, one recording no kinds, or one whose kinds
    no queued job makes (a letter) reads as none, which is the same line
    :func:`lane_truth` draws on the installed file.
    """
    if str(output_class or "").strip().lower() != RULE_CLASS:
        return ()
    kinds = doc_kinds if isinstance(doc_kinds, (list, tuple)) else ()
    if not kinds:
        return ()
    if not (switched_on() if on is None else on):
        return ()
    return tuple(
        k for k in wording_rules_store.KINDS if k in kinds and k in wording_rules_store.LANE_KINDS
    )


__all__ = [
    "KIND_NONE",
    "MADE_THINGS",
    "MAX_ATTORNEY_CHARS",
    "MAX_REPLACES",
    "PROPERTIES",
    "RULE_CLASS",
    "SWITCH",
    "append_rule",
    "compile_adjustments",
    "firm_zone",
    "fold_text",
    "kind_checked",
    "install_required",
    "kind_required",
    "lane_reads",
    "lane_truth",
    "names_made_thing",
    "reach_fields",
    "reach_required",
    "render",
    "stated_on",
    "switched_on",
]
