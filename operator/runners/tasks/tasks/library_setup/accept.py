"""The administrator chose a document: make the library file from it and file it.

The broker queues this task only for a choice it checked in code (the verified
sender is the Named Administrator who asked, the reply names exactly one of the
listed documents, the list is the newest;
``core/knowledge_base/library_setup_choose.py``). This task, the tasks uid's child, then:

1. reads the seat's switch again (unreadable holds; off does nothing);
2. downloads the chosen document and requires the bytes the hunt listed (a file
   saved since is not what was chosen: the firm is told, nothing is made);
3. makes the library file with the contract the list named for that document
   (``choice.contract``): ``marked`` through ``make.make`` (adopt and clean
   through the kind's plan, custom XML dropped, headers and footers judged
   against the firm's own identity, marked places proven writable), ``styles``
   through ``styles_make.make_styles`` (the body cleared, the same drops and the
   same judgment of the headers and footers). A choice that names no contract is
   from a list made before contracts were named: marked, as it was then;
4. reads the slot's accepted file from the seat's ledger (what the acceptance
   says it replaces);
5. files the made file in the firm's Document Library (``file.file_library``,
   through a client that can make exactly one ``add_file`` or
   ``add_file_version`` write and no other);
6. leaves the made file in the task's data folder for the kind of work, which hands it to
   the broker for the root writer (``establish_intake/library_accept.py``).

THE VERDICT, by outcome: ``filed`` (the kind of work spools the acceptance),
``delivered`` with ``setup_outcome`` ``changed``, ``unusable`` (it kept words
of its case) or ``not_a_form`` (its layout gives no places to write into; the
firm is told, nothing was filed), ``held`` (SMD's: the firm is told nothing), or
``observed`` (the switch is off: nothing done). Counts, codes and ids only.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable

from ..firmbase import Source
from . import MARKED, STYLES, file as file_mod, make as make_mod
from .plan import PLAN_ERROR
from .roster import ROSTER_UNREADABLE, RosterUnusable


def _obj(value: Any) -> dict[str, Any]:
    """``value`` when it is an object, else an empty one."""
    return value if isinstance(value, dict) else {}


MADE_NAME = "library-file.docx"
CHANGED = "changed"
UNUSABLE = "unusable"
#: The plan found no places to write into: the layout, not the words (``make.STRUCTURAL``).
NOT_A_FORM = "not_a_form"


def _switch() -> Any:
    from smokeball_connector import logic_in_code

    return logic_in_code.load_switch(logic_in_code.LIBRARY_SETUP)


def _client() -> Any:
    from smokeball_connector.client import build_client_from_env

    return build_client_from_env()


def attorney_blocks(inputs_dir: str | None) -> list[list[str]]:
    """The authored attorney blocks: the firm's attorney roster's when one is
    installed (``drafting/attorneys.entries``)."""
    from operator_connector_sdk.library import roster as roster_mod

    from ..drafting.attorneys import entries
    from .task import _inputs

    read = roster_mod.load()
    if read.status == roster_mod.UNUSABLE:
        raise RosterUnusable(ROSTER_UNREADABLE)
    inputs = _inputs(inputs_dir)
    authored = inputs.attorneys if inputs is not None else []
    return [list(a.get("block") or []) for a in entries(authored, read)]


def identity(inputs_dir: str | None) -> list[str]:
    """The allow list: ``firm_identity`` and the authored attorney blocks."""
    from smokeball_connector.letterhead import load_firm_identity

    return make_mod.identity_pieces(load_firm_identity(), attorney_blocks(inputs_dir))


def replaces(kind: str, attorney: str | None, spec_dir: str | Path | None) -> dict[str, str] | None | str:
    """The slot's accepted file ({file_id, version, sha256}), None, or "" when
    the seat's ledger cannot be read."""
    from operator_connector_sdk.library import read_installed

    from ..drafting.firm_rules import _spec_dir

    read = read_installed(spec_dir or _spec_dir())
    if read.ledger is None:  # unusable: "could not look" is never "nothing accepted"
        return ""
    entry = read.ledger.entry_for(kind, attorney)
    return {"file_id": entry.file_id, "version": entry.version, "sha256": entry.sha256} if entry else None


def _held(code: str, **more: Any) -> dict[str, Any]:
    return {"outcome": "held", "live": True, "hold": code, "reason": f"{code}: the library setup task stopped", **more}


def _told(outcome: str, **more: Any) -> dict[str, Any]:
    return {"outcome": "delivered", "live": True, "setup_outcome": outcome, **more}


def _donor(kind: str, blob: bytes, choice: dict[str, Any], client: Any) -> tuple[bytes | None, str]:
    """(the firm's own highest-ranked chart memo's bytes, its file id) for a chosen
    memo with no chart of its own, by the hunt's rank (``job.chart_donors``); a donor
    that will not read, was saved again, or has no chart the plan reads is skipped.
    (None, "") for a brief, for a memo with its own chart, and when no donor serves."""
    from ..drafting.memo_charts import donor_charts

    if kind != "memo" or donor_charts(blob):
        return None, ""
    for d in choice.get("chart_donors") or []:
        if not isinstance(d, dict) or not (d.get("file_id") and d.get("matter_id")):
            continue
        try:
            data = client.download_file(str(d["matter_id"]), str(d["file_id"]))[1]
        except Exception:  # noqa: BLE001 - a donor that will not read is skipped; the next one is tried
            continue
        if hashlib.sha256(data).hexdigest() == d.get("sha256") and donor_charts(data):
            return data, str(d["file_id"])
    return None, ""


def _made(
    task: dict[str, Any], blob: bytes, choice: dict[str, Any], inputs_dir: str | None, pieces: Any, client: Any
) -> tuple[Any, dict[str, str] | None]:
    """(the made file, where a memo's tables' look came from, or None when its own)."""
    from ..drafting import memo_charts

    kind = str(task["setup_kind"])
    if contract_of(choice) == STYLES:
        from .styles_make import make_styles

        return make_styles(kind, blob, identity(inputs_dir) if pieces is None else pieces), None
    source = Source(str(choice["matter_id"]), str(choice["file_id"]), "", hashlib.sha256(blob).hexdigest())
    donor, donor_id = _donor(kind, blob, choice, client)
    made = make_mod.make(kind, blob, source, identity(inputs_dir) if pieces is None else pieces, chart_from=donor)
    if made.chart == memo_charts.FIRM_MEMO:
        return made, memo_charts.source(memo_charts.FIRM_MEMO, donor, donor_id)
    return made, memo_charts.source(memo_charts.BODY_LOOK) if made.chart == memo_charts.BODY_LOOK else None


def contract_of(choice: dict[str, Any]) -> str:
    """The contract the list named for the chosen document; ``marked`` when it
    named none (a list made before contracts were named)."""
    return STYLES if choice.get("contract") == STYLES else MARKED


def run(
    task: dict[str, Any],
    task_dir: Path,
    *,
    client: Any = None,
    inputs_dir: str | None = None,
    switch: Callable[[], Any] = _switch,
    pieces: list[str] | None = None,
    spec_dir: str | Path | None = None,
    pause: Any = None,
) -> dict[str, Any]:
    """The verdict for one chosen document (the module docstring)."""
    sw = switch()
    if sw.error is not None:
        return _held("switch_unreadable")
    if not (bool(task.get("live")) and sw.enforcing):
        return {"outcome": "observed", "live": False, "setup_outcome": "nothing_done"}
    choice = _obj(task.get("choice"))
    if not all(choice.get(k) for k in ("file_id", "matter_id", "sha256")):
        return _held("bad_job")
    limited = file_mod.WriteLimited(client if client is not None else _client())
    try:
        blob = limited.download_file(str(choice["matter_id"]), str(choice["file_id"]))[1]
    except Exception:  # noqa: BLE001 - a download that fails is SMD's to look at, never "unusable"
        return _held("could_not_read")
    if hashlib.sha256(blob).hexdigest() != choice["sha256"]:
        return _told(CHANGED)
    try:
        made, chart_source = _made(task, blob, choice, inputs_dir, pieces, limited)
    except RosterUnusable as exc:  # the roster could not be read: SMD's to look at, nothing made
        return _held(exc.code)
    except make_mod.Unusable as exc:
        if exc.code in (
            "header_picture_lost",
            "body_not_cleared",
            PLAN_ERROR,
        ):  # our fault, never the firm's: SMD looks
            return _held(exc.code)
        return _told(NOT_A_FORM if exc.code in make_mod.STRUCTURAL else UNUSABLE, unusable=exc.code)
    kind, attorney = str(task["setup_kind"]), task.get("attorney_key") or None
    slot = replaces(kind, attorney, spec_dir)
    if slot == "":
        return _held("ledger_unreadable")
    try:
        filed = file_mod.file_library(limited, kind, task.get("attorney_name") or None, made.data, pause)
    except Exception as exc:  # noqa: BLE001 - any filing fault holds for SMD; never retried blind
        return _held("filing_unproven", why=type(exc).__name__)
    (Path(task_dir) / "data").mkdir(parents=True, exist_ok=True)
    (Path(task_dir) / "data" / MADE_NAME).write_bytes(made.data)
    return {
        "outcome": "filed",
        "live": True,
        "filed": {
            "file_id": filed.file_id,
            "version": filed.version,
            "sha256": filed.sha256,
            "new_file": filed.new_file,
        },
        "contract": contract_of(choice),
        "fixed_strings": list(made.fixed_strings),
        "residue": made.residue,
        "replaces": slot,
        "chart_source": chart_source,
    }


__all__ = [
    "CHANGED",
    "MADE_NAME",
    "NOT_A_FORM",
    "UNUSABLE",
    "attorney_blocks",
    "contract_of",
    "identity",
    "replaces",
    "run",
]
