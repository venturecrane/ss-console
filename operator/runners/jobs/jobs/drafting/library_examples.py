"""The firm's own finished documents a first draft takes its wording and voice
from, out of the firm's Document Library (2026-12-03).

The library is the product's one home for a firm's documents, and a draft is
never made around it. An EXAMPLE is a finished document of the firm's, accepted
into the library whole (ledger contract ``example``, ``operator_connector_sdk.
library.ledger``), for a document class and, for a discovery class, the kind of
set it is. For one unit of class C and set type T, for the matter's attorney:

1. the library's examples for (C, T, the attorney), then (C, T, the firm), in
   acceptance order; a unit with no set type reads the examples of C that name
   none, the same way, and so does a typed unit when the library holds no
   example of its type for either (operator_connector_sdk.library.pick, the
   falling order both routes take). Never another set type's: a response to
   requests for admission is never written from a response to requests for
   production (the ledger and both writers refuse a discovery example that names
   no set type, so on this route an untyped one is rare). An example used wins over the
   firm file's ``exemplars`` paths, and the record names the paths it replaced
   (as an accepted base names the pin it replaced);
2. none of those: the firm file's ``exemplars`` paths, exactly as before the
   library held examples (``exemplars.pick``);
3. neither, while the library holds examples of C of other kinds: no example,
   and the attorney notes say none of this kind was on file.

A seat whose library holds no example of C at all is untouched: nothing is
written beside the unit, the record and the prompt bytes are today's.

The bytes come through the SDK the way a base's do (``resolve_entry``): an
example SMD stocked from a firm's filed paper from the seat's kept copy, any
other once the library still holds it. A ledger that cannot be read, or a copy
missing or changed, stops the job (``firm_base_unfit``): "could not look" is
never "none", so a draft is never written on the firm file's list instead.

The choice is made once per unit and kept beside it (:data:`CHOICE`): a resumed
job reads the same files, and stops (``firm_base_unfit``) if one of them has
since left the library, rather than choosing again mid-job. A revision is a job
of its own and chooses again from the library as it is then. At render the job's
``library-resolution.json`` gains the unit's block (``caller.EXAMPLES``: ids,
versions, digests, the firm-file paths replaced). The notes never name the
example's file: it is another matter's paper, and its name carries that client's.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from operator_connector_sdk.library import (
    RESOLVED,
    UNUSABLE,
    Entry,
    Ledger,
    copies_dir,
    read_installed,
    resolve_entry,
)
from operator_connector_sdk.library import pick
from operator_connector_sdk.library.caller import EXAMPLES, RECORD_NAME, VOICE, LazyStore, add_to_record

from ..matter import word
from . import attorney_voice, exemplars
from .brief_base import unfit
from .firm_rules import _spec_dir
from .set_types import SET_TYPES

#: The unit's choice, kept in its data folder.
CHOICE = "examples.json"
LIBRARY, FIRM_INPUTS, NONE = "library", "firm_inputs", "none"
_FILE_KEYS = ("file_id", "version", "sha256", "accepted_by", "attorney")
_KINDS = {"mediation_brief": "mediation briefs", "memo": "memos", "depo_outline": "deposition outlines"}


@dataclass(frozen=True)
class Example:
    """One library example as the prompt reads it."""

    label: str
    text: str


def candidates(ledger: Ledger, cls: str, set_type: str | None, attorney: str | None) -> list[Entry]:
    """The library's examples for one unit, best first (module rule 1), each file once: the tiers of the one
    rule both routes take (operator_connector_sdk.library.pick), the attorney's own, then the firm's."""
    mine = [e for e in ledger.entries if e.is_example and e.kind == cls]
    out: list[Entry] = []
    for _tier, found in pick.drafted_from(mine, set_type, attorney, lambda e: (e.set_type, e.attorney)):
        seen = {x.sha256 for x in out}
        out += [e for e in found if e.sha256 not in seen]
    return out


def _attorney(run: Any, cls: str, ledger: Ledger) -> str | None:
    """The document's attorney's key (``attorney_voice.whose``: the matter's, unless the request names
    another), looked up only when the library holds an attorney's own example of ``cls``."""
    if not any(e.is_example and e.kind == cls and e.attorney is not None for e in ledger.entries):
        return None
    who = attorney_voice.whose(run)
    return who.key if who is not None else None


def choose(run: Any, cls: str, set_type: str | None) -> dict[str, Any] | None:
    """The unit's choice, or None when the library holds no example of ``cls``
    (today's behaviour, untouched). Raises ``DraftingFailed`` on a ledger that
    cannot be read."""
    read = read_installed(_spec_dir())
    if read.status == UNUSABLE:
        # The base's own stop, word for word and with its record: the same
        # ledger is read there, and a job stops for it the same way wherever.
        from .library_pick import pick_base

        pick_base(run)
        raise unfit(f"the firm's document library cannot be read for this document's examples ({read.reason})")
    ledger = read.ledger
    if ledger is None or not any(e.is_example and e.kind == cls for e in ledger.entries):
        return None
    kind = set_type if cls in exemplars.SET_CLASSES else None
    firm_pick = exemplars.pick(run.firm.data["classes"][cls]["exemplars"], cls, kind)
    found = candidates(ledger, cls, kind, _attorney(run, cls, ledger))
    if found:
        files = [{k: getattr(e, k) for k in _FILE_KEYS} for e in found]
        return {"source": LIBRARY, "set_type": kind, "files": files, "replaced": firm_pick}
    return {"source": FIRM_INPUTS if firm_pick else NONE, "set_type": kind, "files": [], "replaced": []}


def _loaded(run: Any, cls: str, files: list[dict[str, Any]]) -> list[Example]:
    """Each chosen file's text, read through the SDK and checked against its digest."""
    from .library_pick import open_store

    store = LazyStore(lambda: open_store(run.seat))
    out = []
    for f in files:
        entry = Entry(cls, f["attorney"], f["file_id"], f["version"], f["sha256"], "example", f["accepted_by"], "")
        res = resolve_entry(store, entry, copies_dir(_spec_dir()))
        if res.status != RESOLVED or res.data is None or hashlib.sha256(res.data).hexdigest() != f["sha256"]:
            raise unfit(f"the firm's document library cannot give this document's example ({res.status})")
        out.append(Example(_label(f["file_id"]), word.docx_text(res.data)))
    return out


def attach(drafter: Any, run: Any, key: str) -> Any:
    """``drafter`` with its unit's library examples set (``Drafter.library``),
    chosen once and kept in the unit's folder. Unchanged when the library holds
    no example for the unit: the firm file's paths are read as before."""
    path = Path(drafter.data) / CHOICE
    if path.is_file():
        choice = json.loads(path.read_text(encoding="utf-8"))
    else:
        made = choose(run, drafter.cls, drafter.set_type)
        if made is None:
            return drafter
        choice = {"unit": key, **made}
        tmp = path.with_name(f".{CHOICE}.tmp")
        tmp.write_text(json.dumps(choice, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(path)
    if choice["source"] == LIBRARY:
        drafter.library = _loaded(run, drafter.cls, _voiced(drafter, run, choice))
    elif choice["source"] == NONE:
        drafter.library = []  # the firm's paths had none of this kind either
    return drafter


def _label(file_id: str) -> str:
    return f"the firm's Document Library file {file_id}"


def _voiced(drafter: Any, run: Any, choice: dict[str, Any]) -> list[dict[str, Any]]:
    """The unit's voice (``attorney_voice``), chosen once from the unit's library examples and kept beside
    it, set on the drafter as its compose block; returns the files the drafter reads: the attorney's own
    first finished document of the kind, then the firm's first, one per layer (a document with no attorney,
    or whose attorney has none of the kind, reads the firm's alone)."""
    from .compose import EXEMPLARS_USED

    files = choice["files"]
    kept = attorney_voice.kept(drafter.data)
    if kept is None:
        typed = [{**f, "set_type": choice["set_type"]} for f in files]
        kept = attorney_voice.choose(run, typed, choice["set_type"], _spec_dir())
        attorney_voice.keep(drafter.data, kept)
    layers = kept["voice"]
    ids = list(dict.fromkeys([*layers["own"]["finals"][:EXEMPLARS_USED], *layers["firm"]["finals"][:EXEMPLARS_USED]]))
    drafter.voice = attorney_voice.brief(kept, {i: _label(i) for i in ids})
    by_id = {f["file_id"]: f for f in files}
    return [by_id[i] for i in ids if i in by_id]


def _kind(cls: str, set_type: str | None) -> str:
    if set_type not in SET_TYPES:
        return _KINDS.get(cls, "documents of this kind")
    label = SET_TYPES[set_type][0].lower()
    return f"responses to {label}" if cls == "discovery_response" else label


def notes(run: Any, data: Path, firm_note: list[str]) -> list[str]:
    """The unit's attorney-notes line, and its block added to the job's record
    when there is one. ``firm_note``: the firm file's own line, kept for a unit
    the library had nothing to say about."""
    path = Path(data) / CHOICE
    if not path.is_file():
        return firm_note
    c = json.loads(path.read_text(encoding="utf-8"))
    if (Path(run.data) / RECORD_NAME).is_file():
        # Every unit's choice, read from its folder each time: the record is
        # rewritten whole when a resumed job picks its base again.
        block = {}
        for f in sorted(Path(run.data).rglob(CHOICE)):
            u = json.loads(f.read_text(encoding="utf-8"))
            block[u["unit"]] = {k: u[k] for k in ("source", "set_type", "files", "replaced")}
        add_to_record(run.data, EXAMPLES, block)
        voices = {}
        for f in sorted(Path(run.data).rglob(attorney_voice.CHOICE)):
            unit = json.loads((f.parent / CHOICE).read_text(encoding="utf-8"))["unit"]
            voices[unit] = json.loads(f.read_text(encoding="utf-8"))["voice"]
        if voices:
            add_to_record(run.data, VOICE, voices)
    kind = _kind(run.cls, c["set_type"])
    if c["source"] == LIBRARY:
        return [f"Written in the wording and voice of the firm's own {kind} from its Document Library."]
    if c["source"] == NONE:
        return [
            f"The firm's own files had no finished {kind} to model this draft on, so it follows the house style alone."
        ]
    return firm_note


__all__ = ["CHOICE", "FIRM_INPUTS", "LIBRARY", "NONE", "Example", "attach", "candidates", "choose", "notes"]
