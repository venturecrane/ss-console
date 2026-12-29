"""The accepted-file ledger: which library files a firm has said yes to.

WHY (design 2026-11-06). The newest file of a name in a firm's library cannot
be trusted: on the one live client seat every class template is the Operator's
own starter, three kinds hold several files under one name, and the case
system's history names the same user for a file a person saved and a file the
Operator wrote. So a file is used only once it is ACCEPTED, and the seat keeps
the list. One entry per (kind, attorney or none) slot:

    kind         the slot's kind: a document kind of the registry
                 (operator/contracts/document-kinds.yaml), and for a kind the
                 registry lists variants for, one of them after a dot
                 (``demand_letter.pre_suit``), because each variant is written in
                 a file of its own. :func:`slot_name` builds it, :func:`parse_slot`
                 reads it, :func:`slot_problems` checks it against the registry
    attorney     the attorney key, or null for the firm's own file of the kind
    file_id      the file in the library
    version      the accepted saved version of that file
    sha256       the digest of exactly that version's bytes
    contract     "styles": page setup, header, footer and named styles, the body
                 written fresh (ADR 0083, 2026-08-19 amendment); "marked": a firm
                 document whose words were replaced by marked places
                 (``[[name]]``, the firm-base code); "prototypes": a firm document
                 holding one tagged prototype paragraph or table of each kind
                 (``PROTO:<kind>``), which the demand writer clones
                 (``tasks/demand/house.py``); "example": one of the firm's own
                 finished documents, kept whole, whose wording and voice a first
                 draft of the kind follows (2026-12-03). An example is not a
                 base: several may be accepted for one slot, in order, and
                 :meth:`Ledger.entry_for` never returns one; "court_form": one of
                 the firm's own SERVED copies of a court's fillable form (a PDF:
                 DISC-001, the form interrogatories), kept whole, whose checked
                 boxes and caption a new set of the same form follows
                 (2026-12-13). Like an example it is not a base and replaces
                 nothing: several are kept for one slot, in order, only
                 :meth:`Ledger.court_forms` returns one, and neither
                 :meth:`Ledger.entry_for` nor :meth:`Ledger.examples_for` ever does
    set_type     OPTIONAL, an example only: the kind of discovery set it is
                 (``requests_for_admission``), so a response to requests for
                 admission follows the firm's own response to requests for
                 admission and never its response to requests for production.
                 Absent for an example of any set type and on every other entry,
                 so a ledger written before it existed reads, and dumps, the same
    source_matter_id OPTIONAL, an example only: the id of the matter whose filed
                 paper the example was made from (provenance only, never read
                 for drafting), so a keeper can tell which matters it has looked
                 at. Absent on every other entry and on an example stocked
                 before it existed, so an older ledger reads, and dumps, the same.
                 READ, NOT YET WRITTEN (2026-12-21): an image older than this
                 reader refuses a whole ledger holding a key it does not know,
                 so no writer puts it in until every seat reads it
    court_form   REQUIRED on a court_form entry and absent on every other:
                 ``{"form", "revision", "case_class", "answering_kind",
                 "source_file_id"}``: the court form's number (``DISC-001``), its
                 revision date (``2024-01-01``), the kind of case the set was
                 served in (:data:`CASE_CLASSES`), the kind of party it asked
                 (:data:`ANSWERING_KINDS`, or null when not known), and the matter
                 file it was copied from (provenance only: ``file_id`` is the copy
                 in the firm's Document Library folder, the file the ledger names)
    accepted_by  who said yes
    accepted_at  when, ISO 8601 UTC
    replaces     the slot's previous accepted file (file_id, version, sha256),
                 or null
    chart_source OPTIONAL, a memo only: where its tables' look came from when the
                 firm's chosen memo had no chart of its own (``tasks/drafting/
                 memo_charts``): ``{"from": "firm_memo", "file_id", "sha256"}``, the
                 firm's own chart memo, or ``{"from": "body_look", "file_id": "",
                 "sha256": ""}``. Absent when the file's charts are its own, so a
                 ledger written before it existed reads, and dumps, the same

A replaced entry moves to ``superseded``, so the ledger answers "what did we use
before" without a second store.

A RETIRED ENTRY (2026-12-08) is one SMD took out of use: it sits in ``superseded``
carrying ``retired`` (who, when, why), so no reader returns it again. The file stays
on the matter. The step: ``establish_intake/library_retire.py``.

A LATER RELEASE'S ENTRY IS KEPT, NOT REFUSED (2026-12-03). An entry whose
``contract`` is a word this code does not know is a later release's. It is not
checked, not read and not counted in a slot: it rides in ``Ledger.others`` (and
``others_superseded``) exactly as written, a rewrite puts it back after the known
entries, and the spec applier still installs the copy it names
(:meth:`Ledger.file_shas`), so a seat rolled back past that release keeps
drafting on its bases and loses nothing it will need again. Only a lowercase
word (``[a-z][a-z_]*``) that is not a known contract written another way counts:
"Styles", "styles ", "style" or "STYLES" is a typo of a base, checked in full and
refused as before, never a base silently gone from its slot.

WHERE IT LIVES ON A SEAT, and what writes it. In the seat's root-owned spec
store, beside ``layout.json``: ``<SMD_SPEC_DIR>/library/accepted.json``
(``/var/lib/smd-config/specs/library/accepted.json``), its sha256 recorded by
root in ``manifest.json`` under ``library_ledger``. The writer goes through the
existing root-owned spec install path: the root-side establishment intake
(``establish_intake/library_accept.py``) writes the new ledger (the output of
:func:`accept`) to the firm's own vault object ``vaults/<slug>/library/accepted.json``,
each accepted file's bytes beside it at ``vaults/<slug>/library/files/<sha256>.docx``,
and the spec applier (``spec_applier/library.py``) installs both and records
their digests in the manifest. Nothing on the agent side writes it. This module
holds the format, a pure parser and validator, the pure acceptance function, and
the one read-only reader of an installed ledger. The overlay keeps a byte-equal
copy at ``operator/hermes-smd-overlay/shared/library_ledger.py``, because the
overlay does not install this package; ``tests/test_library_seat_copy.py`` in
the overlay fails if the two differ.

"CANNOT LOOK" IS NEVER "NONE". :func:`read_installed` answers one of three:
``EMPTY`` (no ledger installed: an ordinary seat with nothing accepted yet),
``OK`` (a ledger its manifest vouches for), ``UNUSABLE`` (present but
unreadable, invalid or unvouched). A caller holds an UNUSABLE answer for SMD; it
never drafts on a plain base as though nothing were accepted.

STANDARD LIBRARY ONLY.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
#: The ledger's path inside the spec store, and its manifest key.
LEDGER_REL = "library/accepted.json"
MANIFEST = "manifest.json"
MANIFEST_KEY = "library_ledger"

STYLES = "styles"
MARKED = "marked"
PROTOTYPES = "prototypes"
EXAMPLE = "example"
COURT_FORM = "court_form"
CONTRACTS = (STYLES, MARKED, PROTOTYPES, EXAMPLE, COURT_FORM)
#: The contracts a document is made IN: one per slot, the one ``entry_for`` returns.
BASE_CONTRACTS = (STYLES, MARKED, PROTOTYPES)
#: The contracts several of which a slot keeps, in order, and that replace nothing.
LISTED_CONTRACTS = (EXAMPLE, COURT_FORM)

OK = "ok"
EMPTY = "empty"
UNUSABLE = "unusable"

_SHA = re.compile(r"^[0-9a-f]{64}$")
#: The shape of a contract word a later release may add.
_CONTRACT_WORD = re.compile(r"[a-z][a-z_]*")
#: The kinds whose example names the set type it is: a discovery example of no
#: set type would stand in for every type, and a draft follows its own type only.
TYPED_EXAMPLE_KINDS = ("discovery_set", "discovery_response")
_SLOT = re.compile(r"^([a-z][a-z0-9_]*)(?:\.([a-z][a-z0-9_]*))?$")
_WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_ENTRY_KEYS = frozenset(
    {
        "kind",
        "attorney",
        "file_id",
        "version",
        "sha256",
        "contract",
        "accepted_by",
        "accepted_at",
        "replaces",
    }
)
_REPLACED_KEYS = frozenset({"file_id", "version", "sha256"})
CHART_SOURCE = "chart_source"
CHART_FROM = ("firm_memo", "body_look")
SET_TYPE = "set_type"
SOURCE_MATTER = "source_matter_id"
RETIRED = "retired"
_RETIRED_KEYS = frozenset({"by", "at", "why"})
#: A court form entry's own description (module doc).
COURT_FORM_KEYS = frozenset({"form", "revision", "case_class", "answering_kind", "source_file_id"})
#: The document kinds a court form is kept for: the sets the firm serves.
COURT_FORM_KINDS = ("discovery_set",)
#: The kind of case a served set was in: its checked boxes differ by it.
CASE_CLASSES = ("motor_vehicle", "other")
#: The kind of party a served set asked, when known.
ANSWERING_KINDS = ("person", "company")
_FORM_NUMBER = re.compile(r"^[A-Z]{2,8}-\d{3}$")
_REVISION = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_OPTIONAL_KEYS = frozenset({CHART_SOURCE, SET_TYPE, RETIRED, COURT_FORM, SOURCE_MATTER})
_TOP_KEYS = frozenset({"schema_version", "entries", "superseded"})


class LedgerInvalid(ValueError):
    """The bytes are not a ledger this code reads. ``problems`` names why."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems)[:300])
        self.problems = problems


class AcceptanceInvalid(ValueError):
    """An acceptance that cannot go in the ledger; nothing changed."""


@dataclass(frozen=True)
class Replaced:
    file_id: str
    version: str
    sha256: str


@dataclass(frozen=True)
class Entry:
    kind: str
    attorney: str | None
    file_id: str
    version: str
    sha256: str
    contract: str
    accepted_by: str
    accepted_at: str
    replaces: Replaced | None = None
    chart_source: dict[str, str] | None = None
    set_type: str | None = None
    #: Out of use, by SMD: {"by", "at", "why"}; only ever on a superseded entry.
    retired: dict[str, str] | None = None
    #: A court form's own description (module doc); only ever on a court_form entry.
    court_form: dict[str, Any] | None = None
    #: The matter an example's filed paper came from (module doc); only ever on an example.
    source_matter_id: str | None = None

    @property
    def slot(self) -> tuple[str, str | None]:
        return (self.kind, self.attorney)

    @property
    def is_example(self) -> bool:
        return self.contract == EXAMPLE

    @property
    def is_base(self) -> bool:
        """A file a document is made in: never an example, never a court form."""
        return self.contract in BASE_CONTRACTS

    @property
    def is_court_form(self) -> bool:
        return self.contract == COURT_FORM


#: An acceptance is an entry before it is placed: ``replaces`` is the ledger's
#: to fill, so an acceptance carries none.
Acceptance = Entry


@dataclass(frozen=True)
class Ledger:
    entries: tuple[Entry, ...] = ()
    superseded: tuple[Entry, ...] = ()
    #: A later release's entries (an unknown contract), as written; never read here.
    others: tuple[dict[str, Any], ...] = field(default=(), hash=False)
    others_superseded: tuple[dict[str, Any], ...] = field(default=(), hash=False)

    def file_shas(self) -> set[str]:
        """The copy of every current entry, a later release's included, so none is pruned."""
        later = {r.get("sha256") for r in self.others}
        return {e.sha256 for e in self.entries} | {
            d for d in later if isinstance(d, str) and _SHA.fullmatch(d)
        }

    def entry_for(self, kind: str, attorney: str | None) -> Entry | None:
        """The slot's accepted base (never an example)."""
        for entry in self.entries:
            if entry.slot == (kind, attorney) and entry.is_base:
                return entry
        return None

    def examples_for(
        self, kind: str, set_type: str | None, attorney: str | None
    ) -> tuple[Entry, ...]:
        """The examples accepted for exactly (kind, set_type, attorney), in acceptance order."""
        want = (kind, set_type, attorney)
        return tuple(
            e for e in self.entries if e.is_example and (e.kind, e.set_type, e.attorney) == want
        )

    def court_forms(self, form: str, revision: str) -> tuple[Entry, ...]:
        """The firm's served copies of court form ``form`` at ``revision`` in use, in
        acceptance order, of every attorney and case class (the reader narrows them)."""
        kept = [(e, e.court_form or {}) for e in self.entries if e.is_court_form]
        return tuple(e for e, d in kept if (d.get("form"), d.get("revision")) == (form, revision))


@dataclass(frozen=True)
class LedgerRead:
    """What the seat's store holds. ``ledger`` is set only when ``status`` is
    OK or EMPTY; an UNUSABLE read carries the reason and no ledger at all, so
    no caller can read it as empty by accident."""

    status: str
    ledger: Ledger | None
    reason: str = ""


# ---- the slot's kind -----------------------------------------------------------------


def slot_name(kind: str, variant: str | None = None) -> str:
    """The ledger kind for ``kind`` and, when it has one, its ``variant``.
    Raises ValueError for a name that is not lowercase identifier words."""
    name = f"{kind}.{variant}" if variant else kind
    parse_slot(name)
    return name


def parse_slot(name: str) -> tuple[str, str | None]:
    """(kind, variant or None) of a slot's kind. Raises ValueError."""
    m = _SLOT.match(name) if isinstance(name, str) else None
    if m is None:
        raise ValueError(f"{name!r} is not a slot kind (kind, or kind.variant)")
    return m.group(1), m.group(2)


def slot_problems(name: str, variants: dict[str, tuple[str, ...]]) -> list[str]:
    """Why ``name`` is not a slot of the registry ``variants`` (each kind to its
    variants, ``()`` for none); empty when it is one. A kind that has variants
    is accepted only with one of them: its files differ by variant."""
    try:
        kind, variant = parse_slot(name)
    except ValueError as exc:
        return [str(exc)]
    if kind not in variants:
        return [f"kind {kind!r} is not in the document-kind registry"]
    listed = variants[kind]
    if variant is None and listed:
        return [f"kind {kind!r} has variants {list(listed)}; a slot names one"]
    if variant is not None and variant not in listed:
        return [f"variant {variant!r} is not one the registry lists for {kind!r} ({list(listed)})"]
    return []


# ---- validation -------------------------------------------------------------------


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _replaced_problems(where: str, raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, dict) or set(raw) != _REPLACED_KEYS:
        return [f"{where}.replaces must be null or {{file_id, version, sha256}}"]
    out = [f"{where}.replaces.{k} is empty" for k in ("file_id", "version") if not _text(raw[k])]
    if not isinstance(raw["sha256"], str) or not _SHA.fullmatch(raw["sha256"]):
        out.append(f"{where}.replaces.sha256 is not a sha256")
    return out


def chart_source_problems(where: str, raw: Any) -> list[str]:
    """Why ``raw`` is not a ``chart_source``; empty when it is one (or absent: None)."""
    if raw is None:
        return []
    if (
        not isinstance(raw, dict)
        or set(raw) != {"from", "file_id", "sha256"}
        or raw["from"] not in CHART_FROM
    ):
        return [f"{where}.chart_source must be {{from: firm_memo|body_look, file_id, sha256}}"]
    if raw["from"] == "firm_memo" and not (
        _text(raw["file_id"]) and isinstance(raw["sha256"], str) and _SHA.fullmatch(raw["sha256"])
    ):
        return [f"{where}.chart_source names the firm's memo by file id and sha256"]
    return []


def _near_known(word: str) -> bool:
    """A known contract written another way ("Styles", "styles ", "style"): a typo, never new."""
    folded = word.strip().casefold().rstrip("s")
    return any(folded == known.rstrip("s") for known in CONTRACTS)


def _later(raw: Any) -> bool:
    """A later release's entry: an object whose contract is a lowercase word this code
    does not know and that is not a known contract written another way. Anything else
    is checked in full, so a near miss refuses the ledger as before."""
    if not isinstance(raw, dict):
        return False
    word = raw.get("contract")
    return (
        isinstance(word, str)
        and _CONTRACT_WORD.fullmatch(word) is not None
        and not _near_known(word)
    )


def _entry_problems(where: str, raw: Any) -> list[str]:
    if not isinstance(raw, dict):
        return [f"{where} is not an object"]
    if set(raw) - _OPTIONAL_KEYS != _ENTRY_KEYS:
        missing, extra = (
            sorted(_ENTRY_KEYS - set(raw)),
            sorted(set(raw) - _ENTRY_KEYS - _OPTIONAL_KEYS),
        )
        return [f"{where} has missing keys {missing} or unknown keys {extra}"]
    out = [
        f"{where}.{k} is empty"
        for k in ("kind", "file_id", "version", "accepted_by")
        if not _text(raw[k])
    ]
    if _text(raw["kind"]):
        try:
            parse_slot(raw["kind"])
        except ValueError as exc:
            out.append(f"{where}.kind: {exc}")
    if raw["attorney"] is not None and not _text(raw["attorney"]):
        out.append(f"{where}.attorney must be null or an attorney key")
    if not isinstance(raw["sha256"], str) or not _SHA.fullmatch(raw["sha256"]):
        out.append(f"{where}.sha256 is not a lowercase sha256")
    if raw["contract"] not in CONTRACTS:
        out.append(f"{where}.contract must be one of {list(CONTRACTS)}")
    if not isinstance(raw["accepted_at"], str) or not _WHEN.match(raw["accepted_at"]):
        out.append(f"{where}.accepted_at is not ISO 8601 UTC")
    out += chart_source_problems(where, raw.get(CHART_SOURCE))
    out += _set_type_problems(where, raw)
    if SOURCE_MATTER in raw and (raw["contract"] != EXAMPLE or not _text(raw[SOURCE_MATTER])):
        out.append(f"{where}.source_matter_id is an example's matter id only")
    out += court_form_problems(where, raw)
    out += retired_problems(where, raw.get(RETIRED, None), RETIRED in raw)
    return out + _replaced_problems(where, raw["replaces"])


def retired_problems(where: str, raw: Any, present: bool) -> list[str]:
    """A retirement names who, when (ISO 8601 UTC) and why; absent on every entry not retired."""
    if not present:
        return []
    if not isinstance(raw, dict) or set(raw) != _RETIRED_KEYS:
        return [f"{where}.retired must be an object of exactly {sorted(_RETIRED_KEYS)}"]
    out = [f"{where}.retired.{k} is empty" for k in ("by", "why") if not _text(raw[k])]
    if not isinstance(raw["at"], str) or not _WHEN.match(raw["at"]):
        out.append(f"{where}.retired.at is not ISO 8601 UTC")
    return out


def court_form_problems(where: str, raw: dict[str, Any]) -> list[str]:
    """A court_form entry is of a court form kind, describes its form exactly, names
    no set type or chart, and replaces nothing; no other entry carries a description."""
    if raw.get("contract") != COURT_FORM:
        return [f"{where}.court_form is for a court_form entry only"] if COURT_FORM in raw else []
    out: list[str] = []
    if raw.get("kind") not in COURT_FORM_KINDS:
        out.append(f"{where}.kind must be one of {list(COURT_FORM_KINDS)} for a court form")
    if raw.get("replaces") is not None:
        out.append(f"{where}.replaces must be null for a court form")
    out += [f"{where}.{k} is not for a court form" for k in (SET_TYPE, CHART_SOURCE) if k in raw]
    desc = raw.get(COURT_FORM)
    if not isinstance(desc, dict) or set(desc) != COURT_FORM_KEYS:
        return [*out, f"{where}.court_form must be an object of exactly {sorted(COURT_FORM_KEYS)}"]
    if not isinstance(desc["form"], str) or not _FORM_NUMBER.match(desc["form"]):
        out.append(f"{where}.court_form.form is not a court form number (DISC-001)")
    if not isinstance(desc["revision"], str) or not _REVISION.match(desc["revision"]):
        out.append(f"{where}.court_form.revision is not a date (YYYY-MM-DD)")
    if desc["case_class"] not in CASE_CLASSES:
        out.append(f"{where}.court_form.case_class must be one of {list(CASE_CLASSES)}")
    if desc["answering_kind"] is not None and desc["answering_kind"] not in ANSWERING_KINDS:
        out.append(f"{where}.court_form.answering_kind must be null or {list(ANSWERING_KINDS)}")
    if not _text(desc["source_file_id"]):
        out.append(f"{where}.court_form.source_file_id is empty")
    return out


def _set_type_problems(where: str, raw: dict[str, Any]) -> list[str]:
    """An example's set type is one identifier word; no other entry carries one,
    and an example replaces nothing (several are accepted for one slot)."""
    out = []
    if SET_TYPE in raw:
        st = raw[SET_TYPE]
        if raw["contract"] != EXAMPLE:
            out.append(f"{where}.set_type is for an example only")
        elif not isinstance(st, str) or not re.match(r"^[a-z][a-z0-9_]*$", st):
            out.append(f"{where}.set_type is not a set type word")
    if raw["contract"] == EXAMPLE and raw["replaces"] is not None:
        out.append(f"{where}.replaces must be null for an example")
    if raw["contract"] == EXAMPLE and raw["kind"] in TYPED_EXAMPLE_KINDS and not raw.get(SET_TYPE):
        out.append(f"{where}.set_type is required: a {raw['kind']} example names its set type")
    return out


def validate_ledger(doc: Any) -> list[str]:
    """Every reason ``doc`` is not a valid ledger; empty when it is one."""
    if not isinstance(doc, dict):
        return ["the ledger is not an object"]
    if set(doc) != _TOP_KEYS:
        return [f"the ledger's keys must be exactly {sorted(_TOP_KEYS)}"]
    if doc["schema_version"] != SCHEMA_VERSION:
        return [f"the ledger is schema {doc['schema_version']!r}, this code reads {SCHEMA_VERSION}"]
    out: list[str] = []
    for name in ("entries", "superseded"):
        if not isinstance(doc[name], list):
            out.append(f"{name} is not a list")
            continue
        for i, raw in enumerate(doc[name]):
            out += [] if _later(raw) else _entry_problems(f"{name}[{i}]", raw)
    if out:
        return out
    out += [
        f"entries[{i}] is retired, so it belongs in superseded"
        for i, raw in enumerate(doc["entries"])
        if not _later(raw) and RETIRED in raw
    ]
    seen: set[tuple[Any, ...]] = set()
    for raw in (r for r in doc["entries"] if not _later(r)):
        if raw["contract"] == EXAMPLE:
            key = (raw["kind"], raw.get(SET_TYPE), raw["attorney"], raw["sha256"])
            slot: tuple[Any, ...] = (EXAMPLE, *key)
            if slot in seen:
                out.append(f"the same example twice for kind {slot[1]!r}, set type {slot[2]!r}")
        elif raw["contract"] == COURT_FORM:
            slot = (COURT_FORM, raw["kind"], raw["attorney"], raw["sha256"])
            if slot in seen:
                out.append(f"the same court form twice for kind {slot[1]!r}")
        else:
            slot = (raw["kind"], raw["attorney"])
            if slot in seen:
                out.append(f"two accepted files for kind {slot[0]!r}, attorney {slot[1]!r}")
        seen.add(slot)
    return out


# ---- the format ---------------------------------------------------------------------


def _entry(raw: dict[str, Any]) -> Entry:
    rep = raw["replaces"]
    return Entry(
        kind=raw["kind"],
        attorney=raw["attorney"],
        file_id=raw["file_id"],
        version=raw["version"],
        sha256=raw["sha256"],
        contract=raw["contract"],
        accepted_by=raw["accepted_by"],
        accepted_at=raw["accepted_at"],
        replaces=Replaced(rep["file_id"], rep["version"], rep["sha256"]) if rep else None,
        chart_source=dict(raw[CHART_SOURCE]) if raw.get(CHART_SOURCE) else None,
        set_type=raw.get(SET_TYPE),
        retired=dict(raw[RETIRED]) if raw.get(RETIRED) else None,
        court_form=dict(raw[COURT_FORM]) if raw.get(COURT_FORM) else None,
        source_matter_id=raw.get(SOURCE_MATTER),
    )


def _entry_json(entry: Entry) -> dict[str, Any]:
    rep = entry.replaces
    out: dict[str, Any] = {
        "kind": entry.kind,
        "attorney": entry.attorney,
        "file_id": entry.file_id,
        "version": entry.version,
        "sha256": entry.sha256,
        "contract": entry.contract,
        "accepted_by": entry.accepted_by,
        "accepted_at": entry.accepted_at,
        "replaces": {"file_id": rep.file_id, "version": rep.version, "sha256": rep.sha256}
        if rep
        else None,
    }
    if entry.chart_source is not None:  # as given: the validator names any shape that is not one
        cs = entry.chart_source
        out[CHART_SOURCE] = dict(cs) if isinstance(cs, dict) else cs
    if entry.set_type is not None:  # written only when present: older ledgers dump the same
        out[SET_TYPE] = entry.set_type
    if entry.retired is not None:  # written only when retired: older ledgers dump the same
        out[RETIRED] = dict(entry.retired)
    if entry.court_form is not None:  # as given: the validator names any shape that is not one
        cf = entry.court_form
        out[COURT_FORM] = dict(cf) if isinstance(cf, dict) else cf
    if entry.source_matter_id is not None:  # written only when present: older ledgers dump the same
        out[SOURCE_MATTER] = entry.source_matter_id
    return out


def parse_ledger(data: bytes) -> Ledger:
    """The ledger these bytes hold. Raises ``LedgerInvalid``; never guesses."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise LedgerInvalid([f"the ledger is not JSON ({type(exc).__name__})"]) from exc
    problems = validate_ledger(doc)
    if problems:
        raise LedgerInvalid(problems)
    return Ledger(
        entries=tuple(_entry(e) for e in doc["entries"] if not _later(e)),
        superseded=tuple(_entry(e) for e in doc["superseded"] if not _later(e)),
        others=tuple(e for e in doc["entries"] if _later(e)),
        others_superseded=tuple(e for e in doc["superseded"] if _later(e)),
    )


def dump_ledger(ledger: Ledger) -> bytes:
    """The ledger's bytes, deterministic, so root can digest what it wrote."""
    doc = {
        "schema_version": SCHEMA_VERSION,
        "entries": [_entry_json(e) for e in ledger.entries] + list(ledger.others),
        "superseded": [_entry_json(e) for e in ledger.superseded] + list(ledger.others_superseded),
    }
    return json.dumps(doc, indent=2, sort_keys=True).encode("utf-8") + b"\n"


# ---- acceptance -------------------------------------------------------------------


def accept(ledger: Ledger, acceptance: Acceptance) -> Ledger:
    """The ledger after ``acceptance``. Pure: no I/O, ``ledger`` is not changed.

    The acceptance takes its (kind, attorney) slot; the slot's previous entry,
    if any, becomes ``replaces`` and moves to ``superseded``. Accepting the very
    file, version and bytes already accepted returns the ledger unchanged.
    Raises ``AcceptanceInvalid`` for an acceptance the ledger cannot hold.
    """
    raw = _entry_json(replace(acceptance, replaces=None))
    problems = _entry_problems("acceptance", raw)
    if acceptance.replaces is not None:
        problems.append("acceptance.replaces is the ledger's to fill, not the caller's")
    if problems:
        raise AcceptanceInvalid("; ".join(problems))
    if acceptance.contract in LISTED_CONTRACTS:
        return _add_listed(ledger, acceptance)
    current = ledger.entry_for(acceptance.kind, acceptance.attorney)
    if (
        current is not None
        and (
            current.file_id,
            current.version,
            current.sha256,
            current.contract,
        )
        == (
            acceptance.file_id,
            acceptance.version,
            acceptance.sha256,
            acceptance.contract,
        )
        and current.chart_source == acceptance.chart_source
    ):
        return ledger
    placed = replace(
        acceptance,
        replaces=Replaced(current.file_id, current.version, current.sha256) if current else None,
    )
    kept = tuple(e for e in ledger.entries if not e.is_base or e.slot != placed.slot)
    superseded = ledger.superseded + ((current,) if current else ())
    return replace(ledger, entries=kept + (placed,), superseded=superseded)


def _listed_key(e: Entry) -> tuple[Any, ...]:
    return (e.contract, e.kind, e.set_type, e.attorney, e.sha256)


def _add_listed(ledger: Ledger, acceptance: Acceptance) -> Ledger:
    """An example or a court form joins its slot's list at the end; the very file
    already there (same contract, slot and bytes) returns the ledger unchanged.
    Nothing is replaced."""
    if any(_listed_key(e) == _listed_key(acceptance) for e in ledger.entries):
        return ledger
    return replace(ledger, entries=ledger.entries + (acceptance,))


# ---- the installed ledger -----------------------------------------------------------


def _unusable(reason: str) -> LedgerRead:
    return LedgerRead(UNUSABLE, None, reason)


def _manifest_entry(
    root: Path, ledger_exists: bool
) -> tuple[dict[str, Any] | None, LedgerRead | None]:
    """The manifest's record of the ledger, or the read that ends the lookup."""
    try:
        manifest = json.loads((root / MANIFEST).read_text("utf-8"))
    except FileNotFoundError:
        if ledger_exists:
            return None, _unusable("the ledger has no manifest beside it")
        return None, LedgerRead(EMPTY, Ledger())
    except (OSError, ValueError) as exc:
        return None, _unusable(f"the manifest cannot be read: {type(exc).__name__}")
    if not isinstance(manifest, dict):
        return None, _unusable("the manifest is not an object")
    recorded = manifest.get(MANIFEST_KEY) or {}
    entry = recorded.get(LEDGER_REL) if isinstance(recorded, dict) else None
    return (entry if isinstance(entry, dict) else None), None


def read_installed(spec_dir: str | Path) -> LedgerRead:
    """The ledger the seat's spec store holds. Reads files; writes nothing; never raises."""
    root = Path(spec_dir)
    path = root / LEDGER_REL
    try:
        exists = path.exists()
    except OSError as exc:
        return _unusable(f"the ledger cannot be checked: {type(exc).__name__}")
    entry, done = _manifest_entry(root, exists)
    if done is not None:
        return done
    if not exists:
        return (
            _unusable("the manifest names the ledger and it is gone")
            if entry
            else LedgerRead(EMPTY, Ledger())
        )
    if entry is None:
        return _unusable("the ledger is present and the manifest does not name it")
    try:
        blob = path.read_bytes()
    except OSError as exc:
        return _unusable(f"the ledger cannot be read: {type(exc).__name__}")
    if entry.get("sha256") != hashlib.sha256(blob).hexdigest():
        return _unusable("the ledger does not match the digest in the manifest")
    try:
        return LedgerRead(OK, parse_ledger(blob))
    except LedgerInvalid as exc:
        return _unusable(f"the ledger is invalid: {exc}")


__all__ = [
    "ANSWERING_KINDS",
    "BASE_CONTRACTS",
    "CASE_CLASSES",
    "CHART_FROM",
    "CHART_SOURCE",
    "CONTRACTS",
    "COURT_FORM",
    "COURT_FORM_KEYS",
    "COURT_FORM_KINDS",
    "EMPTY",
    "EXAMPLE",
    "LEDGER_REL",
    "MANIFEST",
    "MANIFEST_KEY",
    "MARKED",
    "OK",
    "PROTOTYPES",
    "RETIRED",
    "SCHEMA_VERSION",
    "SET_TYPE",
    "SOURCE_MATTER",
    "STYLES",
    "LISTED_CONTRACTS",
    "TYPED_EXAMPLE_KINDS",
    "UNUSABLE",
    "Acceptance",
    "AcceptanceInvalid",
    "Entry",
    "Ledger",
    "LedgerInvalid",
    "LedgerRead",
    "Replaced",
    "accept",
    "chart_source_problems",
    "court_form_problems",
    "dump_ledger",
    "parse_ledger",
    "parse_slot",
    "retired_problems",
    "read_installed",
    "slot_name",
    "slot_problems",
    "validate_ledger",
]
