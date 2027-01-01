"""Which Word file a drafted document is made in: the drafting task's one caller
of the library resolver (design 2026-11-06, piece 2).

The drafting task lays a document only in the firm's own Word file for its
class: one its pinned inputs name (``format.firm_bases``, a "marked" file laid
by ``base_lay`` through the class's plan, or a "styles" file the renderer opens)
or one accepted in its library. Never SMD's starter (2026-12-03). This module
asks the resolver first, with the class and the matter's responsible attorney:

* ``none_accepted``: the pinned firm base, and never SMD's starter: a class
  with no pin (or, on the placing path, only a marked one), or whose pin is the
  starter or made from it (by the starter's own marks, ``_starter``), stops the task,
  ``no_firm_exemplar``. :func:`refusal` is the one rule: ``exemplar_gate.py``
  asks it before any spend, and :func:`pick_base` asks it of the file chosen,
  so every file refused here was refused at the gate first. A pin whose
  ``contract`` is ``styles`` (``firm.styles_base``) is the renderer's base on
  both the composing and the placing path, and the record names it
  (``pinned_firm_input``, its sha256, its name, contract ``styles``).
* ``resolved``, a "styles" file: it is the base the renderer opens in place of
  the starter (``render.render(base=...)``); a pinned firm base is not used.
* ``resolved``, a "marked" file: it goes where the pinned firm base goes today
  (``base_lay.lay_out``'s ``held``), for a class that has a plan for one; on a
  class with no plan, or on the placing path (which lays no firm base), the task
  stops.
* ``resolved``, any other contract, and every other answer (``cannot_look``,
  ``integrity_failure``, ``version_unavailable``, ``copy_missing``, ``refused``): the task stops
  (``firm_base_unfit``, the code the kind of work already stops with for a firm file it
  cannot use: failed, resumable, no client message, SMD alerted), with the
  resolver's reason. Never the pinned file or the starter in its place. An
  accepted file that is the starter or made from it (its kept copy read, what
  the library says of it aside) is ``no_firm_exemplar``.

The accepted bytes come from the seat's own kept copy (``copies_dir``); the
library is asked only whether a newer version exists. When one does, it is the
firm's own save, and ``tasks/library_edit`` decides in code whether this draft
is made in it (design piece 4); the record's ``firm_edit`` says what it decided.

While both an accepted file and a pinned base exist for the class, the
accepted file wins and the record names the pin it replaced. The record is
``library-resolution.json`` in the task's data folder. The answer is asked once
per task run and kept on the run, so every unit of a task is made in one file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from operator_connector_sdk.library import (
    MARKED,
    NONE_ACCEPTED,
    REFUSED,
    RESOLVED,
    STYLES,
    Attorney,
    LibraryStore,
    Resolution,
    copies_dir,
    read_copy,
    read_installed,
    resolve,
)
from operator_connector_sdk.library.caller import (
    ACCEPTED,
    DRAFTING_TASK,
    EDIT_USED,
    NOT_STARTED,
    PINNED,
    BaseUsed,
    NOT_ROSTERED,
    LazyStore,
    add_to_record,
    build_record,
    matter_attorney,
    write_record,
)
from operator_connector_sdk.library import readers
from operator_connector_sdk.library.copies import PRESENT
from operator_connector_sdk.library.resolver import replace_status

from .. import library_edit
from ..attorneys.seat import roster_for
from . import exemplar_gate
from .brief_base import unfit
from .firm_rules import _spec_dir
from .outcome import DraftingFailed, DraftingHold

#: Where an accepted marked file is written for the class's plan to open.
BASE_NAME = "library-base.docx"
_MEMO = "_library_base"
_RANKED = "_library_ranked"


@dataclass(frozen=True)
class DraftBase:
    """What the document is made in: ``styles`` for the renderer, or ``held``
    (path, source) for the class's firm-base plan; never neither (no starter).
    ``edit``: the record's ``firm_edit`` block when this task met a firm's save,
    and ``replaced``, the accepted copy that save replaces (piece 4).
    ``rules`` and ``precedence``: set by :func:`ranked` (piece 5)."""

    resolution: Resolution
    styles: bytes | None = None
    held: tuple[Path, dict[str, str]] | None = None
    edit: dict[str, Any] | None = None
    replaced: bytes | None = None
    rules: dict[str, Any] | None = None
    precedence: Any = None


def open_store(seat: Any) -> LibraryStore:
    """The firm's library, over the seat's case-system client. Opened only when
    the ledger names a file; a seat without a client cannot look."""
    from smokeball_connector.library import load_library_config
    from smokeball_connector.library_store import SmokeballLibrary

    return SmokeballLibrary(seat.client, load_library_config())


def _reader(run: Any) -> dict[str, Any]:
    """Who this document is written for and the profile in effect (``readers.record``)."""
    return readers.record(readers.DRAFTING_TASK, run.cls)


def matter_attorney_or_stop(run: Any) -> Attorney | None:
    """The matter's responsible attorney, checked against the firm's roster when
    one is installed (``caller.matter_attorney``). Someone the roster does not
    list as an attorney holds the task (``attorney_not_rostered``, the firm is
    told); a roster that cannot be read fails it for SMD (``roster_unreadable``).
    Either way the record says nothing was started. The task asks this once
    right after the matter's facts are read, before anything is paid
    (``run._walk``), and the resolver's caller asks it again at render."""
    p = run.data / "facts.json"
    facts = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    who = str(facts.get("responsible_attorney") or "").strip()
    found = matter_attorney(who, who, roster_for(run))
    if not found.hold:
        return found.attorney
    write_record(
        run.data,
        build_record(
            DRAFTING_TASK, Resolution(REFUSED, run.cls, found.reason), BaseUsed(NOT_STARTED), reader=_reader(run)
        ),
    )
    if found.hold == NOT_ROSTERED:
        raise DraftingHold(f"{NOT_ROSTERED}: {found.reason}; nothing was filed")
    raise DraftingFailed(f"{found.hold}: the firm's attorney roster could not be read ({found.reason})")


def _pinned(run: Any) -> tuple[tuple[Path, dict[str, str]] | None, BaseUsed | None, bytes | None]:
    """(the pinned marked base, what the record says was pinned, the pinned
    styles file's bytes). A class pins one or the other (``firm.py``); a styles
    pin is the renderer's base on the composing and the placing path alike,
    because its body is written fresh and no plan lays it."""
    held = run.firm.firm_base(run.cls)
    if held is not None:
        name = held[1].get("name", "")
        return held, BaseUsed.of(PINNED, held[0].read_bytes(), name=name, contract=MARKED), None
    styles = run.firm.styles_base(run.cls)
    if styles is None:
        return None, None, None
    blob = styles[0].read_bytes()
    name = styles[1].get("name", "") or styles[0].name  # file names carry client names; a pin may name none
    return None, BaseUsed.of(PINNED, blob, name=name, contract=STYLES), blob


def _kept(sha256: str) -> bytes | None:
    """The seat's kept copy of an accepted file, when it holds one."""
    got = read_copy(copies_dir(_spec_dir()), sha256)
    return got.data if got.status == PRESENT else None


def _starter(blob: bytes | None) -> bool:
    """Is this Word file SMD's starter, or one made from it? The chat tool's one
    test (``smokeball_connector.library_pick.is_starter``), which reads only the
    marks the starter writes, never the role styles every render adds. No file,
    or a file that will not open, is not the starter: what it is, the resolver
    or the render says."""
    from smokeball_connector.library_pick import is_starter

    return blob is not None and is_starter(blob)


def _no_file(run: Any, res: Resolution, why: str, tail: str) -> tuple[Resolution, DraftingFailed]:
    err = exemplar_gate.refused(run.cls, exemplar_gate.BASE, why=why, tail=tail)
    return replace_status(res, REFUSED, str(err)), err


def refusal(run: Any, res: Resolution, *, marked_ok: bool, tail: str) -> tuple[Resolution, DraftingFailed] | None:
    """Why this task cannot be made in the file the resolver answered, as (the
    record's resolution, the failure), or None when it can. One rule for the
    gate before any spend (``exemplar_gate.require``) and for the file chosen
    at render (:func:`pick_base`): a class with no file of the firm's, or whose
    only file is SMD's starter (or a copy of it), is ``no_firm_exemplar``; an
    accepted file the task cannot read or use is ``firm_base_unfit``. ``tail``
    says what was done before the stop, true where it is raised."""
    from .base_lay import PLANS

    if res.status == NONE_ACCEPTED:
        held, styles = run.firm.firm_base(run.cls), run.firm.styles_base(run.cls)
        pin = styles if styles is not None else (held if marked_ok else None)
        if pin is None:
            return _no_file(run, res, "", tail)
        if _starter(pin[0].read_bytes()):
            return _no_file(run, res, f"the Word file pinned for {run.cls} is SMD's starter, not the firm's", tail)
        return None
    f, data = res.file, res.data
    if f is not None and _starter(data if data is not None else _kept(f.sha256)):
        # Whatever the library says of it, a starter copy is never the firm's file.
        return _no_file(run, res, f"the file accepted for {run.cls} is SMD's starter, not the firm's", tail)
    if res.status != RESOLVED or f is None or data is None:
        return res, unfit(f"the firm's document library cannot give this document's file ({res.status}: {res.reason})")
    if f.contract == STYLES or (f.contract == MARKED and marked_ok and run.cls in PLANS):
        return None
    why = (
        "this class has no plan for a marked file"
        if f.contract == MARKED
        else "the drafting task reads only styles or marked files"
    )
    bad = replace_status(res, REFUSED, f"the accepted file is a {f.contract} file; {why}")
    return bad, unfit(f"the firm's document library cannot give this document's file ({bad.status}: {bad.reason})")


def ask(run: Any, attorney: Attorney | None, store: Any = None) -> Resolution:
    """The resolver's answer for this task's class: the seat's installed ledger,
    its kept copies, the matter's attorney (the library is asked only whether
    an accepted file has a newer version; nothing is paid)."""
    spec = _spec_dir()
    store = store if store is not None else LazyStore(lambda: open_store(run.seat))
    return resolve(store, read_installed(spec), run.cls, matter_attorney=attorney, copies_dir=copies_dir(spec))


def stop_if_refused(run: Any, res: Resolution, *, marked_ok: bool, tail: str) -> None:
    """Raise :func:`refusal`'s failure, the record saying nothing was started."""
    bad = refusal(run, res, marked_ok=marked_ok, tail=tail)
    if bad is not None:
        write_record(run.data, build_record(DRAFTING_TASK, bad[0], BaseUsed(NOT_STARTED), reader=_reader(run)))
        raise bad[1]


def _accepted(run: Any, res: Resolution) -> DraftBase:
    """The accepted file :func:`refusal` passed, as the task's base."""
    f, data = res.file, res.data
    assert f is not None and data is not None  # refusal() passed it
    if f.contract == STYLES:
        return DraftBase(res, styles=data)
    dest = run.data / BASE_NAME
    part = dest.with_name(f".{dest.name}.tmp")
    part.write_bytes(data)
    part.replace(dest)
    source = {
        "matter_id": "",
        "file_id": f.file_id,
        "name": f"the firm's accepted library file {f.file_id}",
        "sha256": f.sha256,
        "version": f.version,
        "accepted": f.accepted_by,
    }
    return DraftBase(res, held=(dest, source))


#: What was done before the file is chosen at render: the matter was read, nothing filed.
AT_RENDER = "nothing was filed"


def pick_base(run: Any, *, marked_ok: bool = True) -> DraftBase:
    """The file this task's document is made in. ``marked_ok`` is False on the
    placing path, which lays no firm base. Raises ``DraftingFailed``."""
    kept = getattr(run, _MEMO, None)
    if kept is not None:
        return kept
    held, pinned, styles = _pinned(run)
    store = LazyStore(lambda: open_store(run.seat))
    asked = ask(run, matter_attorney_or_stop(run), store)
    considered = library_edit.consider(asked, store, run.cls)
    library_edit.leave(run.data, asked, considered)
    res, edit = considered.resolution, considered.note
    # SMD's starter is never a drafted document's file: the rule the gate asked
    # before any spend (exemplar_gate.py), asked again of the file chosen here.
    stop_if_refused(run, res, marked_ok=marked_ok, tail=AT_RENDER)
    if res.status == NONE_ACCEPTED:
        assert pinned is not None  # refusal() passed a pin
        write_record(run.data, build_record(DRAFTING_TASK, res, pinned, reader=_reader(run)))
        out = DraftBase(res, styles=styles, held=held if marked_ok else None)
    else:
        assert res.file is not None and res.data is not None  # refusal() passed it
        met = edit is not None and edit.get("status") == EDIT_USED
        out = replace(_accepted(run, res), edit=edit, replaced=asked.data if met else None)
        used = BaseUsed.of(ACCEPTED, res.data, contract=res.file.contract)
        overridden = pinned if (marked_ok or styles is not None) else None
        write_record(
            run.data, build_record(DRAFTING_TASK, res, used, overridden=overridden, firm_edit=edit, reader=_reader(run))
        )
    setattr(run, _MEMO, out)
    return out


def ranked(run: Any) -> tuple[dict[str, Any], str, DraftBase]:
    """``(format, paper, the file)`` the document is laid and checked by: the
    file from :func:`pick_base`, and the order of precedence decided for it
    (``layout_precedence``). With nothing accepted, the firm's format and the
    rules as they are, and the record untouched. Decided once per task run; the
    record beside the document gains ``layout_precedence``."""
    from . import layout_facts, layout_into_library, layout_precedence

    kept = getattr(run, _RANKED, None)
    if kept is not None:
        return kept
    made_in, fmt, paper = pick_base(run), run.firm.data["format"], run.paper()
    prec = layout_facts.for_task(run, made_in.resolution, made_in.replaced)
    rules = dict(getattr(run, "rule_layout", None) or {})
    if prec is not None:
        prec.into_library = layout_into_library.settle(run, made_in, prec, LazyStore(lambda: open_store(run.seat)))
        add_to_record(run.data, layout_precedence.RECORD_KEY, prec.to_json())
    fmt, rules = layout_precedence.apply(fmt, run.cls, rules, prec)
    out = (fmt, paper, replace(made_in, rules=rules, precedence=prec))
    setattr(run, _RANKED, out)
    return out


__all__ = [
    "AT_RENDER",
    "BASE_NAME",
    "DraftBase",
    "ask",
    "matter_attorney_or_stop",
    "open_store",
    "pick_base",
    "ranked",
    "refusal",
    "stop_if_refused",
]
