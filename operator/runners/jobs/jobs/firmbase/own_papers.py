"""Which of a firm's own finished papers its Document Library should hold, as code.

WHY (2026-12-21). The firm's Document Library was stocked by hand with each
attorney's own finished Word papers found on the firm's matters; the daily keeper
does the same as a standing job. These are its choices, pure functions with no I/O,
in the order the hand loop made them:

* :func:`candidates`: a file whose name says it is of the kind (``hunt_rules``)
  and does not say it is unfinished ("draft", "redline", "template", ... as whole
  words), newest first.
* :func:`judge`: one file's bytes. Not a paper the Operator wrote (the caller's
  verdict, ``uploader.verdict``); its length in the kind's band; whose it is; for
  discovery, which set type.
* :func:`plan`: the picks the library takes: one per bytes, none the library holds
  or has retired, at most ``target`` per (kind, set type, attorney) counting what
  the library already holds, and within a byte budget per kind.

WHOSE A PAPER IS. A signed kind (``ClassRule.signed``) is the attorney the paper
names: in its signature (the last ``SIGNATURE_LINES`` paragraphs before any proof
of service), else in its attorney block (the paragraphs above the court's name).
Exactly one attorney of the firm's roster, or it is skipped. It never falls back to
the matter's attorney: a paper staff filed that another firm's lawyer signed, on one
of our attorney's matters, would be stocked as his (found live 2026-12-21). A
letter (``ClassRule.caption`` false) is the attorney named after its closing alone:
its top is its letterhead and its addressee, which name others. An unsigned kind is
the matter's responsible attorney, when the roster lists them.

Names here carry client names: a report of a choice prints codes and file ids.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from lxml import etree
from operator_connector_sdk.library.caller import attorney_key

from ..drafting import provenance, set_items, sets
from ..drafting.set_types import SET_TYPES
from .hunt_rules import RULES, SIGNATURE_LINES, UNRULED, classify, paragraphs, person

#: Every code :func:`judge` and :func:`plan` count a file under.
SKIP_CODES = (
    "not_final",  # its name says it is unfinished: a draft, a redline, a template, a copy
    "too_large",  # larger than the document system serves
    "operator_paper",  # the Operator wrote it (the caller's verdict)
    "unreadable",  # it would not open as a Word file
    "words_out_of_band",  # its length is outside the kind's band
    "several_signers",  # more than one of the firm's attorneys signs it, or heads it
    "no_roster_signer",  # nobody on the firm's roster signs it or heads it
    "no_matter_attorney",  # an unsigned kind whose matter has no attorney on the roster
    "set_type_unclear",  # a discovery paper whose set type is not exactly one
    "same_bytes",  # bytes already planned
    "in_library",  # the library already holds this file or these bytes
    "retired",  # the library retired this file or these bytes
    "at_cap",  # its kind, set type and attorney already have enough examples
    "over_byte_cap",  # the kind's byte budget is spent
)
#: The document system's download refuses more than this (``hunt.MAX_BYTES``).
MAX_BYTES = 25 * 1024 * 1024
#: Where a pleading names its attorney of record: the paragraphs above the court's
#: name, never more than these.
CAPTION_LINES = 14
#: How far into a discovery paper its set type is read.
BODY_LINES = 60
#: A name that says the file is not a finished paper, as a whole word.
_NOT_FINAL = re.compile(
    r"(?i)(?<![a-z])(drafts?|redlines?|redlined|templates?|shells?|samples?|blanks?|old|cop(y|ies))(?![a-z])"
)
_COURT = re.compile(r"(?i)\bcourt\b")
#: A heading that starts the service papers a filing carries after its signature: a
#: proof, certificate, declaration or affidavit of any kind of service ("PROOF OF
#: PERSONAL SERVICE", "CERTIFICATE OF SERVICE BY MAIL"), or a service or mailing list.
#: A whole short line, so a sentence that mentions a proof of service never ends the body.
_PROOF = re.compile(
    r"(?i)^[\W\d]*(?:(?:proof|certificate|declaration|affidavit)\s+of\s+(?:[a-z.,/&-]+\s+){0,4}?service"
    r"(?:\s+(?:by|via|on|upon)\s+[a-z0-9.,/&\s-]{1,40})?|(?:service|mailing)\s+list)(?:\s*\([^)]{0,60}\))*[\W\d]*$"
)
_PROOF_LONGEST = 100
#: "TO PLAINTIFF AND HER ATTORNEYS OF RECORD": the other side, named on a served paper;
#: "cc: ..." under a letter's signature: the people it was copied to.
_OF_RECORD = re.compile(r"(?i)\battorneys?\s+of\s+record\b|^\s*b?c\.?c\.?\s*[:.]")
#: A letter's closing, a whole short line: its signer is named after it.
_CLOSING = re.compile(
    r"(?i)^\s*(very\s+truly\s+yours|yours\s+(very\s+)?truly|sincerely(\s+yours)?|respectfully(\s+(yours|submitted))?"
    r"|(best|kind|warm)?\s*regards|thank\s+you)\s*[,.]?\s*$"
)


@dataclass(frozen=True)
class Pick:
    """A paper the library should hold as an example of ``kind``."""

    kind: str
    set_type: str | None
    attorney_name: str
    attorney_key: str
    file_id: str
    matter_id: str
    version: str
    sha256: str
    saved: str
    words: int
    size: int
    #: The sha256 of the file as the library stores it, when it differs from the
    #: source's (fonts dropped): the library's ledger may hold either.
    made_sha: str | None = None

    def shas(self) -> tuple[str, ...]:
        return (self.sha256, self.made_sha) if self.made_sha else (self.sha256,)


@dataclass(frozen=True)
class Skip:
    """A file not picked, and why (one of :data:`SKIP_CODES`)."""

    code: str


def kinds() -> tuple[str, ...]:
    """The kinds this chooses for: every library example slot (``stock.EXAMPLE_KINDS``,
    the registry's) that has a name rule (``hunt_rules.RULES``). A slot with none is
    in :func:`unruled`, with why; a test holds every slot to one or the other, so a
    kind added to the registry never starts empty unsaid (2026-12-22: the firm's
    complaints had no slot and no rule, and three were drafted from none)."""
    from ..library_setup.stock import EXAMPLE_KINDS  # the stock imports this package

    return tuple(k for k in EXAMPLE_KINDS if k in RULES)


def unruled() -> dict[str, str]:
    """Each library example slot no rule reads, to why: its reason in
    ``hunt_rules.UNRULED``, else ``no_rule`` (a defect the parity test fails on)."""
    from ..library_setup.stock import EXAMPLE_KINDS

    return {k: UNRULED.get(k, "no_rule") for k in EXAMPLE_KINDS if k not in RULES}


def not_final(name: str) -> bool:
    """The name says the file is unfinished."""
    return bool(_NOT_FINAL.search(name or ""))


def _bump(counts: dict[str, int] | None, code: str) -> None:
    if counts is not None:
        counts[code] = counts.get(code, 0) + 1


def candidates(kind: str, rows: Iterable[Mapping[str, Any]], counts: dict[str, int] | None = None) -> list[Mapping]:
    """The rows named as ``kind`` and not as unfinished, newest first. ``counts``:
    the named rows left out, by code."""
    out = []
    for row in rows:
        name = str(row.get("name") or "")
        if not classify(kind, name):
            continue
        if not_final(name):
            _bump(counts, "not_final")
        elif int(row.get("sizeBytes") or 0) > MAX_BYTES:
            _bump(counts, "too_large")
        else:
            out.append(row)
    return sorted(out, key=lambda r: str(r.get("dateModified") or ""), reverse=True)


def unmatched(rows: Iterable[Mapping[str, Any]]) -> int:
    """How many rows no kind's name rule reads: a firm whose naming the rules miss
    shows here as a gap, never as "it has none"."""
    return sum(1 for r in rows if not any(classify(k, str(r.get("name") or "")) for k in RULES))


def _named(lines: Sequence[str], roster: Sequence[str]) -> list[str]:
    text = "\n".join(lines)
    return [n for n in roster if person(n).search(text)]


def _head_end(paras: Sequence[str]) -> int:
    """Where the attorney block ends: at the court's name, never past ``CAPTION_LINES``."""
    head = paras[:CAPTION_LINES]
    return next((i for i, p in enumerate(head) if _COURT.search(p)), len(head))


def _signature(paras: Sequence[str]) -> list[str]:
    """The signature: the last paragraphs before a proof of service, if one follows,
    and never the attorney block of a short paper."""
    end = next((i for i, p in enumerate(paras) if i and len(p) <= _PROOF_LONGEST and _PROOF.match(p)), len(paras))
    start = max(end - SIGNATURE_LINES, min(_head_end(paras), end))
    return [p for p in paras[start:end] if not _OF_RECORD.search(p)]


def _signed_off(paras: Sequence[str]) -> list[str]:
    """A letter's signature: the lines after its last closing ("Very truly yours,"), never its letterhead or its
    addressee; none without a closing."""
    at = max((i for i, p in enumerate(paras) if _CLOSING.match(p)), default=None)
    return [] if at is None else [p for p in paras[at + 1 : at + 1 + SIGNATURE_LINES] if not _OF_RECORD.search(p)]


def _caption(paras: Sequence[str]) -> list[str]:
    """The attorney block: the first paragraphs, up to the court's name."""
    return [p for p in paras[: _head_end(paras)] if not _OF_RECORD.search(p)]


def signer(paras: Sequence[str], roster: Sequence[str], caption: bool = True) -> str | Skip:
    """The one roster attorney a signed paper names: its signature, else its
    attorney block (``caption``: a kind whose top names whose it is). The
    signature decides when it names one."""
    for place in (_signature(paras), _caption(paras)) if caption else (_signed_off(paras),):
        found = _named(place, roster)
        if len(found) > 1:
            return Skip("several_signers")
        if found:
            return found[0]
    return Skip("no_roster_signer")


def _matter_attorney(responsible: str | None, roster: Sequence[str]) -> str | Skip:
    key = attorney_key(responsible)
    match = [n for n in roster if key and attorney_key(n) == key]
    return match[0] if match else Skip("no_matter_attorney")


def _allowed(kind: str) -> tuple[str, ...]:
    """The set types a library slot of ``kind`` takes (``stock.example_made``)."""
    return {"discovery_set": tuple(set_items.WORDS), "discovery_response": tuple(SET_TYPES)}.get(kind, ())


def _name_types(name: str) -> set[str]:
    """Every set type a file name names (``sets.variants``, ``provenance.name_kind``)."""
    found = {u.key for u in sets.variants(provenance.words(name))}
    if provenance.name_kind(name) == "form_interrogatories":
        found.add("form_interrogatories")
    return found


def _label_types(text: str) -> set[str]:
    """Every set type a response's body names: a set's label ("Special
    Interrogatories") or the request label it restates (``SET_TYPES``)."""
    found = set()
    for key, labels in SET_TYPES.items():
        words = "|".join(r"\s+".join(map(re.escape, label.split())) for label in labels)
        if re.search(rf"(?i)(?<![a-z])({words})(?![a-z])", text):
            found.add(key)
    return found


def set_type(kind: str, name: str, paras: Sequence[str]) -> str | None | Skip:
    """The one set type a discovery paper is: its name's, else its body's. None for a
    kind without set types."""
    allowed = _allowed(kind)
    if not allowed:
        return None
    named = _name_types(name) & set(allowed)
    if len(named) == 1:
        return named.pop()
    if named:
        return Skip("set_type_unclear")
    text = "\n".join(paras[:BODY_LINES])
    if kind == "discovery_set":
        variant = set_items.variant_of(text)
        return variant if variant in allowed else Skip("set_type_unclear")
    body = _label_types(text) & set(allowed)
    return body.pop() if len(body) == 1 else Skip("set_type_unclear")


def _read(blob: bytes) -> list[str] | None:
    try:
        return paragraphs(zipfile.ZipFile(io.BytesIO(blob)))
    except (KeyError, zipfile.BadZipFile, etree.XMLSyntaxError, AttributeError):
        return None


def judge(
    kind: str,
    row: Mapping[str, Any],
    blob: bytes,
    roster_names: Sequence[str],
    responsible: str | None,
    ours: bool,
) -> Pick | Skip:
    """One file of ``kind``: a :class:`Pick`, or the :class:`Skip` that says why not.
    ``ours``: the Operator wrote it. ``responsible``: the matter's attorney, read for
    an unsigned kind only."""
    if ours:
        return Skip("operator_paper")
    paras = _read(blob)
    if paras is None:
        return Skip("unreadable")
    words = sum(len(p.split()) for p in paras)
    lo, hi = RULES[kind].words
    if not lo <= words <= hi:
        return Skip("words_out_of_band")
    roster = [n for n in roster_names if len((n or "").split()) > 1]
    rule = RULES[kind]
    who = signer(paras, roster, rule.caption) if rule.signed else _matter_attorney(responsible, roster)
    if isinstance(who, Skip):
        return who
    st = set_type(kind, str(row.get("name") or ""), paras)
    if isinstance(st, Skip):
        return st
    return Pick(
        kind=kind,
        set_type=st,
        attorney_name=who,
        attorney_key=attorney_key(who),
        file_id=str(row.get("id") or ""),
        matter_id=str(row.get("matter_id") or ""),
        version=str(row.get("versionId") or ""),
        sha256=hashlib.sha256(blob).hexdigest(),
        saved=str(row.get("dateModified") or ""),
        words=words,
        size=len(blob),
    )


def _refused(p: Pick, held: Collection[str], retired: Collection[str], seen: set[str]) -> str | None:
    keys = (p.file_id, *p.shas())
    if any(h in seen for h in p.shas()):
        return "same_bytes"
    if any(k in retired for k in keys):
        return "retired"
    if any(k in held for k in keys):
        return "in_library"
    return None


def plan(
    picks: Iterable[Pick],
    held: Collection[str],
    retired: Collection[str],
    counts_held: Mapping[tuple[str, str | None, str], int],
    target: int = 3,
    byte_cap: int | None = None,
    counts: dict[str, int] | None = None,
) -> list[Pick]:
    """The picks the library takes, in the order given (newest first from
    :func:`candidates`). ``held`` / ``retired``: file ids and sha256s the library
    holds or retired. ``counts_held``: the examples it already holds per (kind, set
    type, attorney key), which count toward ``target``. ``byte_cap``: the most bytes
    planned per kind. ``counts``: the picks left out, by code."""
    out: list[Pick] = []
    seen: set[str] = set()
    have = dict(counts_held)
    spent: dict[str, int] = {}
    for p in picks:
        code = _refused(p, held, retired, seen)
        seen.update(p.shas())
        slot = (p.kind, p.set_type, p.attorney_key)
        if code is None and have.get(slot, 0) >= target:
            code = "at_cap"
        if code is None and byte_cap is not None and spent.get(p.kind, 0) + p.size > byte_cap:
            code = "over_byte_cap"
        if code:
            _bump(counts, code)
            continue
        out.append(p)
        have[slot] = have.get(slot, 0) + 1
        spent[p.kind] = spent.get(p.kind, 0) + p.size
    return out
